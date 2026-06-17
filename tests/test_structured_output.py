import pytest
from pydantic import BaseModel

from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute
from llm_gateway.exceptions import GatewayCallError
from llm_gateway.notifications import _noop_sink
from llm_gateway.service import Gateway


class Answer(BaseModel):
    value: int
    label: str


def make_settings(**overrides) -> GatewaySettings:
    defaults = dict(
        redis_url="redis://localhost:6379/0",
        models={"a": ModelSpec(adapter="fake", model="model-a", api_key_env="FAKE_KEY_A")},
        routing={"general": PurposeRoute(primary="a")},
        retry_attempts=1,
        structured_max_retries=2,
    )
    defaults.update(overrides)
    return GatewaySettings(**defaults)


def make_gateway(settings, rate_limiter, quota_tracker) -> Gateway:
    return Gateway(settings, "general", rate_limiter, quota_tracker, _noop_sink)


@pytest.mark.asyncio
async def test_complete_returns_text(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {"model-a": "hello world"}
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    text = await gateway.complete("system", "user")

    assert text == "hello world"


@pytest.mark.asyncio
async def test_complete_with_usage_returns_model_key_and_tokens(rate_limiter, quota_tracker):
    class UsageAdapter:
        def __init__(self, model, api_key, api_base, max_tokens):
            pass

        async def complete(self, messages, *, temperature, top_p):
            return "hello world", 42

    from llm_gateway.adapters import ADAPTERS
    ADAPTERS["fake"] = UsageAdapter
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    result = await gateway.complete_with_usage("system", "user")

    assert result.text == "hello world"
    assert result.model_key == "a"
    assert result.completion_tokens == 42


@pytest.mark.asyncio
async def test_complete_appends_output_language(rate_limiter, quota_tracker):
    captured = {}

    class CapturingAdapter:
        def __init__(self, model, api_key, api_base, max_tokens):
            pass

        async def complete(self, messages, *, temperature, top_p):
            captured["messages"] = messages
            return "ok", None

    from llm_gateway.adapters import ADAPTERS
    ADAPTERS["fake"] = CapturingAdapter
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    await gateway.complete("system", "translate this", output_language="zh")

    assert "Respond in zh." in captured["messages"][1]["content"]


@pytest.mark.asyncio
async def test_complete_structured_parses_plain_json(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {"model-a": '{"value": 1, "label": "ok"}'}
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    result = await gateway.complete_structured("system", "user", schema=Answer)

    assert result == Answer(value=1, label="ok")


@pytest.mark.asyncio
async def test_complete_structured_parses_fenced_json(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {"model-a": '```json\n{"value": 2, "label": "fenced"}\n```'}
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    result = await gateway.complete_structured("system", "user", schema=Answer)

    assert result == Answer(value=2, label="fenced")


@pytest.mark.asyncio
async def test_complete_structured_retries_on_invalid_json(rate_limiter, quota_tracker):
    responses = iter(["not json at all", '{"value": 3, "label": "second-try"}'])

    class SequencedAdapter:
        def __init__(self, model, api_key, api_base, max_tokens):
            pass

        async def complete(self, messages, *, temperature, top_p):
            return next(responses), None

    from llm_gateway.adapters import ADAPTERS
    ADAPTERS["fake"] = SequencedAdapter
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    result = await gateway.complete_structured("system", "user", schema=Answer, max_retries=1)

    assert result == Answer(value=3, label="second-try")


@pytest.mark.asyncio
async def test_complete_structured_exhausts_retries_raises(fake_adapter, rate_limiter, quota_tracker):
    fake_adapter.behaviors = {"model-a": "never valid json"}
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    with pytest.raises(GatewayCallError) as exc_info:
        await gateway.complete_structured("system", "user", schema=Answer, max_retries=1)

    assert "structured-output attempt" in str(exc_info.value)


@pytest.mark.asyncio
async def test_complete_raises_when_all_models_fail(fake_adapter, rate_limiter, quota_tracker):
    import openai
    from unittest.mock import MagicMock
    response = MagicMock()
    response.status_code = 500
    response.headers = {}
    exc = openai.InternalServerError("down", response=response, body={})
    exc.status_code = 500
    fake_adapter.behaviors = {"model-a": exc}
    gateway = make_gateway(make_settings(), rate_limiter, quota_tracker)

    with pytest.raises(GatewayCallError):
        await gateway.complete("system", "user")
