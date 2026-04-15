import asyncio
<<<<<<< HEAD
import inspect
import json
import logging
import time
from collections.abc import Awaitable, Callable
=======
import json
import logging
import time
from collections.abc import Callable
>>>>>>> e55c84e (feat: async support)
from typing import Any, cast

from openai import AsyncOpenAI, OpenAI

from batch_openai._constants import TERMINAL_STATES
from batch_openai._exceptions import BatchJobError
from batch_openai._result import BatchResult
from batch_openai._retry import async_with_retry, with_retry

logger = logging.getLogger(__name__)


class BatchJob:
    """Manages the lifecycle of an OpenAI batch after submission."""

    def __init__(
        self,
        client: OpenAI | AsyncOpenAI,
        batch_id: str,
        input_file_id: str,
        _batch_obj: Any,  # openai.types.Batch; typed as Any to avoid coupling to SDK internals
        _is_async: bool = False,
    ) -> None:
        self._client = client
        self._batch_id = batch_id
        self._input_file_id = input_file_id
        self._batch_obj = _batch_obj
        self._is_async = _is_async

    @classmethod
    def from_id(cls, client: OpenAI, batch_id: str) -> "BatchJob":
        """
        Reconstruct a BatchJob from an existing batch ID.

        Makes one API call to retrieve the current batch state.
        Useful for reconnecting to a batch started in a previous session.

        Args:
            client: An OpenAI client instance.
            batch_id: The OpenAI batch ID to reconnect to.

        Returns:
            BatchJob: A job handle ready to call .wait() or inspect .status.
        """
        batch_obj = with_retry(
            lambda: client.batches.retrieve(batch_id),
            label="batches.retrieve",
            max_retries=3,
            base_delay=1.0,
            context={"batch_id": batch_id},
        )
        return cls(
            client=client,
            batch_id=batch_id,
            input_file_id=batch_obj.input_file_id,
            _batch_obj=batch_obj,
        )

    @classmethod
    async def async_from_id(cls, client: AsyncOpenAI, batch_id: str) -> "BatchJob":
        """
        Async version of from_id().
        """
        batch_obj = await async_with_retry(
            lambda: client.batches.retrieve(batch_id),
            label="batches.retrieve",
            max_retries=3,
            base_delay=1.0,
            context={"batch_id": batch_id},
        )
        return cls(
            client=client,
            batch_id=batch_id,
            input_file_id=batch_obj.input_file_id,
            _batch_obj=batch_obj,
<<<<<<< HEAD
            _is_async=True,
=======
>>>>>>> e55c84e (feat: async support)
        )

    @property
    def batch_id(self) -> str:
        """The OpenAI batch ID (e.g. 'batch_abc123')."""
        return self._batch_id

    @property
    def input_file_id(self) -> str:
        """The OpenAI file ID of the uploaded JSONL batch input."""
        return self._input_file_id

    @property
    def description(self) -> str | None:
        """The description stored in the batch metadata, if any."""
        metadata = self._batch_obj.metadata
        if metadata is None:
            return None
        return metadata.get("description")

    @property
    def status(self) -> str:
        """
        Last known status of the batch. Does not make a network call.

        Returns:
            str: One of 'validating', 'in_progress', 'completed', 'failed',
                 'expired', 'cancelled'.
        """
        return self._batch_obj.status

    def wait(
        self,
        *,
        poll_interval: float = 30.0,
        on_progress: Callable[[Any], None] | None = None,
        # on_progress receives an openai.types.Batch object
    ) -> BatchResult:
        """
        Block until the batch reaches a terminal state.

        Args:
            poll_interval: Seconds between status checks.
            on_progress: Optional callback invoked after each poll with the raw
                         OpenAI Batch object. Access batch.request_counts for progress.

        Returns:
            BatchResult: The parsed results of the completed batch.

        Raises:
            TypeError: If the job was created with an AsyncOpenAI client. Use await_completion() instead.
            BatchJobError: If the batch reaches a terminal state other than 'completed'.
        """
        if self._is_async:
            raise TypeError(
                "BatchJob was created with an async client. "
                "Use await_completion() instead of wait()."
            )

        logger.debug("Waiting for batch %r, poll_interval=%ss", self._batch_id, poll_interval)

        while True:
            self._batch_obj = with_retry(
                lambda: self._client.batches.retrieve(self._batch_id),
                label="batches.retrieve",
                max_retries=3,
                base_delay=1.0,
                context={"batch_id": self._batch_id},
            )
            logger.debug("Batch %r status=%r", self._batch_id, self._batch_obj.status)

            if on_progress is not None:
                on_progress(self._batch_obj)

            if self._batch_obj.status in TERMINAL_STATES:
                break

            time.sleep(poll_interval)

        logger.info("Batch %r reached terminal status %r", self._batch_id, self._batch_obj.status)

        if self._batch_obj.status != "completed":
            logger.error("Batch %r failed with status %r", self._batch_id, self._batch_obj.status)
            raise BatchJobError(self._batch_obj.status, self._batch_id)

        lines: list[dict[str, Any]] = []

        if self._batch_obj.output_file_id is not None:
            output_file_id = self._batch_obj.output_file_id  # capture before lambda
            output = with_retry(
                lambda: self._client.files.content(output_file_id),
                label="files.content[output]",
                max_retries=3,
                base_delay=1.0,
                context={"batch_id": self._batch_id, "file_id": output_file_id},
            )
            lines += [json.loads(row) for row in output.text.strip().splitlines() if row]

        if self._batch_obj.error_file_id is not None:
            error_file_id = self._batch_obj.error_file_id  # capture before lambda
            errors = with_retry(
                lambda: self._client.files.content(error_file_id),
                label="files.content[errors]",
                max_retries=3,
                base_delay=1.0,
                context={"batch_id": self._batch_id, "file_id": error_file_id},
            )
            lines += [json.loads(row) for row in errors.text.strip().splitlines() if row]

        return BatchResult._from_jsonl_lines(lines)

    async def await_completion(
        self,
        *,
        poll_interval: float = 30.0,
<<<<<<< HEAD
        on_progress: Callable[[Any], None | Awaitable[None]] | None = None,
    ) -> BatchResult:
        """
        Async version of wait(). Requires the job to have been created with an AsyncOpenAI client
        (via async_submit() or async_from_id()).

        Args:
            poll_interval: Seconds between status checks.
            on_progress: Optional callback invoked after each poll with the raw OpenAI Batch
                         object. Accepts both sync and async callables.

        Returns:
            BatchResult: The parsed results of the completed batch.

        Raises:
            TypeError: If the job was created with a sync OpenAI client. Use wait() instead,
                       or create the job via async_submit() / async_from_id().
            BatchJobError: If the batch reaches a terminal state other than 'completed'.
        """
        if not self._is_async:
            raise TypeError(
                "BatchJob was created with a synchronous client. "
                "Use wait() instead, or create the job via async_submit() / async_from_id()."
            )

        client = cast(AsyncOpenAI, self._client)
        logger.debug("Async waiting for batch %r, poll_interval=%ss", self._batch_id, poll_interval)

=======
        on_progress: Callable[[Any], None] | None = None,
    ) -> BatchResult:
        """
        Async version of wait().
        """
        logger.debug("Async waiting for batch %r, poll_interval=%ss", self._batch_id, poll_interval)

        # Cast to AsyncOpenAI for type checking;
        # will work at runtime since AsyncOpenAI and OpenAI share the same method signatures
        # for batches.retrieve and files.content.
        client = cast(AsyncOpenAI, self._client)  # type: ignore[assignment];

>>>>>>> e55c84e (feat: async support)
        while True:
            self._batch_obj = await async_with_retry(
                lambda: client.batches.retrieve(self._batch_id),
                label="batches.retrieve",
                max_retries=3,
                base_delay=1.0,
                context={"batch_id": self._batch_id},
            )
            logger.debug("Batch %r status=%r", self._batch_id, self._batch_obj.status)

            if on_progress is not None:
                result = on_progress(self._batch_obj)
<<<<<<< HEAD
                if inspect.isawaitable(result):
=======
                if asyncio.iscoroutine(result):
>>>>>>> e55c84e (feat: async support)
                    await result

            if self._batch_obj.status in TERMINAL_STATES:
                break

            await asyncio.sleep(poll_interval)

        logger.info("Batch %r reached terminal status %r", self._batch_id, self._batch_obj.status)

        if self._batch_obj.status != "completed":
            logger.error("Batch %r failed with status %r", self._batch_id, self._batch_obj.status)
            raise BatchJobError(self._batch_obj.status, self._batch_id)

        lines: list[dict[str, Any]] = []

        if self._batch_obj.output_file_id is not None:
            output_file_id = self._batch_obj.output_file_id  # capture before lambda
            output = await async_with_retry(
                lambda: client.files.content(output_file_id),
                label="files.content[output]",
                max_retries=3,
                base_delay=1.0,
                context={"batch_id": self._batch_id, "file_id": output_file_id},
            )
            lines += [json.loads(row) for row in output.text.strip().splitlines() if row]

        if self._batch_obj.error_file_id is not None:
            error_file_id = self._batch_obj.error_file_id  # capture before lambda
            errors = await async_with_retry(
                lambda: client.files.content(error_file_id),
                label="files.content[errors]",
                max_retries=3,
                base_delay=1.0,
                context={"batch_id": self._batch_id, "file_id": error_file_id},
            )
            lines += [json.loads(row) for row in errors.text.strip().splitlines() if row]

        return BatchResult._from_jsonl_lines(lines)
