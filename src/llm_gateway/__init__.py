from pathlib import Path

from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute
from llm_gateway.exceptions import GatewayCallError, GatewayConfigError, GatewayError
from llm_gateway.service import CompletionResult, Gateway

__all__ = [
    "Gateway",
    "CompletionResult",
    "GatewaySettings",
    "ModelSpec",
    "PurposeRoute",
    "GatewayError",
    "GatewayConfigError",
    "GatewayCallError",
    "configure",
    "get_gateway",
]

_settings: GatewaySettings | None = None
_gateways: dict[str, Gateway] = {}


def configure(settings: GatewaySettings | str | Path) -> None:
    """Set (or replace) the GatewaySettings used by get_gateway().

    Accepts either a GatewaySettings instance or a path to a YAML config file.
    Must be called once at startup before get_gateway().
    """
    global _settings, _gateways
    if isinstance(settings, (str, Path)):
        settings = GatewaySettings.from_yaml(settings)
    _settings = settings
    _gateways = {}


def get_gateway(purpose: str | None = None) -> Gateway:
    """Returns a cached Gateway for the given purpose (defaults to
    settings.default_purpose). Call configure() first."""
    if _settings is None:
        raise RuntimeError("llm_gateway.configure(...) must be called before get_gateway()")
    purpose = purpose or _settings.default_purpose
    if purpose not in _gateways:
        _gateways[purpose] = Gateway(_settings, purpose)
    return _gateways[purpose]
