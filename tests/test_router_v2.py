"""v0.2.0 Router behaviour tests: all mandatory scenarios from DEV_STANDARD.md."""
from unittest.mock import MagicMock

import openai
import pytest

from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute
from llm_gateway.exceptions import GatewayCallError
from llm_gateway.notifications import AlertLevel, _noop_sink
from llm_gateway.router import Router

MESSAGES = [{"role": "user", "content": "test"}]


def make_settings(**overrides) -> GatewaySettings:
    defaults = dict(
        redis_url="redis://localhost:6379/0",
        models={
            "a": ModelSpec(adapter="fake", model="model-a", api_key_env="FAKE_KEY_A"),
            "b": ModelSpec(adapter="fake", model="model-b", api_key_env="FAKE_KEY_B"),
        },
        routing={"general": PurposeRoute(primary="a", fallbacks=["b"])},
        retry_attempts=1,
        transient_cooldown_seconds=30,
        auth_cooldown_seconds=3600,
        fatal_cooldown_seconds=60,
    )
    defaults.update(overrides)
    return GatewaySettings(**defaults)


def make_router(settings, rate_limiter, quota_tracker, alert_sink=None) -> Router:
    return Router(settings, rate_limiter, quota_tracker, alert_sink or _noop_sink)


def make_rate_limit_exc(message: str = "rate limit exceeded rpm") -> openai.RateLimitError:
    response = MagicMock()
    response.status_code = 429
    response.headers = {}
    exc = openai.RateLimitError(message, response=response, body={"error": {"message": message}})
    exc.status_code = 429
    return exc


def make_quota_exc(message: str = "daily quota exhausted") -> openai.RateLimitError:
    response = MagicMock()
    response.status_code = 429
    response.headers = {}
    exc = openai.RateLimitError(message, response=response, body={"error": {"message": message}})
    exc.status_code = 429
    return exc


def make_auth_exc() -> openai.AuthenticationError:
    response = MagicMock()
    response.status_code = 401
    response.headers = {}
    exc = openai.AuthenticationError("invalid api key", response=response, body={})
    exc.status_code = 401
    return exc


def make_transient_exc() -> openai.InternalServerError:
    response = MagicMock()
    response.status_code = 500
    response.headers = {}
    exc = openai.InternalServerError("server error", response=response, body={})
    exc.status_code = 500
    return exc


# ── RATE_LIMIT: skip to next, no cooldown ───────────────────────────────────

@pytest.mark.asyncio
async def test_rate_limit_skips_to_next_no_cooldown(
    fake_adapter, rate_limiter, quota_tracker, fake_redis
):
    fake_adapter.behaviors = {
        "model-a": make_rate_limit_exc(),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    text, model_key, _ = await router.complete("general", MESSAGES)

    assert text == "from-b"
    assert model_key == "b"
    # No cooldown key written for model-a
    assert not await fake_redis.exists("test:cooldown:a")


@pytest.mark.asyncio
async def test_rate_limited_model_retried_next_call(fake_adapter, rate_limiter, quota_tracker):
    """RATE_LIMIT does not write a cooldown, so the model is tried again on next call."""
    fake_adapter.behaviors = {
        "model-a": make_rate_limit_exc(),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)
    await router.complete("general", MESSAGES)

    # Second call: model-a should be tried again (no cooldown was set)
    fake_adapter.calls.clear()
    fake_adapter.behaviors["model-a"] = "from-a-recovered"
    text, model_key, _ = await router.complete("general", MESSAGES)
    assert model_key == "a"
    assert fake_adapter.calls[0] == "model-a"


# ── QUOTA: cooldown to midnight ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_quota_sets_cooldown_and_skips(fake_adapter, rate_limiter, quota_tracker, fake_redis):
    fake_adapter.behaviors = {
        "model-a": make_quota_exc(),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    text, model_key, _ = await router.complete("general", MESSAGES)

    assert text == "from-b"
    # Cooldown key was written for model-a
    assert await fake_redis.exists("test:cooldown:a")


@pytest.mark.asyncio
async def test_quota_model_skipped_on_second_call(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {
        "model-a": make_quota_exc(),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)
    await router.complete("general", MESSAGES)

    fake_adapter.calls.clear()
    await router.complete("general", MESSAGES)

    assert "model-a" not in fake_adapter.calls


# ── AUTH: cooldown + alert_sink ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_auth_sets_cooldown_and_fires_alert(
    fake_adapter, rate_limiter, quota_tracker, fake_redis, alert_spy
):
    fake_adapter.behaviors = {
        "model-a": make_auth_exc(),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker, alert_spy)

    await router.complete("general", MESSAGES)

    # Cooldown key must exist
    assert await fake_redis.exists("test:cooldown:a")
    # Alert must have been fired exactly once for AUTH_FAILURE
    assert len(alert_spy.calls) == 1
    assert alert_spy.calls[0].level == AlertLevel.AUTH_FAILURE
    assert alert_spy.calls[0].model_key == "a"


# ── TRANSIENT: tenacity retries then falls back ───────────────────────────────

@pytest.mark.asyncio
async def test_transient_retried_then_falls_back(fake_adapter, rate_limiter, quota_tracker):
    """With retry_attempts=2, model-a gets 2 attempts before falling back to model-b."""
    call_counts: dict[str, int] = {"model-a": 0}

    class TransientThenGiveUpAdapter:
        def __init__(self, model, api_key, api_base, max_tokens):
            self.model = model

        async def complete(self, messages, *, temperature, top_p):
            if self.model == "model-a":
                call_counts["model-a"] += 1
                raise make_transient_exc()
            return "from-b", 5

    from llm_gateway.adapters import ADAPTERS
    ADAPTERS["transient_stub"] = TransientThenGiveUpAdapter

    settings = make_settings(
        retry_attempts=2,
        retry_wait_min_seconds=0.01,
        retry_wait_max_seconds=0.02,
    )
    settings.models["a"] = ModelSpec(adapter="transient_stub", model="model-a", api_key_env="FAKE_KEY_A")
    settings.models["b"] = ModelSpec(adapter="transient_stub", model="model-b", api_key_env="FAKE_KEY_B")

    router = make_router(settings, rate_limiter, quota_tracker)
    text, model_key, _ = await router.complete("general", MESSAGES)

    assert text == "from-b"
    assert model_key == "b"
    assert call_counts["model-a"] == 2  # tenacity made 2 attempts

    del ADAPTERS["transient_stub"]


# ── Redis down: fail open ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_redis_down_llm_calls_continue(fake_adapter, monkeypatch, quota_tracker, rate_limiter):
    """When Redis is unavailable, LLM calls continue (fail open)."""
    fake_adapter.behaviors = {"model-a": "from-a"}

    async def broken(*args, **kwargs):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(quota_tracker._redis, "exists", broken)
    monkeypatch.setattr(rate_limiter._redis, "incr", broken)

    router = make_router(make_settings(), rate_limiter, quota_tracker)
    text, _, _ = await router.complete("general", MESSAGES)
    assert text == "from-a"


# ── alert_sink exception: main flow continues ─────────────────────────────────

@pytest.mark.asyncio
async def test_alert_sink_exception_does_not_crash_router(
    fake_adapter, rate_limiter, quota_tracker
):
    fake_adapter.behaviors = {
        "model-a": make_auth_exc(),
        "model-b": "from-b",
    }

    async def exploding_sink(alert):
        raise RuntimeError("Telegram is down")

    router = make_router(make_settings(), rate_limiter, quota_tracker, exploding_sink)
    # Must not raise despite the sink failing
    text, model_key, _ = await router.complete("general", MESSAGES)
    assert text == "from-b"


# ── All candidates exhausted ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_all_candidates_exhausted_fires_alert_and_raises(
    fake_adapter, rate_limiter, quota_tracker, alert_spy
):
    fake_adapter.behaviors = {
        "model-a": make_auth_exc(),
        "model-b": make_auth_exc(),
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker, alert_spy)

    with pytest.raises(GatewayCallError):
        await router.complete("general", MESSAGES)

    all_down = [a for a in alert_spy.calls if a.level == AlertLevel.ALL_MODELS_DOWN]
    assert len(all_down) == 1


# ── Tokens recorded on success ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_tokens_recorded_after_success(fake_adapter, rate_limiter, quota_tracker, fake_redis):
    fake_adapter.behaviors = {"model-a": "from-a"}  # FakeAdapter returns 10 tokens
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    await router.complete("general", MESSAGES)

    import datetime
    date_str = datetime.date.today().isoformat()
    key = f"test:daily_tokens:a:{date_str}"
    val = await fake_redis.get(key)
    assert val == "10"
