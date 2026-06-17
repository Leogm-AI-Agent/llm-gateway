import asyncio
import logging
import os

from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from llm_gateway.adapters import ADAPTERS, ChatAdapter
from llm_gateway.config import GatewaySettings
from llm_gateway.error_classifier import ErrorKind, classify
from llm_gateway.exceptions import GatewayCallError, GatewayConfigError
from llm_gateway.notifications import AlertLevel, AlertSink, GatewayAlert
from llm_gateway.quota_tracker import QuotaTracker
from llm_gateway.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


async def _call_adapter(
    adapter: ChatAdapter,
    messages: list[dict[str, str]],
    temperature: float,
    top_p: float,
) -> tuple[str, int | None]:
    return await adapter.complete(messages, temperature=temperature, top_p=top_p)


def _is_transient(exc: Exception) -> bool:
    kind, _ = classify(exc)
    return kind == ErrorKind.TRANSIENT


class Router:
    """Resolves a purpose to [primary, *fallbacks] and tries each candidate in
    order. Integrates rate limiting, quota cooldown, error classification, and
    alert notifications. tenacity retries are scoped to TRANSIENT errors only."""

    def __init__(
        self,
        settings: GatewaySettings,
        rate_limiter: RateLimiter,
        quota_tracker: QuotaTracker,
        alert_sink: AlertSink,
    ) -> None:
        self._settings = settings
        self._rate_limiter = rate_limiter
        self._quota_tracker = quota_tracker
        self._alert_sink = alert_sink
        self._adapter_cache: dict[str, ChatAdapter] = {}

        # tenacity retries ONLY when _is_transient returns True; re-raises otherwise
        self._call_with_transient_retry = retry(
            retry=retry_if_exception(_is_transient),
            wait=wait_exponential(
                min=settings.retry_wait_min_seconds,
                max=settings.retry_wait_max_seconds,
            ),
            stop=stop_after_attempt(settings.retry_attempts),
            reraise=True,
        )(_call_adapter)

    def _build_adapter(self, model_key: str) -> ChatAdapter:
        spec = self._settings.models[model_key]
        api_key = os.environ.get(spec.api_key_env, "")
        if not api_key:
            raise GatewayConfigError(
                f"Model {model_key!r}: env var {spec.api_key_env!r} is not set"
            )
        api_base = os.environ.get(spec.api_base_env) if spec.api_base_env else None
        if spec.adapter not in ADAPTERS:
            raise GatewayConfigError(
                f"Model {model_key!r}: unknown adapter {spec.adapter!r}. "
                f"Valid options: {list(ADAPTERS)}"
            )
        return ADAPTERS[spec.adapter](
            model=spec.model, api_key=api_key, api_base=api_base, max_tokens=spec.max_tokens
        )

    def _get_adapter(self, model_key: str) -> ChatAdapter:
        if model_key not in self._adapter_cache:
            self._adapter_cache[model_key] = self._build_adapter(model_key)
        return self._adapter_cache[model_key]

    def _route(self, purpose: str) -> tuple[str, list[str], float, float]:
        routing = self._settings.routing
        route = routing.get(purpose) or routing[self._settings.default_purpose]
        return route.primary, route.fallbacks, route.temperature, route.top_p

    async def _fire_alert(self, alert: GatewayAlert) -> None:
        try:
            await self._alert_sink(alert)
        except Exception:
            logger.warning("Router: alert_sink raised for %s, main flow continues", alert.level)

    async def complete(
        self, purpose: str, messages: list[dict[str, str]]
    ) -> tuple[str, str, int | None]:
        """Try each candidate in order. Returns (text, model_key, tokens).
        Raises GatewayCallError when all candidates are exhausted."""
        primary, fallbacks, temperature, top_p = self._route(purpose)
        candidates = [primary, *fallbacks]
        errors: list[str] = []

        for model_key in candidates:
            # ① Skip if model is in cooldown
            if not await self._quota_tracker.is_available(model_key):
                logger.info("Router: %s is on cooldown, skipping (purpose=%s)", model_key, purpose)
                continue

            # ② Proactive rate limiting
            spec = self._settings.models[model_key]
            if spec.rpm_limit:
                wait = await self._rate_limiter.acquire(model_key, spec.rpm_limit)
                if wait > 0:
                    logger.debug(
                        "Router: %s over rpm_limit=%d, waiting %.1fs",
                        model_key, spec.rpm_limit, wait,
                    )
                    await asyncio.sleep(wait)

            # ③ Call adapter (tenacity handles TRANSIENT retries internally)
            try:
                adapter = self._get_adapter(model_key)
                text, tokens = await self._call_with_transient_retry(
                    adapter, messages, temperature, top_p
                )
                await self._quota_tracker.clear(model_key)
                if tokens:
                    await self._rate_limiter.record_tokens(model_key, tokens)
                return text, model_key, tokens

            except GatewayConfigError as exc:
                logger.warning("Router: %s misconfigured: %s", model_key, exc)
                await self._quota_tracker.put_on_cooldown(
                    model_key, ErrorKind.FATAL, self._settings
                )
                errors.append(f"{model_key}: config error: {exc}")

            except Exception as exc:
                kind, _retry_after = classify(
                    exc,
                    quota_markers=spec.quota_markers,
                    rate_markers=spec.rate_markers,
                )

                if kind == ErrorKind.RATE_LIMIT:
                    logger.warning("Router: %s rate limited, skipping (no cooldown)", model_key)
                    errors.append(f"{model_key}: rate limited")

                elif kind == ErrorKind.QUOTA:
                    logger.warning("Router: %s quota exhausted, cooling down to midnight", model_key)
                    await self._quota_tracker.put_on_cooldown(
                        model_key, ErrorKind.QUOTA, self._settings
                    )
                    errors.append(f"{model_key}: quota exhausted")

                elif kind == ErrorKind.AUTH:
                    logger.warning(
                        "Router: %s auth failure, cooling down %.0fs",
                        model_key, self._settings.auth_cooldown_seconds,
                    )
                    await self._quota_tracker.put_on_cooldown(
                        model_key, ErrorKind.AUTH, self._settings
                    )
                    await self._fire_alert(GatewayAlert(
                        level=AlertLevel.AUTH_FAILURE,
                        model_key=model_key,
                        purpose=purpose,
                        message=(
                            f"Authentication failed for {model_key!r} "
                            f"(purpose={purpose!r}): {exc}"
                        ),
                    ))
                    errors.append(f"{model_key}: auth failure")

                else:  # TRANSIENT (tenacity exhausted) or FATAL
                    await self._quota_tracker.put_on_cooldown(
                        model_key, kind, self._settings
                    )
                    errors.append(f"{model_key}: {kind.value}: {exc}")

        # All candidates exhausted
        logger.error("Router: all candidates failed for purpose=%r", purpose)
        await self._fire_alert(GatewayAlert(
            level=AlertLevel.ALL_MODELS_DOWN,
            model_key=None,
            purpose=purpose,
            message=(
                f"All candidates failed for purpose={purpose!r}: "
                f"{'; '.join(errors)}"
            ),
        ))
        raise GatewayCallError(
            f"purpose={purpose!r}: all candidates failed — {'; '.join(errors)}"
        )
