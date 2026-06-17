"""Tests for configure(): validation, Redis ping, and state initialization."""
import pytest

import llm_gateway
from llm_gateway.exceptions import GatewayConfigError


@pytest.mark.asyncio
async def test_configure_missing_redis_url_raises():
    """GatewaySettings requires redis_url; missing it → GatewayConfigError at configure()."""
    yaml_content = """
models:
  gemini:
    model: gemini-2.0-flash
    api_key_env: GEMINI_API_KEY
routing:
  general:
    primary: gemini
"""
    import tempfile, os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        path = f.name

    try:
        with pytest.raises(GatewayConfigError, match="redis_url"):
            await llm_gateway.configure(path)
    finally:
        os.unlink(path)


@pytest.mark.asyncio
async def test_configure_redis_unreachable_raises():
    """If Redis ping fails → GatewayConfigError with redis_url in message."""
    yaml_content = """
redis_url: "redis://127.0.0.1:19999/0"
models:
  gemini:
    model: gemini-2.0-flash
    api_key_env: GEMINI_API_KEY
routing:
  general:
    primary: gemini
"""
    import tempfile, os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        path = f.name

    try:
        with pytest.raises(GatewayConfigError, match="Redis unreachable"):
            await llm_gateway.configure(path)
    finally:
        os.unlink(path)


@pytest.mark.asyncio
async def test_configure_success_and_get_gateway(monkeypatch):
    """configure() with fakeredis → get_gateway() returns a Gateway instance."""
    import fakeredis.aioredis

    fake_client = fakeredis.aioredis.FakeRedis(decode_responses=True)

    def fake_from_url(url, **kwargs):
        return fake_client

    monkeypatch.setattr("redis.asyncio.from_url", fake_from_url)
    monkeypatch.setenv("FAKE_KEY_A", "test-key")

    yaml_content = """
redis_url: "redis://localhost:6379/0"
models:
  model-a:
    adapter: fake
    model: model-a
    api_key_env: FAKE_KEY_A
routing:
  general:
    primary: model-a
"""
    import tempfile, os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        path = f.name

    try:
        await llm_gateway.configure(path)
        gw = llm_gateway.get_gateway("general")
        assert gw is not None
        assert gw.purpose == "general"
    finally:
        os.unlink(path)


def test_get_gateway_before_configure_raises():
    """get_gateway() before configure() must raise RuntimeError."""
    import llm_gateway as gw_module
    gw_module._settings = None
    gw_module._rate_limiter = None
    gw_module._quota_tracker = None

    with pytest.raises(RuntimeError, match="configure"):
        gw_module.get_gateway()
