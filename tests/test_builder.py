import pytest

from batch_openai import BatchRequestBuilder

MESSAGES = [{"role": "user", "content": "hi"}]


def _ids(builder: BatchRequestBuilder) -> list[str]:
    return [req["custom_id"] for req in builder._requests]


def test_explicit_duplicate_custom_id_raises() -> None:
    builder = BatchRequestBuilder()
    builder.add(MESSAGES, custom_id="post-1")

    with pytest.raises(ValueError, match="post-1"):
        builder.add(MESSAGES, custom_id="post-1")

    assert _ids(builder) == ["post-1"]


def test_auto_id_skips_ids_already_used_explicitly() -> None:
    builder = BatchRequestBuilder()
    builder.add(MESSAGES, custom_id="request-0001")
    builder.add(MESSAGES)
    builder.add(MESSAGES)

    ids = _ids(builder)
    assert len(ids) == len(set(ids)), ids
