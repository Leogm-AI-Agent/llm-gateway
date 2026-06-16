class GatewayError(Exception):
    """Base class for all llm-gateway errors."""


class GatewayConfigError(GatewayError):
    """Raised when configuration is missing or invalid (e.g. unset API key env var)."""


class GatewayCallError(GatewayError):
    """Raised when every candidate model for a purpose failed."""
