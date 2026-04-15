"""
Unit tests for async_with_retry, BatchJob.await_completion, and BatchRequestBuilder.async_submit.

All OpenAI client calls are mocked — no network access required.
"""

import json
from unittest.mock import AsyncMock, MagicMock

import openai
import pytest
from openai import AsyncOpenAI

from batch_openai._builder import BatchRequestBuilder
from batch_openai._exceptions import BatchJobError
from batch_openai._job import BatchJob
from batch_openai._retry import async_with_retry

# ---------------------------------------------------------------------------
# Helpers: build fake openai exceptions (reused from test_retry.py pattern)
# ---------------------------------------------------------------------------


def _make_status_error(cls: type, status_code: int, message: str = "err") -> openai.APIStatusError:
    response = MagicMock()
    response.status_code = status_code
    response.headers = {"x-request-id": "req-test-123"}
    return cls(message, response=response, body={"error": {"message": message}})


def _make_connection_error() -> openai.APIConnectionError:
    return openai.APIConnectionError(message="Connection reset.", request=MagicMock())


def _fake_batch(status: str, output_file_id: str | None = None, error_file_id: str | None = None):
    b = MagicMock()
    b.status = status
    b.output_file_id = output_file_id
    b.error_file_id = error_file_id
    b.id = "batch_test_123"
    b.input_file_id = "file_input_abc"
    b.metadata = None
    return b


def _fake_file_content(jsonl_lines: list[dict]) -> MagicMock:
    text = "\n".join(json.dumps(line) for line in jsonl_lines)
    fc = MagicMock()
    fc.text = text
    return fc


# ---------------------------------------------------------------------------
# async_with_retry tests
# ---------------------------------------------------------------------------


async def test_async_fail_once_then_succeed(mocker):
    """APIConnectionError on first call; second call succeeds."""
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    sentinel = object()
    call_count = 0

    async def fn():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_connection_error()
        return sentinel

    result = await async_with_retry(fn, label="test.fail_once", max_retries=3, base_delay=0.0)

    assert result is sentinel
    assert call_count == 2


async def test_async_rate_limit_then_succeed(mocker):
    """RateLimitError (429) on first call; second call succeeds."""
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    sentinel = object()
    call_count = 0

    async def fn():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_status_error(openai.RateLimitError, 429)
        return sentinel

    result = await async_with_retry(fn, label="test.rate_limit", max_retries=3, base_delay=0.0)

    assert result is sentinel
    assert call_count == 2


async def test_async_internal_server_error_then_succeed(mocker):
    """InternalServerError (500) on first call; second call succeeds."""
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    sentinel = object()
    call_count = 0

    async def fn():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_status_error(openai.InternalServerError, 500)
        return sentinel

    result = await async_with_retry(fn, label="test.server_error", max_retries=3, base_delay=0.0)

    assert result is sentinel
    assert call_count == 2


async def test_async_auth_error_does_not_loop(mocker):
    """AuthenticationError (401) is retried at most once. Total calls: 2."""
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    call_count = 0

    async def fn():
        nonlocal call_count
        call_count += 1
        raise _make_status_error(openai.AuthenticationError, 401)

    with pytest.raises(openai.AuthenticationError):
        await async_with_retry(fn, label="test.auth", max_retries=3, base_delay=0.0)

    assert call_count == 2  # original + exactly 1 retry


async def test_async_bad_request_not_retried(mocker):
    """BadRequestError (400) is non-retryable — propagates on first call."""
    sleep_mock = mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    call_count = 0

    async def fn():
        nonlocal call_count
        call_count += 1
        raise _make_status_error(openai.BadRequestError, 400)

    with pytest.raises(openai.BadRequestError):
        await async_with_retry(fn, label="test.bad_request", max_retries=3, base_delay=0.0)

    assert call_count == 1
    sleep_mock.assert_not_called()


# ---------------------------------------------------------------------------
# BatchJob.await_completion tests
# ---------------------------------------------------------------------------


async def test_await_completion_returns_result(mocker):
    """await_completion polls until 'completed' and returns a BatchResult."""
    mocker.patch("batch_openai._job.asyncio.sleep", new_callable=AsyncMock)
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    completed_batch = _fake_batch("completed", output_file_id="file_out_1")

    result_line = {
        "id": "req-1",
        "custom_id": "request-0000",
        "response": {
            "status_code": 200,
            "body": {"choices": [{"message": {"content": "hello"}}]},
        },
        "error": None,
    }

    client = MagicMock(spec=AsyncOpenAI)
<<<<<<< HEAD
    client.batches.retrieve = AsyncMock(side_effect=[_fake_batch("in_progress"), completed_batch])
=======
    client.batches.retrieve = AsyncMock(
        side_effect=[_fake_batch("in_progress"), completed_batch]
    )
>>>>>>> 00f3a1b (chore: address documentation and typing feedback)
    client.files.content = AsyncMock(return_value=_fake_file_content([result_line]))

    job = BatchJob(
        client=client,
        batch_id="batch_test_123",
        input_file_id="file_input_abc",
        _batch_obj=_fake_batch("in_progress"),
        _is_async=True,
    )

    result = await job.await_completion(poll_interval=0)

    assert len(result) == 1
    assert result.succeeded[0].custom_id == "request-0000"
    assert client.batches.retrieve.call_count == 2


async def test_await_completion_raises_on_failed(mocker):
    """await_completion raises BatchJobError when batch reaches 'failed' state."""
    mocker.patch("batch_openai._job.asyncio.sleep", new_callable=AsyncMock)
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    client = MagicMock(spec=AsyncOpenAI)
    client.batches.retrieve = AsyncMock(return_value=_fake_batch("failed"))

    job = BatchJob(
        client=client,
        batch_id="batch_test_123",
        input_file_id="file_input_abc",
        _batch_obj=_fake_batch("in_progress"),
        _is_async=True,
    )

    with pytest.raises(BatchJobError):
        await job.await_completion(poll_interval=0)


async def test_await_completion_calls_sync_on_progress(mocker):
    """Sync on_progress callback is called after each poll."""
    mocker.patch("batch_openai._job.asyncio.sleep", new_callable=AsyncMock)
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    client = MagicMock(spec=AsyncOpenAI)
    client.batches.retrieve = AsyncMock(return_value=_fake_batch("completed"))
    client.files.content = AsyncMock(return_value=_fake_file_content([]))

    progress_calls = []

    def on_progress(batch):
        progress_calls.append(batch.status)

    job = BatchJob(
        client=client,
        batch_id="batch_test_123",
        input_file_id="file_input_abc",
        _batch_obj=_fake_batch("in_progress"),
        _is_async=True,
    )

    await job.await_completion(poll_interval=0, on_progress=on_progress)

    assert progress_calls == ["completed"]


async def test_await_completion_calls_async_on_progress(mocker):
    """Async on_progress callback is awaited after each poll."""
    mocker.patch("batch_openai._job.asyncio.sleep", new_callable=AsyncMock)
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    client = MagicMock(spec=AsyncOpenAI)
    client.batches.retrieve = AsyncMock(return_value=_fake_batch("completed"))
    client.files.content = AsyncMock(return_value=_fake_file_content([]))

    progress_calls = []

    async def on_progress(batch):
        progress_calls.append(batch.status)

    job = BatchJob(
        client=client,
        batch_id="batch_test_123",
        input_file_id="file_input_abc",
        _batch_obj=_fake_batch("in_progress"),
        _is_async=True,
    )

    await job.await_completion(poll_interval=0, on_progress=on_progress)

    assert progress_calls == ["completed"]


# ---------------------------------------------------------------------------
# BatchRequestBuilder.async_submit tests
# ---------------------------------------------------------------------------


async def test_async_submit_returns_batch_job(mocker):
    """async_submit uploads the JSONL file and creates a batch, returning a BatchJob."""
    mocker.patch("batch_openai._retry.asyncio.sleep", new_callable=AsyncMock)

    fake_file = MagicMock()
    fake_file.id = "file_uploaded_xyz"

    fake_batch = MagicMock()
    fake_batch.id = "batch_new_456"
    fake_batch.input_file_id = "file_uploaded_xyz"
    fake_batch.status = "validating"
    fake_batch.metadata = None

    client = MagicMock()
    client.files.create = AsyncMock(return_value=fake_file)
    client.batches.create = AsyncMock(return_value=fake_batch)

    builder = BatchRequestBuilder()
    builder.add(messages=[{"role": "user", "content": "hello"}], model="gpt-4o-mini")

    job = await builder.async_submit(client, description="test batch")

    assert isinstance(job, BatchJob)
    assert job.batch_id == "batch_new_456"
    assert job.input_file_id == "file_uploaded_xyz"
    client.files.create.assert_awaited_once()
    client.batches.create.assert_awaited_once()
