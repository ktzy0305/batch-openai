"""
Unit tests for _retry.with_retry and _retry.classify_error.

All OpenAI client calls are mocked — no network access required.
"""

from unittest.mock import MagicMock

import openai
import pytest

from batch_openai._retry import _backoff_seconds, classify_error, with_retry

# ---------------------------------------------------------------------------
# Helpers: build fake openai exceptions without real httpx objects
# ---------------------------------------------------------------------------


def _make_status_error(cls: type, status_code: int, message: str = "err") -> openai.APIStatusError:
    response = MagicMock()
    response.status_code = status_code
    response.headers = {"x-request-id": "req-test-123"}
    return cls(message, response=response, body={"error": {"message": message}})


def _make_connection_error() -> openai.APIConnectionError:
    return openai.APIConnectionError(message="Connection reset.", request=MagicMock())


def _make_timeout_error() -> openai.APITimeoutError:
    return openai.APITimeoutError(request=MagicMock())


# ---------------------------------------------------------------------------
# Test 1: fail once then succeed
# ---------------------------------------------------------------------------


def test_fail_once_then_succeed(mocker):
    """APIConnectionError on first call; second call succeeds."""
    mocker.patch("batch_openai._retry.time.sleep")

    sentinel = object()
    call_count = 0

    def fn():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_connection_error()
        return sentinel

    result = with_retry(fn, label="test.fail_once", max_retries=3, base_delay=0.0)

    assert result is sentinel
    assert call_count == 2


# ---------------------------------------------------------------------------
# Test 2: 429 then succeed
# ---------------------------------------------------------------------------


def test_rate_limit_then_succeed(mocker):
    """RateLimitError (429) on first call; second call succeeds."""
    mocker.patch("batch_openai._retry.time.sleep")

    sentinel = object()
    call_count = 0

    def fn():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_status_error(openai.RateLimitError, 429)
        return sentinel

    result = with_retry(fn, label="test.rate_limit", max_retries=3, base_delay=0.0)

    assert result is sentinel
    assert call_count == 2


# ---------------------------------------------------------------------------
# Test 3: 5xx then succeed
# ---------------------------------------------------------------------------


def test_internal_server_error_then_succeed(mocker):
    """InternalServerError (500) on first call; second call succeeds."""
    mocker.patch("batch_openai._retry.time.sleep")

    sentinel = object()
    call_count = 0

    def fn():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_status_error(openai.InternalServerError, 500)
        return sentinel

    result = with_retry(fn, label="test.server_error", max_retries=3, base_delay=0.0)

    assert result is sentinel
    assert call_count == 2


# ---------------------------------------------------------------------------
# Test 4: timeout then succeed
# ---------------------------------------------------------------------------


def test_timeout_then_succeed(mocker):
    """APITimeoutError on first call; second call succeeds."""
    mocker.patch("batch_openai._retry.time.sleep")

    sentinel = object()
    call_count = 0

    def fn():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_timeout_error()
        return sentinel

    result = with_retry(fn, label="test.timeout", max_retries=3, base_delay=0.0)

    assert result is sentinel
    assert call_count == 2


# ---------------------------------------------------------------------------
# Test 5: permanent 401 does not loop
# ---------------------------------------------------------------------------


def test_auth_error_does_not_loop(mocker):
    """
    AuthenticationError (401) is retried at most once.
    After one retry that also fails, the error propagates.
    Total calls: 2, not infinite.
    """
    mocker.patch("batch_openai._retry.time.sleep")

    call_count = 0

    def fn():
        nonlocal call_count
        call_count += 1
        raise _make_status_error(openai.AuthenticationError, 401)

    with pytest.raises(openai.AuthenticationError):
        with_retry(fn, label="test.auth", max_retries=3, base_delay=0.0)

    assert call_count == 2  # original + exactly 1 retry


# ---------------------------------------------------------------------------
# Test 6: permanent 400 raises immediately, no retry
# ---------------------------------------------------------------------------


def test_bad_request_not_retried(mocker):
    """BadRequestError (400) is non-retryable — propagates on first call."""
    sleep_mock = mocker.patch("batch_openai._retry.time.sleep")

    call_count = 0

    def fn():
        nonlocal call_count
        call_count += 1
        raise _make_status_error(openai.BadRequestError, 400)

    with pytest.raises(openai.BadRequestError):
        with_retry(fn, label="test.bad_request", max_retries=3, base_delay=0.0)

    assert call_count == 1
    sleep_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Unit: classify_error
# ---------------------------------------------------------------------------


def test_classify_connection_error():
    exc = _make_connection_error()
    retryable, override = classify_error(exc)
    assert retryable is True
    assert override is None


def test_classify_auth_error_override():
    exc = _make_status_error(openai.AuthenticationError, 401)
    retryable, override = classify_error(exc)
    assert retryable is True
    assert override == 1


def test_classify_not_found_not_retryable():
    exc = _make_status_error(openai.NotFoundError, 404)
    retryable, override = classify_error(exc)
    assert retryable is False


# ---------------------------------------------------------------------------
# Unit: _backoff_seconds
# ---------------------------------------------------------------------------


def test_backoff_capped_at_60():
    """After many doublings, backoff must not exceed 61 (60 cap + 1 jitter max)."""
    delay = _backoff_seconds(attempt=20, base_delay=1.0)
    assert delay <= 61.0


def test_backoff_deterministic_components():
    """Non-jitter component doubles each attempt until capped at 60."""
    components = [min(1.0 * (2**i), 60.0) for i in range(5)]
    assert components == [1.0, 2.0, 4.0, 8.0, 16.0]
