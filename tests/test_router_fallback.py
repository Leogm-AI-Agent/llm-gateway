import pytest

from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute
from llm_gateway.exceptions import GatewayCallError, GatewayConfigError
from llm_gateway.router import Router

MESSAGES = [{"role": "user", "content": "hi"}]


def make_settings(**overrides) -> GatewaySettings:
    defaults = dict(
        models={
            "a": ModelSpec(adapter="fake", model="model-a", api_key_env="FAKE_KEY_A"),
            "b": ModelSpec(adapter="fake", model="model-b", api_key_env="FAKE_KEY_B"),
            "c": ModelSpec(adapter="fake", model="model-c", api_key_env="FAKE_KEY_C"),
        },
        routing={
            "general": PurposeRoute(primary="a", fallbacks=["b", "c"]),
        },
        retry_attempts=1,  # no intra-deployment retry — keep tests fast/deterministic
        fallback_cooldown_seconds=30,
    )
    defaults.update(overrides)
    return GatewaySettings(**defaults)


@pytest.mark.asyncio
async def test_primary_success(fake_adapter):
    fake_adapter.behaviors = {"model-a": "from-a"}
    router = Router(make_settings())

    text, model_key, _tokens = await router.complete("general", MESSAGES)

    assert text == "from-a"
    assert model_key == "a"


@pytest.mark.asyncio
async def test_primary_failure_falls_back(fake_adapter):
    fake_adapter.behaviors = {"model-a": RuntimeError("boom"), "model-b": "from-b"}
    router = Router(make_settings())

    text, model_key, _tokens = await router.complete("general", MESSAGES)

    assert text == "from-b"
    assert model_key == "b"


@pytest.mark.asyncio
async def test_all_candidates_fail_raises(fake_adapter):
    fake_adapter.behaviors = {
        "model-a": RuntimeError("a down"),
        "model-b": RuntimeError("b down"),
        "model-c": RuntimeError("c down"),
    }
    router = Router(make_settings())

    with pytest.raises(GatewayCallError) as exc_info:
        await router.complete("general", MESSAGES)

    msg = str(exc_info.value)
    assert "a down" in msg and "b down" in msg and "c down" in msg


@pytest.mark.asyncio
async def test_cooldown_skips_recently_failed_candidate(fake_adapter):
    fake_adapter.behaviors = {"model-a": RuntimeError("a down"), "model-b": "from-b"}
    router = Router(make_settings(fallback_cooldown_seconds=30))

    # First call: a fails, b succeeds.
    await router.complete("general", MESSAGES)
    assert fake_adapter.calls == ["model-a", "model-b"]

    # Second call within cooldown window: a should be skipped entirely.
    fake_adapter.calls.clear()
    await router.complete("general", MESSAGES)
    assert fake_adapter.calls == ["model-b"]


@pytest.mark.asyncio
async def test_cooldown_expires_and_primary_is_retried(fake_adapter):
    import asyncio

    fake_adapter.behaviors = {"model-a": RuntimeError("a down"), "model-b": "from-b"}
    router = Router(make_settings(fallback_cooldown_seconds=0.05))

    await router.complete("general", MESSAGES)
    fake_adapter.calls.clear()

    await asyncio.sleep(0.06)  # let the cooldown on "a" expire

    fake_adapter.behaviors["model-a"] = "from-a-recovered"
    await router.complete("general", MESSAGES)
    assert fake_adapter.calls[0] == "model-a"


@pytest.mark.asyncio
async def test_missing_api_key_raises_config_error_and_falls_back(fake_adapter, monkeypatch):
    monkeypatch.delenv("FAKE_KEY_A", raising=False)
    fake_adapter.behaviors = {"model-b": "from-b"}
    router = Router(make_settings())

    text, model_key, _tokens = await router.complete("general", MESSAGES)

    assert text == "from-b"
    assert model_key == "b"


@pytest.mark.asyncio
async def test_unknown_purpose_falls_back_to_default(fake_adapter):
    fake_adapter.behaviors = {"model-a": "from-a"}
    router = Router(make_settings())

    text, model_key, _tokens = await router.complete("does-not-exist", MESSAGES)

    assert text == "from-a"
    assert model_key == "a"


@pytest.mark.asyncio
async def test_retry_recovers_from_transient_failure(fake_adapter):
    """retry_attempts=2 lets a deployment that fails once then succeeds still
    be used, instead of immediately falling back."""
    attempts = {"n": 0}

    class FlakyAdapter:
        def __init__(self, model, api_key, api_base, max_tokens):
            self.model = model

        async def complete(self, messages, *, temperature, top_p):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("transient")
            return "recovered", None

    from llm_gateway.adapters import ADAPTERS

    ADAPTERS["flaky"] = FlakyAdapter
    try:
        settings = make_settings(retry_attempts=2, retry_wait_min_seconds=0.01, retry_wait_max_seconds=0.02)
        settings.models["a"] = ModelSpec(adapter="flaky", model="model-a", api_key_env="FAKE_KEY_A")
        router = Router(settings)

        text, model_key, _tokens = await router.complete("general", MESSAGES)

        assert text == "recovered"
        assert model_key == "a"
    finally:
        del ADAPTERS["flaky"]
