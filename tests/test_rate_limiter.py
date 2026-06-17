"""Tests for RateLimiter: sliding window counting and fail-open on Redis errors."""
import pytest

from llm_gateway.rate_limiter import RateLimiter


@pytest.mark.asyncio
async def test_first_request_allowed(rate_limiter):
    wait = await rate_limiter.acquire("model-x", rpm_limit=10)
    assert wait == 0.0


@pytest.mark.asyncio
async def test_within_limit_allowed(rate_limiter):
    for _ in range(5):
        wait = await rate_limiter.acquire("model-x", rpm_limit=10)
        assert wait == 0.0


@pytest.mark.asyncio
async def test_over_limit_returns_wait(rate_limiter):
    for _ in range(10):
        await rate_limiter.acquire("model-x", rpm_limit=10)
    # 11th request exceeds limit — should return positive wait
    wait = await rate_limiter.acquire("model-x", rpm_limit=10)
    assert wait > 0


@pytest.mark.asyncio
async def test_different_models_have_separate_counters(rate_limiter):
    for _ in range(10):
        await rate_limiter.acquire("model-x", rpm_limit=10)
    # model-y is fresh, should not be throttled
    wait = await rate_limiter.acquire("model-y", rpm_limit=10)
    assert wait == 0.0


@pytest.mark.asyncio
async def test_fail_open_on_redis_error(monkeypatch, rate_limiter):
    """When Redis raises, acquire() returns 0 (fail open)."""
    async def broken_incr(key):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(rate_limiter._redis, "incr", broken_incr)
    wait = await rate_limiter.acquire("model-x", rpm_limit=10)
    assert wait == 0.0


@pytest.mark.asyncio
async def test_record_tokens_fail_open(monkeypatch, rate_limiter):
    """When Redis raises during record_tokens, no exception propagates."""
    async def broken_incrby(key, n):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(rate_limiter._redis, "incrby", broken_incrby)
    await rate_limiter.record_tokens("model-x", 500)  # must not raise
