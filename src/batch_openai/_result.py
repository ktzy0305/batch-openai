import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

M = TypeVar("M", bound=BaseModel)
T = TypeVar("T")


@dataclass
class BatchResultItem:
    """A single item from a completed batch."""

    custom_id: str
    content: str | None
    """Shortcut to choices[0].message.content. None if the request failed."""
    error: dict[str, Any] | None
    """Error dict if the request failed. None on success."""
    raw_response: dict[str, Any] | None
    """Full response.body dict. Use this to access logprobs, usage, finish_reason, etc."""


class BatchResult:
    """The results of a completed batch job."""

    def __init__(self, items: list[BatchResultItem]) -> None:
        self._items = items

    def __iter__(self) -> Iterator[BatchResultItem]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    @property
    def succeeded(self) -> list[BatchResultItem]:
        """Items with a successful response."""
        return [item for item in self._items if item.error is None and item.content is not None]

    @property
    def failed(self) -> list[BatchResultItem]:
        """Items with an error or missing content."""
        return [item for item in self._items if item.error is not None or item.content is None]

    def parse(self, model: type[M]) -> list[M]:
        """
        Validate the content of each succeeded item into a Pydantic model.

        Args:
            model: A Pydantic model class to validate each response against.

        Returns:
            list[M]: Model instances in the same order as .succeeded.

        Raises:
            ValueError: On the first validation failure, including the custom_id.
        """
        results: list[M] = []
        for item in self.succeeded:
            try:
                results.append(model.model_validate_json(item.content))  # type: ignore[arg-type]
            except ValidationError as exc:
                raise ValueError(
                    f"Validation failed for custom_id={item.custom_id!r}: {exc}"
                ) from exc
        return results

    def join(
        self,
        inputs: Iterable[T],
        key: Callable[[T], str],
    ) -> list["JoinedItem[T]"]:
        """
        Correlate results back to the original input objects by custom_id.

        Args:
            inputs: The original input objects passed to BatchRequestBuilder.add().
            key: A callable that maps each input object to the custom_id it was
                 submitted with. Example: ``key=lambda post: f"post-{post.id}"``

        Returns:
            list[JoinedItem[T]]: One entry per input, in the same order.
                JoinedItem.output is None if no matching result was found.
        """
        index = {item.custom_id: item for item in self._items}
        return [JoinedItem(input=inp, output=index.get(key(inp))) for inp in inputs]

    @classmethod
    def _from_jsonl_lines(cls, lines: list[dict[str, Any]]) -> "BatchResult":
        """Factory used by BatchJob to construct a BatchResult from parsed output lines."""
        items = []
        for line in lines:
            custom_id = line["custom_id"]
            top_level_error = line.get("error")

            if top_level_error:
                items.append(
                    BatchResultItem(
                        custom_id=custom_id,
                        content=None,
                        error=top_level_error,
                        raw_response=None,
                    )
                )
                continue

            response_body: dict[str, Any] | None = None
            try:
                response_body = line["response"]["body"]
            except (KeyError, TypeError):
                logger.warning(
                    "Unexpected response structure for custom_id=%r; missing 'response.body'",
                    custom_id,
                )

            if response_body is None:
                items.append(
                    BatchResultItem(
                        custom_id=custom_id,
                        content=None,
                        error={"message": "Missing response body"},
                        raw_response=None,
                    )
                )
                continue

            api_error = response_body.get("error")
            if api_error:
                items.append(
                    BatchResultItem(
                        custom_id=custom_id,
                        content=None,
                        error=api_error,
                        raw_response=response_body,
                    )
                )
                continue

            content: str | None = None
            try:
                content = response_body["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                logger.warning(
                    "Could not extract content from choices for custom_id=%r", custom_id
                )

            items.append(
                BatchResultItem(
                    custom_id=custom_id,
                    content=content,
                    error=None,
                    raw_response=response_body,
                )
            )

        return cls(items)


@dataclass
class JoinedItem(Generic[T]):
    """A paired input and its corresponding batch result."""

    input: T
    output: BatchResultItem | None
    """The matching BatchResultItem, or None if no result was found for this input."""
