import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI, OpenAI

from batch_openai._constants import DEFAULT_MODEL
from batch_openai._job import BatchJob
from batch_openai._retry import async_with_retry, with_retry

logger = logging.getLogger(__name__)


class BatchRequestBuilder:
    """Accumulate OpenAI chat completion requests and submit them as a batch."""

    def __init__(self) -> None:
        self._requests: list[dict[str, Any]] = []
        self._counter: int = 0
        self._custom_ids: set[str] = set()

    def add(
        self,
        messages: list[dict[str, Any]],
        *,
        custom_id: str | None = None,
        model: str = DEFAULT_MODEL,
        **openai_params: Any,
    ) -> "BatchRequestBuilder":
        """
        Add one request to the batch.

        Args:
            messages: The messages list for the chat completion.
            custom_id: Optional identifier. Auto-generated as 'request-NNNN' if omitted.
            model: OpenAI model to use. Defaults to DEFAULT_MODEL.
            **openai_params: Any additional chat completion parameters
                             (temperature, max_completion_tokens, response_format, logprobs, etc.).

        Returns:
            BatchRequestBuilder: Returns self for optional chaining.

        Raises:
            ValueError: If custom_id has already been added to this builder.
        """
        if custom_id is None:
            custom_id = f"request-{self._counter:04d}"
            while custom_id in self._custom_ids:
                self._counter += 1
                custom_id = f"request-{self._counter:04d}"
        elif custom_id in self._custom_ids:
            raise ValueError(f"Duplicate custom_id {custom_id!r}; custom_ids must be unique")

        self._counter += 1
        self._custom_ids.add(custom_id)

        body: dict[str, Any] = {"model": model, "messages": messages, **openai_params}

        self._requests.append(
            {
                "custom_id": custom_id,
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": body,
            }
        )

        return self

    def to_jsonl(self, path: str | Path) -> Path:
        """
        Write all accumulated requests to a JSONL file.

        Args:
            path: Destination file path.

        Returns:
            Path: The resolved path of the written file.
        """
        out = Path(path)
        with out.open("w", encoding="utf-8") as f:
            for req in self._requests:
                f.write(json.dumps(req) + "\n")
        return out

    def submit(
        self,
        client: OpenAI,
        *,
        description: str | None = None,
    ) -> BatchJob:
        """
        Upload requests to the OpenAI Files API and create a batch in one call.

        Args:
            client: An OpenAI client instance.
            description: Optional human-readable label stored in batch metadata.

        Returns:
            BatchJob: A job handle for monitoring and retrieving results.

        Raises:
            openai.APIError: If the file upload or batch creation API call fails
                after all retries are exhausted.
            OSError: If the temporary JSONL file cannot be written.
        """
        logger.debug("Submitting batch of %d requests", len(self._requests))

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".jsonl", encoding="utf-8", delete=False
            ) as tmp:
                tmp_path = tmp.name
                for req in self._requests:
                    tmp.write(json.dumps(req) + "\n")

            with open(tmp_path, "rb") as f:
                # Named inner function so f.seek(0) is explicit and visible on retry.
                def _upload() -> Any:
                    f.seek(0)
                    return client.files.create(file=f, purpose="batch")

                uploaded_file = with_retry(
                    _upload,
                    label="files.create",
                    max_retries=3,
                    base_delay=1.0,
                    context={"n_requests": str(len(self._requests))},
                )

            metadata = {"description": description} if description is not None else None

            batch_obj = with_retry(
                lambda: client.batches.create(
                    input_file_id=uploaded_file.id,
                    endpoint="/v1/chat/completions",
                    completion_window="24h",
                    metadata=metadata,
                ),
                label="batches.create",
                max_retries=3,
                base_delay=1.0,
                context={"input_file_id": uploaded_file.id},
            )
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    logger.warning("Failed to remove temporary JSONL file %r", tmp_path)

        logger.info(
            "Batch submitted: batch_id=%s input_file_id=%s n_requests=%d",
            batch_obj.id,
            uploaded_file.id,
            len(self._requests),
        )

        return BatchJob(
            client=client,
            batch_id=batch_obj.id,
            input_file_id=uploaded_file.id,
            _batch_obj=batch_obj,
        )

    async def async_submit(
        self,
        client: AsyncOpenAI,
        *,
        description: str | None = None,
    ) -> BatchJob:
        """
        Async version of submit(). Use with an AsyncOpenAI client.

        Args:
            client: An AsyncOpenAI client instance.
            description: Optional human-readable label stored in batch metadata.

        Returns:
            BatchJob: A job handle for monitoring and retrieving results.
                      Call await_completion() on it to poll asynchronously.

        Raises:
            openai.APIError: If the file upload or batch creation API call fails
                after all retries are exhausted.
            OSError: If the temporary JSONL file cannot be written.
        """
        logger.debug("Submitting batch of %d requests", len(self._requests))

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".jsonl", encoding="utf-8", delete=False
            ) as tmp:
                tmp_path = tmp.name
                for req in self._requests:
                    tmp.write(json.dumps(req) + "\n")

            with open(tmp_path, "rb") as f:
                # Named inner function so f.seek(0) is explicit and visible on retry.
                async def _upload() -> Any:
                    f.seek(0)
                    return await client.files.create(file=f, purpose="batch")

                uploaded_file = await async_with_retry(
                    _upload,
                    label="files.create",
                    max_retries=3,
                    base_delay=1.0,
                    context={"n_requests": str(len(self._requests))},
                )

            metadata = {"description": description} if description is not None else None

            batch_obj = await async_with_retry(
                lambda: client.batches.create(
                    input_file_id=uploaded_file.id,
                    endpoint="/v1/chat/completions",
                    completion_window="24h",
                    metadata=metadata,
                ),
                label="batches.create",
                max_retries=3,
                base_delay=1.0,
                context={"input_file_id": uploaded_file.id},
            )
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    logger.warning("Failed to remove temporary JSONL file %r", tmp_path)

        logger.info(
            "Batch submitted: batch_id=%s input_file_id=%s n_requests=%d",
            batch_obj.id,
            uploaded_file.id,
            len(self._requests),
        )

        return BatchJob(
            client=client,
            batch_id=batch_obj.id,
            input_file_id=uploaded_file.id,
            _batch_obj=batch_obj,
            _is_async=True,
        )

    def __len__(self) -> int:
        return len(self._requests)

    def __repr__(self) -> str:
        return f"BatchRequestBuilder({len(self._requests)} requests)"
