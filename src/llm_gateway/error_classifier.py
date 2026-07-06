from enum import Enum

import openai


class ErrorKind(Enum):
    RATE_LIMIT = "rate_limit"   # 429 + rate-limit markers → skip, no cooldown
    QUOTA = "quota"             # 429 + quota markers, or 402 → cooldown to midnight
    AUTH = "auth"               # 401 / 403 → long cooldown + alert
    TRANSIENT = "transient"     # 5xx / timeout / connection error → tenacity retry
    FATAL = "fatal"             # 400 / 422 / other unrecoverable → short cooldown


_DEFAULT_QUOTA_MARKERS: frozenset[str] = frozenset([
    "quota",
    "daily",
    "exhausted",
    "insufficient_quota",
    "insufficient quota",
    "billing",
    "credit limit",
    "out of tokens",
    "resource_exhausted",
    # Chinese-language providers (Zhipu / SiliconFlow / Volcengine / DeepSeek)
    "配额",
    "余额不足",
    "欠费",
    "已用尽",
    "额度不足",
])

_DEFAULT_RATE_MARKERS: frozenset[str] = frozenset([
    "rate limit", "rate_limit", "rpm", "tpm", "requests per minute",
    "too many requests", "ratelimit",
    # Chinese-language providers
    "访问量过大",
    "请求过于频繁",
    "频率过高",
    "请求过多",
    "限流",
])


def classify(
    exc: Exception,
    *,
    quota_markers: list[str] | None = None,
    rate_markers: list[str] | None = None,
) -> tuple[ErrorKind, float | None]:
    """Classify an exception into an ErrorKind and parse optional Retry-After.

    quota_markers / rate_markers override the built-in keyword sets when
    a ModelSpec provides them.
    """
    retry_after = _parse_retry_after(exc)

    # Connection / timeout errors are always TRANSIENT
    if isinstance(exc, (openai.APITimeoutError, openai.APIConnectionError)):
        return ErrorKind.TRANSIENT, retry_after

    if not isinstance(exc, openai.APIStatusError):
        # Unknown exception type — treat as TRANSIENT so tenacity can retry
        return ErrorKind.TRANSIENT, retry_after

    status = exc.status_code
    message = _error_message(exc).lower()

    if status in (401, 403) or isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return ErrorKind.AUTH, retry_after

    if status == 402:
        return ErrorKind.QUOTA, retry_after

    if status == 429 or isinstance(exc, openai.RateLimitError):
        effective_quota = frozenset(quota_markers) if quota_markers else _DEFAULT_QUOTA_MARKERS
        effective_rate = frozenset(rate_markers) if rate_markers else _DEFAULT_RATE_MARKERS
        if any(m in message for m in effective_quota):
            return ErrorKind.QUOTA, retry_after
        if any(m in message for m in effective_rate):
            return ErrorKind.RATE_LIMIT, retry_after
        # Ambiguous 429 — default to RATE_LIMIT (shorter consequence)
        return ErrorKind.RATE_LIMIT, retry_after

    if status >= 500 or isinstance(exc, openai.InternalServerError):
        return ErrorKind.TRANSIENT, retry_after

    if status in (400, 422) or isinstance(exc, (openai.BadRequestError, openai.UnprocessableEntityError)):
        return ErrorKind.FATAL, retry_after

    # Unknown 4xx → treat as fatal (retrying won't help)
    if 400 <= status < 500:
        return ErrorKind.FATAL, retry_after

    return ErrorKind.TRANSIENT, retry_after


def _parse_retry_after(exc: Exception) -> float | None:
    try:
        response = getattr(exc, "response", None)
        if response is None:
            return None
        headers = getattr(response, "headers", None)
        if headers is None:
            return None
        value = headers.get("Retry-After") or headers.get("retry-after")
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _error_message(exc: openai.APIStatusError) -> str:
    try:
        body = exc.body
        if isinstance(body, dict):
            error = body.get("error", {})
            if isinstance(error, dict):
                return error.get("message", "") or ""
            return str(body)
        return str(exc)
    except Exception:
        return str(exc)
