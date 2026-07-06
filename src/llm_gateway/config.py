from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel
from pydantic_settings import BaseSettings


class ModelSpec(BaseModel):
    """A single callable model endpoint."""

    adapter: str = "openai_compatible"
    model: str
    api_key_env: str
    api_base_env: str | None = None
    max_tokens: int = 4096

    # Rate / quota control (v0.2.0)
    rpm_limit: int | None = None
    tpd_limit: int | None = None  # daily token limit (tracked now, enforced in v0.3.0)
    quota_markers: list[str] | None = None  # override default quota-exhaustion keywords
    rate_markers: list[str] | None = None   # override default rate-limit keywords

    # True for models that emit reasoning/thinking tokens before the final
    # answer (e.g. GLM-4.7-Flash). Informational for config authors — set
    # max_tokens generously for these, since reasoning shares the same
    # budget as the final content (see EmptyCompletionError).
    reasoning: bool = False


class PurposeRoute(BaseModel):
    """Routing + fallback chain for one business purpose."""

    primary: str
    fallbacks: list[str] = []
    temperature: float = 0.7
    top_p: float = 1.0


class GatewaySettings(BaseSettings):
    models: dict[str, ModelSpec]
    routing: dict[str, PurposeRoute]
    default_purpose: str = "general"
    structured_max_retries: int = 2

    # Redis (v0.2.0, required)
    redis_url: str
    key_prefix: str = "llmgw"

    # Per-kind cooldown durations (v0.2.0)
    auth_cooldown_seconds: float = 3600.0
    fatal_cooldown_seconds: float = 60.0
    transient_cooldown_seconds: float = 30.0

    # Tenacity retry for TRANSIENT errors before falling back to next candidate
    retry_attempts: int = 3
    retry_wait_min_seconds: float = 0.5
    retry_wait_max_seconds: float = 4.0

    # Kept for config-file backwards compat; superseded by the three fields above
    fallback_cooldown_seconds: float = 30.0

    model_config = {"env_prefix": "LLMGW_", "env_nested_delimiter": "__"}

    @classmethod
    def from_yaml(cls, path: str | Path) -> "GatewaySettings":
        data: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(**data)
