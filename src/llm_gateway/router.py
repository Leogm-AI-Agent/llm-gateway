import logging
import os
import time

from tenacity import retry, stop_after_attempt, wait_exponential

from llm_gateway.adapters import ADAPTERS, ChatAdapter
from llm_gateway.config import GatewaySettings
from llm_gateway.exceptions import GatewayCallError, GatewayConfigError

logger = logging.getLogger(__name__)


async def _call_adapter(
    adapter: ChatAdapter, messages: list[dict[str, str]], temperature: float, top_p: float
) -> tuple[str, int | None]:
    return await adapter.complete(messages, temperature=temperature, top_p=top_p)


class Router:
    """Resolves a purpose to a [primary, *fallbacks] candidate list and tries
    each in order, skipping candidates that are in their post-failure cooldown.
    """

    def __init__(self, settings: GatewaySettings) -> None:
        self._settings = settings
        self._adapter_cache: dict[str, ChatAdapter] = {}
        self._cooldown_until: dict[str, float] = {}
        self._call_with_retry = retry(
            wait=wait_exponential(
                multiplier=settings.retry_wait_min_seconds,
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
        adapter_cls = ADAPTERS[spec.adapter]
        return adapter_cls(
            model=spec.model, api_key=api_key, api_base=api_base, max_tokens=spec.max_tokens
        )

    def _get_adapter(self, model_key: str) -> ChatAdapter:
        if model_key not in self._adapter_cache:
            self._adapter_cache[model_key] = self._build_adapter(model_key)
        return self._adapter_cache[model_key]

    def _route(self, purpose: str) -> tuple[str, ...]:
        routing = self._settings.routing
        route = routing.get(purpose) or routing[self._settings.default_purpose]
        return route.primary, route.fallbacks, route.temperature, route.top_p

    async def complete(
        self, purpose: str, messages: list[dict[str, str]]
    ) -> tuple[str, str, int | None]:
        """Returns (response_text, model_key_used, completion_tokens). Raises
        GatewayCallError if every candidate fails."""
        primary, fallbacks, temperature, top_p = self._route(purpose)
        candidates = [primary, *fallbacks]
        now = time.monotonic()
        errors: list[str] = []

        for model_key in candidates:
            if self._cooldown_until.get(model_key, 0) > now:
                continue
            try:
                adapter = self._get_adapter(model_key)
                text, completion_tokens = await self._call_with_retry(
                    adapter, messages, temperature, top_p
                )
                self._cooldown_until.pop(model_key, None)
                return text, model_key, completion_tokens
            except GatewayConfigError as exc:
                # Config errors are not transient — don't bother retrying this
                # candidate on future calls within the cooldown window either,
                # but still let other candidates be tried now.
                logger.warning("llm-gateway: %s (purpose=%s) misconfigured: %s", model_key, purpose, exc)
                self._cooldown_until[model_key] = now + self._settings.fallback_cooldown_seconds
                errors.append(f"{model_key}: {exc}")
            except Exception as exc:  # noqa: BLE001
                logger.warning("llm-gateway: %s (purpose=%s) failed: %s", model_key, purpose, exc)
                self._cooldown_until[model_key] = now + self._settings.fallback_cooldown_seconds
                errors.append(f"{model_key}: {exc}")

        raise GatewayCallError(
            f"purpose={purpose!r}: all candidates failed — {'; '.join(errors)}"
        )
