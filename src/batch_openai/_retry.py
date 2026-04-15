import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import openai

logger = logging.getLogger(__name__)

T = TypeVar("T")


def classify_error(exc: Exception) -> tuple[bool, int | None]:
    """
    Classify an OpenAI SDK exception as retryable or not.

    Args:
        exc: The caught exception.

    Returns:
        tuple[bool, int | None]: (retryable, max_retries_override).
            retryable: True if the call should be retried.
            max_retries_override: If not None, caps retries at this value regardless
                of the caller's max_retries (e.g. 1 for auth errors).
    """
    # Connection / timeout — safe to retry
    if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
        return True, None

    # Rate limit (429) — retry with backoff
    if isinstance(exc, openai.RateLimitError):
        return True, None

    # Server errors (5xx) — retry
    if isinstance(exc, openai.InternalServerError):
        return True, None

    # Auth (401) — single retry only; transient auth issues have been observed
    if isinstance(exc, openai.AuthenticationError):
        return True, 1

    # Permanent client errors — do not retry
    if isinstance(
        exc,
        (
            openai.BadRequestError,  # 400
            openai.PermissionDeniedError,  # 403
            openai.NotFoundError,  # 404
        ),
    ):
        return False, None

    # Unknown error — do not retry
    return False, None


def _backoff_seconds(attempt: int, base_delay: float) -> float:
    """
    Compute bounded exponential backoff with full jitter.

    Args:
        attempt: 0-indexed retry attempt number.
        base_delay: Base delay in seconds.

    Returns:
        float: Seconds to sleep before the next attempt.
    """
    return min(base_delay * (2**attempt), 60.0) + random.uniform(0, 1)


def with_retry(
    fn: Callable[[], T],
    *,
    label: str,
    max_retries: int = 3,
    base_delay: float = 1.0,
    context: dict[str, Any] | None = None,
) -> T:
    """
    Call fn(), retrying on transient OpenAI errors with exponential backoff.

    Args:
        fn: Zero-argument callable wrapping the API call. Must be safe to call
            multiple times (i.e. idempotent, or caller handles seek-reset etc.).
        label: Human-readable name for log messages (e.g. "files.create").
        max_retries: Maximum retry attempts for standard transient errors.
            Auth errors (401) are always capped at 1 regardless of this value.
        base_delay: Base delay in seconds for backoff calculation.
        context: Optional dict of identifiers for structured diagnostics
            (e.g. {"batch_id": "batch_abc", "file_id": "file_xyz"}).

    Returns:
        The return value of fn() on success.

    Raises:
        openai.APIError: Re-raised after retries are exhausted, or immediately
            for non-retryable errors.
        Any non-openai exception from fn() propagates immediately without retry.
    """
    ctx = context or {}
    attempt = 0

    while True:
        try:
            logger.debug("API call: label=%r attempt=%d context=%r", label, attempt, ctx)
            result = fn()
            if attempt > 0:
                logger.info(
                    "API call succeeded after %d %s: label=%r context=%r",
                    attempt,
                    "retry" if attempt == 1 else "retries",
                    label,
                    ctx,
                )
            return result

        except Exception as exc:
            retryable, override = classify_error(exc)
            effective_max = override if override is not None else max_retries

            status_code: int | None = getattr(exc, "status_code", None)
            request_id: str | None = getattr(exc, "request_id", None)

            if not retryable or attempt >= effective_max:
                logger.error(
                    "API call failed: label=%r attempt=%d exc_type=%s "
                    "status_code=%r request_id=%r message=%r context=%r",
                    label,
                    attempt,
                    type(exc).__name__,
                    status_code,
                    request_id,
                    str(exc),
                    ctx,
                )
                raise

            delay = _backoff_seconds(attempt, base_delay)
            logger.warning(
                "API call transient failure, retrying: label=%r attempt=%d/%d "
                "exc_type=%s status_code=%r request_id=%r delay=%.2fs context=%r",
                label,
                attempt,
                effective_max,
                type(exc).__name__,
                status_code,
                request_id,
                delay,
                ctx,
            )
            time.sleep(delay)
            attempt += 1


async def async_with_retry(
    fn: Callable[[], Awaitable[T]],
    *,
    label: str,
    max_retries: int = 3,
    base_delay: float = 1.0,
    context: dict[str, Any] | None = None,
) -> T:
    """
    Async version of with_retry().

    Args:
        fn: Zero-argument async callable wrapping the API call. Must be safe to call
            multiple times (i.e. idempotent, or caller handles seek-reset etc.).
        label: Human-readable name for log messages (e.g. "files.create").
        max_retries: Maximum retry attempts for standard transient errors.
            Auth errors (401) are always capped at 1 regardless of this value.
        base_delay: Base delay in seconds for backoff calculation.
        context: Optional dict of identifiers for structured diagnostics
            (e.g. {"batch_id": "batch_abc", "file_id": "file_xyz"}).

    Returns:
        The return value of await fn() on success.

    Raises:
        openai.APIError: Re-raised after retries are exhausted, or immediately
            for non-retryable errors.
        Any non-openai exception from await fn() propagates immediately without retry.
    """
    ctx = context or {}
    attempt = 0

    while True:
        try:
            logger.debug("API call: label=%r attempt=%d context=%r", label, attempt, ctx)
            result = await fn()
            if attempt > 0:
                logger.info(
                    "API call succeeded after %d %s: label=%r context=%r",
                    attempt,
                    "retry" if attempt == 1 else "retries",
                    label,
                    ctx,
                )
            return result

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            retryable, override = classify_error(exc)
            effective_max = override if override is not None else max_retries

            status_code: int | None = getattr(exc, "status_code", None)
            request_id: str | None = getattr(exc, "request_id", None)

            if not retryable or attempt >= effective_max:
                logger.error(
                    "API call failed: label=%r attempt=%d exc_type=%s "
                    "status_code=%r request_id=%r message=%r context=%r",
                    label,
                    attempt,
                    type(exc).__name__,
                    status_code,
                    request_id,
                    str(exc),
                    ctx,
                )
                raise

            delay = _backoff_seconds(attempt, base_delay)
            logger.warning(
                "API call transient failure, retrying: label=%r attempt=%d/%d "
                "exc_type=%s status_code=%r request_id=%r delay=%.2fs context=%r",
                label,
                attempt,
                effective_max,
                type(exc).__name__,
                status_code,
                request_id,
                delay,
                ctx,
            )
            await asyncio.sleep(delay)
            attempt += 1
