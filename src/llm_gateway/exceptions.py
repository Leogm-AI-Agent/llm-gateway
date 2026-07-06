class GatewayError(Exception):
    """Base class for all llm-gateway errors."""


class GatewayConfigError(GatewayError):
    """Raised when configuration is missing or invalid (e.g. unset API key env var)."""


class GatewayCallError(GatewayError):
    """Raised when every candidate model for a purpose failed."""


class EmptyCompletionError(GatewayError):
    """Raised when a provider returns finish_reason=length with empty content.

    Reasoning models (e.g. GLM-4.7-Flash) emit reasoning tokens before the
    final answer; if max_tokens is too small the reasoning consumes the
    entire budget and the answer is silently empty. Without this check the
    adapter would return "" as a successful completion.
    """
