import pytest

from llm_gateway.adapters import ADAPTERS


class FakeAdapter:
    """Test adapter whose behavior per model name is controlled via the
    shared `behaviors` dict: value is either a string (returned as the
    response) or an Exception instance/class (raised)."""

    behaviors: dict[str, object] = {}
    calls: list[str] = []

    def __init__(self, model: str, api_key: str, api_base: str | None, max_tokens: int) -> None:
        self.model = model

    async def complete(self, messages, *, temperature, top_p) -> tuple[str, int | None]:
        FakeAdapter.calls.append(self.model)
        behavior = FakeAdapter.behaviors[self.model]
        if isinstance(behavior, Exception):
            raise behavior
        if isinstance(behavior, type) and issubclass(behavior, Exception):
            raise behavior("fake failure")
        return behavior, None


@pytest.fixture(autouse=True)
def fake_adapter(monkeypatch):
    FakeAdapter.behaviors = {}
    FakeAdapter.calls = []
    monkeypatch.setitem(ADAPTERS, "fake", FakeAdapter)
    return FakeAdapter


@pytest.fixture(autouse=True)
def fake_api_keys(monkeypatch):
    monkeypatch.setenv("FAKE_KEY_A", "key-a")
    monkeypatch.setenv("FAKE_KEY_B", "key-b")
    monkeypatch.setenv("FAKE_KEY_C", "key-c")
