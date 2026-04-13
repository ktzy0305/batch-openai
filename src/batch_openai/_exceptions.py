class OpenAIBatchError(Exception):
    """Base class for all batch-openai library errors."""


class BatchTransientError(OpenAIBatchError):
    """
    Raised when a retried API call fails after all retry attempts are exhausted
    due to a transient server-side condition (429, 5xx, connection, timeout).
    """

    def __init__(
        self,
        status_code: int | None,
        request_id: str | None,
        message: str,
    ) -> None:
        self.status_code = status_code
        self.request_id = request_id
        super().__init__(
            f"Transient API failure (status={status_code}, request_id={request_id!r}): {message}"
        )


class BatchAuthError(OpenAIBatchError):
    """
    Raised when authentication fails and cannot be resolved by a single retry.
    Wraps openai.AuthenticationError (HTTP 401).
    Check your OPENAI_API_KEY and organisation settings.
    """

    def __init__(self, status_code: int | None, request_id: str | None) -> None:
        self.status_code = status_code
        self.request_id = request_id
        super().__init__(
            f"Authentication error (status={status_code}, request_id={request_id!r})"
        )


class BatchValidationError(OpenAIBatchError):
    """
    Raised for permanent client-side API errors (400 BadRequest, 422 Unprocessable).
    Do not retry — fix the request parameters or schema before resubmitting.
    """

    def __init__(
        self,
        status_code: int | None,
        param: str | None,
        message: str,
    ) -> None:
        self.status_code = status_code
        self.param = param
        super().__init__(
            f"API validation error (status={status_code}, param={param!r}): {message}"
        )


class BatchJobError(OpenAIBatchError):
    """Raised when a batch reaches a non-completed terminal state."""

    def __init__(self, status: str, batch_id: str) -> None:
        self.status = status
        self.batch_id = batch_id
        super().__init__(f"Batch {batch_id!r} ended with status {status!r}")


class BatchParseError(OpenAIBatchError):
    """
    Raised when a result line cannot be parsed or a Pydantic model validation
    fails for a specific custom_id within a completed batch.
    """

    def __init__(self, custom_id: str, message: str) -> None:
        self.custom_id = custom_id
        super().__init__(f"Parse error for custom_id={custom_id!r}: {message}")
