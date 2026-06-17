"""Tests for QuotaTracker: cooldown write/read/clear, per-ErrorKind TTLs."""
import pytest

from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute
from llm_gateway.error_classifier import ErrorKind
from llm_gateway.quota_tracker import QuotaTracker


def make_settings(**overrides) -> GatewaySettings:
    defaults = dict(
        redis_url="redis://localhost:6379/0",
        models={"a": ModelSpec(adapter="fake", model="m", api_key_env="FAKE_KEY_A")},
        routing={"general": PurposeRoute(primary="a")},
        auth_cooldown_seconds=3600,
        fatal_cooldown_seconds=60,
        transient_cooldown_seconds=30,
    )
    defaults.update(overrides)
    return GatewaySettings(**defaults)


@pytest.mark.asyncio
async def test_available_before_cooldown(quota_tracker):
    assert await quota_tracker.is_available("model-x") is True


@pytest.mark.asyncio
async def test_not_available_during_cooldown(quota_tracker):
    settings = make_settings()
    await quota_tracker.put_on_cooldown("model-x", ErrorKind.AUTH, settings)
    assert await quota_tracker.is_available("model-x") is False


@pytest.mark.asyncio
async def test_clear_removes_cooldown(quota_tracker):
    settings = make_settings()
    await quota_tracker.put_on_cooldown("model-x", ErrorKind.AUTH, settings)
    await quota_tracker.clear("model-x")
    assert await quota_tracker.is_available("model-x") is True


@pytest.mark.asyncio
async def test_auth_cooldown_has_ttl(fake_redis, quota_tracker):
    settings = make_settings(auth_cooldown_seconds=3600)
    await quota_tracker.put_on_cooldown("model-x", ErrorKind.AUTH, settings)
    ttl = await fake_redis.ttl("test:cooldown:model-x")
    # TTL should be roughly 3600s (allow ±5s for processing time)
    assert 3595 <= ttl <= 3600


@pytest.mark.asyncio
async def test_transient_cooldown_has_ttl(fake_redis, quota_tracker):
    settings = make_settings(transient_cooldown_seconds=30)
    await quota_tracker.put_on_cooldown("model-x", ErrorKind.TRANSIENT, settings)
    ttl = await fake_redis.ttl("test:cooldown:model-x")
    assert 25 <= ttl <= 30


@pytest.mark.asyncio
async def test_fatal_cooldown_has_ttl(fake_redis, quota_tracker):
    settings = make_settings(fatal_cooldown_seconds=60)
    await quota_tracker.put_on_cooldown("model-x", ErrorKind.FATAL, settings)
    ttl = await fake_redis.ttl("test:cooldown:model-x")
    assert 55 <= ttl <= 60


@pytest.mark.asyncio
async def test_quota_cooldown_sets_key(fake_redis, quota_tracker):
    settings = make_settings()
    await quota_tracker.put_on_cooldown("model-x", ErrorKind.QUOTA, settings)
    # Key must exist and have a positive TTL (actual seconds-to-midnight will vary)
    assert await fake_redis.exists("test:cooldown:model-x")
    ttl = await fake_redis.ttl("test:cooldown:model-x")
    assert ttl > 0


@pytest.mark.asyncio
async def test_fail_open_on_redis_error(monkeypatch, quota_tracker):
    """When Redis raises, is_available returns True (fail open)."""
    async def broken_exists(key):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(quota_tracker._redis, "exists", broken_exists)
    assert await quota_tracker.is_available("model-x") is True


@pytest.mark.asyncio
async def test_cooldown_write_fail_open_on_redis_error(monkeypatch, quota_tracker):
    """When Redis raises during put_on_cooldown, no exception propagates."""
    async def broken_set(*args, **kwargs):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(quota_tracker._redis, "set", broken_set)
    settings = make_settings()
    # Must not raise
    await quota_tracker.put_on_cooldown("model-x", ErrorKind.AUTH, settings)
