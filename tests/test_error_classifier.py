"""Tests for ErrorClassifier: classify() function and ErrorKind mapping."""
from unittest.mock import MagicMock

import openai
import pytest

from llm_gateway.error_classifier import ErrorKind, classify


def make_status_error(status_code: int, message: str = "") -> openai.APIStatusError:
    response = MagicMock()
    response.status_code = status_code
    response.headers = {}
    body = {"error": {"message": message}}
    exc = openai.APIStatusError(message, response=response, body=body)
    exc.status_code = status_code
    return exc


def make_rate_limit_error(message: str = "rate limit exceeded") -> openai.RateLimitError:
    response = MagicMock()
    response.status_code = 429
    response.headers = {}
    body = {"error": {"message": message}}
    exc = openai.RateLimitError(message, response=response, body=body)
    exc.status_code = 429
    return exc


def make_auth_error() -> openai.AuthenticationError:
    response = MagicMock()
    response.status_code = 401
    response.headers = {}
    exc = openai.AuthenticationError("invalid api key", response=response, body={})
    exc.status_code = 401
    return exc


def make_internal_error(message: str = "internal server error") -> openai.InternalServerError:
    response = MagicMock()
    response.status_code = 500
    response.headers = {}
    exc = openai.InternalServerError(message, response=response, body={})
    exc.status_code = 500
    return exc


def test_timeout_is_transient():
    exc = openai.APITimeoutError("timed out")
    kind, retry_after = classify(exc)
    assert kind == ErrorKind.TRANSIENT
    assert retry_after is None


def test_connection_error_is_transient():
    from unittest.mock import MagicMock
    exc = openai.APIConnectionError.__new__(openai.APIConnectionError)
    exc.__init__(request=MagicMock())
    kind, _ = classify(exc)
    assert kind == ErrorKind.TRANSIENT


def test_internal_server_error_is_transient():
    exc = make_internal_error()
    kind, _ = classify(exc)
    assert kind == ErrorKind.TRANSIENT


def test_auth_error_401():
    exc = make_auth_error()
    kind, _ = classify(exc)
    assert kind == ErrorKind.AUTH


def test_auth_error_403():
    response = MagicMock()
    response.status_code = 403
    response.headers = {}
    exc = openai.PermissionDeniedError("forbidden", response=response, body={})
    exc.status_code = 403
    kind, _ = classify(exc)
    assert kind == ErrorKind.AUTH


def test_rate_limit_429_with_rate_marker():
    exc = make_rate_limit_error("You have exceeded your rpm limit")
    kind, _ = classify(exc)
    assert kind == ErrorKind.RATE_LIMIT


def test_quota_429_with_quota_marker():
    exc = make_rate_limit_error("You have exhausted your daily quota")
    kind, _ = classify(exc)
    assert kind == ErrorKind.QUOTA


def test_quota_402():
    exc = make_status_error(402, "billing required")
    kind, _ = classify(exc)
    assert kind == ErrorKind.QUOTA


def test_ambiguous_429_defaults_to_rate_limit():
    exc = make_rate_limit_error("too many requests")
    kind, _ = classify(exc)
    assert kind == ErrorKind.RATE_LIMIT


def test_bad_request_is_fatal():
    response = MagicMock()
    response.status_code = 400
    response.headers = {}
    exc = openai.BadRequestError("bad request", response=response, body={})
    exc.status_code = 400
    kind, _ = classify(exc)
    assert kind == ErrorKind.FATAL


def test_custom_quota_markers_override_default():
    exc = make_rate_limit_error("insufficient balance")
    # Without override — "insufficient balance" not in default quota markers
    kind_default, _ = classify(exc)
    assert kind_default == ErrorKind.RATE_LIMIT

    # With override — now it's a quota error
    kind_custom, _ = classify(exc, quota_markers=["insufficient balance"])
    assert kind_custom == ErrorKind.QUOTA


def test_retry_after_parsed_from_header():
    response = MagicMock()
    response.status_code = 429
    response.headers = {"Retry-After": "45"}
    body = {"error": {"message": "rate limit"}}
    exc = openai.RateLimitError("rate limited", response=response, body=body)
    exc.status_code = 429
    _, retry_after = classify(exc)
    assert retry_after == 45.0


def test_unknown_exception_is_transient():
    kind, _ = classify(RuntimeError("something went wrong"))
    assert kind == ErrorKind.TRANSIENT


def test_quota_429_with_chinese_marker():
    exc = make_rate_limit_error("账户余额不足，请充值")
    kind, _ = classify(exc)
    assert kind == ErrorKind.QUOTA


def test_rate_limit_429_with_chinese_marker():
    exc = make_rate_limit_error("该模型当前访问量过大，请您稍后再试")
    kind, _ = classify(exc)
    assert kind == ErrorKind.RATE_LIMIT
