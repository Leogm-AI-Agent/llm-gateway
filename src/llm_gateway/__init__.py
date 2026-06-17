from pathlib import Path

from pydantic import ValidationError

from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute
from llm_gateway.exceptions import GatewayCallError, GatewayConfigError, GatewayError
from llm_gateway.notifications import AlertLevel, AlertSink, GatewayAlert, _noop_sink
from llm_gateway.quota_tracker import QuotaTracker
from llm_gateway.rate_limiter import RateLimiter
from llm_gateway.service import CompletionResult, Gateway

__all__ = [
    "Gateway",
    "CompletionResult",
    "GatewaySettings",
    "ModelSpec",
    "PurposeRoute",
    "GatewayError",
    "GatewayConfigError",
    "GatewayCallError",
    "GatewayAlert",
    "AlertLevel",
    "AlertSink",
    "configure",
    "get_gateway",
]

_settings: GatewaySettings | None = None
_gateways: dict[str, Gateway] = {}
_rate_limiter: RateLimiter | None = None
_quota_tracker: QuotaTracker | None = None
_alert_sink_fn: AlertSink = _noop_sink


async def configure(
    settings: GatewaySettings | str | Path,
    *,
    alert_sink: AlertSink | None = None,
) -> None:
    """Initialise the gateway: parse config, verify Redis connectivity, build singletons.

    Must be awaited once at application startup (e.g. in FastAPI lifespan or arq startup)
    before calling get_gateway(). Calling configure() again replaces the existing state.

    Raises GatewayConfigError on invalid config or unreachable Redis.
    """
    global _settings, _gateways, _rate_limiter, _quota_tracker, _alert_sink_fn

    if isinstance(settings, (str, Path)):
        try:
            settings = GatewaySettings.from_yaml(settings)
        except ValidationError as exc:
            raise GatewayConfigError(f"Config validation failed: {exc}") from exc

    import redis.asyncio as aioredis

    client = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        await client.ping()
    except Exception as exc:
        raise GatewayConfigError(
            f"Redis unreachable at {settings.redis_url!r}: {exc}"
        ) from exc

    _rate_limiter = RateLimiter(client, prefix=settings.key_prefix)
    _quota_tracker = QuotaTracker(client, prefix=settings.key_prefix)
    _alert_sink_fn = alert_sink if alert_sink is not None else _noop_sink
    _settings = settings
    _gateways = {}


def get_gateway(purpose: str | None = None) -> Gateway:
    """Return a cached Gateway for the given purpose (defaults to settings.default_purpose).

    Raises RuntimeError if configure() has not been called.
    """
    if _settings is None or _rate_limiter is None or _quota_tracker is None:
        raise RuntimeError("llm_gateway.configure(...) must be awaited before get_gateway()")
    purpose = purpose or _settings.default_purpose
    if purpose not in _gateways:
        _gateways[purpose] = Gateway(
            _settings, purpose, _rate_limiter, _quota_tracker, _alert_sink_fn
        )
    return _gateways[purpose]
