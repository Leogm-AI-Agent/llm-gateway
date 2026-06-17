import datetime
import logging

from redis.asyncio import Redis

from llm_gateway.config import GatewaySettings
from llm_gateway.error_classifier import ErrorKind

logger = logging.getLogger(__name__)


class QuotaTracker:
    """Redis-backed cooldown state. Persists across restarts and is shared
    between all processes that connect to the same Redis instance."""

    def __init__(self, redis: Redis, prefix: str = "llmgw") -> None:
        self._redis = redis
        self._prefix = prefix

    def _key(self, model_key: str) -> str:
        return f"{self._prefix}:cooldown:{model_key}"

    async def is_available(self, model_key: str) -> bool:
        """True when no cooldown key exists for this model (i.e. the model may be called)."""
        try:
            return not await self._redis.exists(self._key(model_key))
        except Exception:
            logger.warning(
                "QuotaTracker: Redis unavailable, treating %s as available (fail open)", model_key
            )
            return True

    async def put_on_cooldown(
        self, model_key: str, kind: ErrorKind, settings: GatewaySettings
    ) -> None:
        """Set a cooldown key with the TTL appropriate for the given ErrorKind."""
        key = self._key(model_key)
        try:
            match kind:
                case ErrorKind.QUOTA:
                    now = datetime.datetime.now(datetime.UTC)
                    midnight = (now + datetime.timedelta(days=1)).replace(
                        hour=0, minute=0, second=0, microsecond=0
                    )
                    ttl = max(1, int((midnight - now).total_seconds()))
                case ErrorKind.AUTH:
                    ttl = max(1, int(settings.auth_cooldown_seconds))
                case ErrorKind.TRANSIENT:
                    ttl = max(1, int(settings.transient_cooldown_seconds))
                case _:  # FATAL
                    ttl = max(1, int(settings.fatal_cooldown_seconds))

            await self._redis.set(key, kind.value, ex=ttl)
            logger.info(
                "QuotaTracker: %s cooling down for %ds (%s)", model_key, ttl, kind.value
            )
        except Exception:
            logger.warning(
                "QuotaTracker: Redis unavailable, cooldown not persisted for %s", model_key
            )

    async def clear(self, model_key: str) -> None:
        """Remove the cooldown key after a successful call."""
        try:
            await self._redis.delete(self._key(model_key))
        except Exception:
            logger.warning(
                "QuotaTracker: Redis unavailable, could not clear cooldown for %s", model_key
            )
