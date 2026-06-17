import datetime
import logging
import time

from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class RateLimiter:
    """Redis sliding-window rate limiter. Proactively enforces rpm_limit before
    sending requests, reducing 429s caused by burst traffic."""

    def __init__(self, redis: Redis, prefix: str = "llmgw") -> None:
        self._redis = redis
        self._prefix = prefix

    async def acquire(self, model_key: str, rpm_limit: int) -> float:
        """Return seconds to wait before the next request may be sent (0 = send now).

        Increments the per-minute counter in Redis. If the counter exceeds
        rpm_limit, returns the remaining seconds until the current minute window
        expires. Fails open on Redis errors (returns 0, logs a warning).
        """
        now = time.time()
        minute_ts = int(now // 60)
        key = f"{self._prefix}:rpm:{model_key}:{minute_ts}"
        try:
            count = await self._redis.incr(key)
            if count == 1:
                await self._redis.expire(key, 60)
            if count <= rpm_limit:
                return 0.0
            return 60.0 - (now % 60)
        except Exception:
            logger.warning("RateLimiter: Redis unavailable for %s, skipping rate check", model_key)
            return 0.0

    async def record_tokens(self, model_key: str, n: int) -> None:
        """Accumulate daily token usage (stored for v0.3.0 quota prediction)."""
        date_str = datetime.date.today().isoformat()
        key = f"{self._prefix}:daily_tokens:{model_key}:{date_str}"
        try:
            await self._redis.incrby(key, n)
            await self._redis.expire(key, 172_800)  # 2 days
        except Exception:
            logger.warning("RateLimiter: Redis unavailable, token count not recorded for %s", model_key)
