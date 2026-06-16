from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel
from pydantic_settings import BaseSettings


class ModelSpec(BaseModel):
    """A single callable model endpoint."""

    adapter: str = "openai_compatible"  # key into llm_gateway.adapters.ADAPTERS
    model: str  # model identifier passed to the adapter
    api_key_env: str  # env var name read at call time
    api_base_env: str | None = None
    max_tokens: int = 4096


class PurposeRoute(BaseModel):
    """Routing + fallback chain for one business purpose."""

    primary: str  # key into GatewaySettings.models
    fallbacks: list[str] = []
    temperature: float = 0.7
    top_p: float = 1.0


class GatewaySettings(BaseSettings):
    models: dict[str, ModelSpec]
    routing: dict[str, PurposeRoute]
    default_purpose: str = "general"
    structured_max_retries: int = 2
    fallback_cooldown_seconds: float = 30

    # Per-deployment retry (transient errors) before falling back to the next candidate.
    retry_attempts: int = 3
    retry_wait_min_seconds: float = 0.5
    retry_wait_max_seconds: float = 4.0

    model_config = {"env_prefix": "LLMGW_", "env_nested_delimiter": "__"}

    @classmethod
    def from_yaml(cls, path: str | Path) -> "GatewaySettings":
        data: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(**data)
