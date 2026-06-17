import pytest
import fakeredis.aioredis

from llm_gateway.adapters import ADAPTERS
from llm_gateway.notifications import GatewayAlert, _noop_sink
from llm_gateway.quota_tracker import QuotaTracker
from llm_gateway.rate_limiter import RateLimiter


class FakeAdapter:
    """Test adapter whose behavior per model name is controlled via the
    shared `behaviors` dict: value is either a string (returned as the
    response) or an Exception instance (raised)."""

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
        return behavior, 10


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


@pytest.fixture
def fake_redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
def rate_limiter(fake_redis):
    return RateLimiter(fake_redis, prefix="test")


@pytest.fixture
def quota_tracker(fake_redis):
    return QuotaTracker(fake_redis, prefix="test")


class AlertSinkSpy:
    """Records all GatewayAlert calls for assertions in tests."""

    def __init__(self):
        self.calls: list[GatewayAlert] = []

    async def __call__(self, alert: GatewayAlert) -> None:
        self.calls.append(alert)


@pytest.fixture
def alert_spy():
    return AlertSinkSpy()
