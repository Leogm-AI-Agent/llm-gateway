"""Tests for OpenAICompatibleAdapter, in particular the reasoning-model
empty-completion guard (finish_reason=length with no content)."""
from types import SimpleNamespace

import pytest

from llm_gateway.adapters import OpenAICompatibleAdapter
from llm_gateway.exceptions import EmptyCompletionError


def make_completion(content: str, finish_reason: str, completion_tokens: int | None = 5):
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(message=message, finish_reason=finish_reason)
    usage = SimpleNamespace(completion_tokens=completion_tokens) if completion_tokens is not None else None
    return SimpleNamespace(choices=[choice], usage=usage)


class FakeCompletions:
    def __init__(self, response):
        self._response = response

    async def create(self, **kwargs):
        return self._response


class FakeChat:
    def __init__(self, response):
        self.completions = FakeCompletions(response)


class FakeAsyncOpenAI:
    def __init__(self, response):
        self.chat = FakeChat(response)


def build_adapter(monkeypatch, response) -> OpenAICompatibleAdapter:
    monkeypatch.setattr(
        "llm_gateway.adapters.AsyncOpenAI",
        lambda base_url, api_key: FakeAsyncOpenAI(response),
    )
    return OpenAICompatibleAdapter(model="m", api_key="k", api_base=None, max_tokens=50)


@pytest.mark.asyncio
async def test_normal_completion_returns_content(monkeypatch):
    adapter = build_adapter(monkeypatch, make_completion("ok", "stop"))
    text, tokens = await adapter.complete([{"role": "user", "content": "hi"}], temperature=0.5, top_p=1.0)
    assert text == "ok"
    assert tokens == 5


@pytest.mark.asyncio
async def test_empty_content_with_length_finish_raises(monkeypatch):
    adapter = build_adapter(monkeypatch, make_completion("", "length"))
    with pytest.raises(EmptyCompletionError):
        await adapter.complete([{"role": "user", "content": "hi"}], temperature=0.5, top_p=1.0)


@pytest.mark.asyncio
async def test_empty_content_with_stop_finish_is_not_an_error(monkeypatch):
    # An intentionally empty answer that DID finish cleanly (finish_reason=stop)
    # should not be treated as a truncation failure.
    adapter = build_adapter(monkeypatch, make_completion("", "stop"))
    text, _ = await adapter.complete([{"role": "user", "content": "hi"}], temperature=0.5, top_p=1.0)
    assert text == ""
