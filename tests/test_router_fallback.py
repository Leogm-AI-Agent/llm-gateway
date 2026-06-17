"""Core Router fallback and routing tests (adapted for v0.2.0 Router signature)."""
from unittest.mock import MagicMock

import openai
import pytest

from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute
from llm_gateway.exceptions import GatewayCallError
from llm_gateway.notifications import _noop_sink
from llm_gateway.router import Router


def make_server_error(message: str) -> openai.InternalServerError:
    response = MagicMock()
    response.status_code = 500
    response.headers = {}
    exc = openai.InternalServerError(message, response=response, body={})
    exc.status_code = 500
    return exc

MESSAGES = [{"role": "user", "content": "hi"}]


def make_settings(**overrides) -> GatewaySettings:
    defaults = dict(
        redis_url="redis://localhost:6379/0",  # not actually connected in unit tests
        models={
            "a": ModelSpec(adapter="fake", model="model-a", api_key_env="FAKE_KEY_A"),
            "b": ModelSpec(adapter="fake", model="model-b", api_key_env="FAKE_KEY_B"),
            "c": ModelSpec(adapter="fake", model="model-c", api_key_env="FAKE_KEY_C"),
        },
        routing={
            "general": PurposeRoute(primary="a", fallbacks=["b", "c"]),
        },
        retry_attempts=1,
        transient_cooldown_seconds=30,
    )
    defaults.update(overrides)
    return GatewaySettings(**defaults)


def make_router(settings, rate_limiter, quota_tracker, alert_sink=None) -> Router:
    return Router(settings, rate_limiter, quota_tracker, alert_sink or _noop_sink)


@pytest.mark.asyncio
async def test_primary_success(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {"model-a": "from-a"}
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    text, model_key, _tokens = await router.complete("general", MESSAGES)

    assert text == "from-a"
    assert model_key == "a"


@pytest.mark.asyncio
async def test_primary_failure_falls_back(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {
        "model-a": make_server_error("server error"),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    text, model_key, _tokens = await router.complete("general", MESSAGES)

    assert text == "from-b"
    assert model_key == "b"


@pytest.mark.asyncio
async def test_all_candidates_fail_raises(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {
        "model-a": make_server_error("a down"),
        "model-b": make_server_error("b down"),
        "model-c": make_server_error("c down"),
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    with pytest.raises(GatewayCallError) as exc_info:
        await router.complete("general", MESSAGES)

    msg = str(exc_info.value)
    assert "a down" in msg and "b down" in msg and "c down" in msg


@pytest.mark.asyncio
async def test_cooldown_skips_recently_failed_candidate(fake_adapter, rate_limiter, quota_tracker):
    """After a TRANSIENT failure, the model is put in cooldown and skipped on next call."""
    fake_adapter.behaviors = {
        "model-a": make_server_error("a down"),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    # First call: a fails → TRANSIENT → cooldown, b succeeds
    await router.complete("general", MESSAGES)
    assert fake_adapter.calls == ["model-a", "model-b"]

    # Second call within cooldown: a is skipped
    fake_adapter.calls.clear()
    await router.complete("general", MESSAGES)
    assert fake_adapter.calls == ["model-b"]


@pytest.mark.asyncio
async def test_cooldown_cleared_after_success(fake_adapter, rate_limiter, quota_tracker):
    """After a successful call, the cooldown for that model is removed."""
    fake_adapter.behaviors = {
        "model-a": make_server_error("a down"),
        "model-b": "from-b",
    }
    router = make_router(make_settings(), rate_limiter, quota_tracker)
    await router.complete("general", MESSAGES)

    # Manually clear model-a's cooldown (simulating TTL expiry)
    await quota_tracker.clear("a")

    # Now a should be tried again
    fake_adapter.calls.clear()
    fake_adapter.behaviors["model-a"] = "from-a-recovered"
    text, model_key, _ = await router.complete("general", MESSAGES)
    assert model_key == "a"
    assert text == "from-a-recovered"


@pytest.mark.asyncio
async def test_missing_api_key_falls_back(fake_adapter, monkeypatch, rate_limiter, quota_tracker):
    monkeypatch.delenv("FAKE_KEY_A", raising=False)
    fake_adapter.behaviors = {"model-b": "from-b"}
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    text, model_key, _tokens = await router.complete("general", MESSAGES)

    assert text == "from-b"
    assert model_key == "b"


@pytest.mark.asyncio
async def test_unknown_purpose_falls_back_to_default(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {"model-a": "from-a"}
    router = make_router(make_settings(), rate_limiter, quota_tracker)

    text, model_key, _tokens = await router.complete("does-not-exist", MESSAGES)

    assert text == "from-a"
    assert model_key == "a"
