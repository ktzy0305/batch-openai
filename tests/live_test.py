"""
Live end-to-end test for batch-openai (MVP + v1).
Run with: python tests/live_test.py
Requires OPENAI_API_KEY to be set.
"""

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict

from batch_openai import (
    BatchJob,
    BatchJobError,
    BatchRegistry,
    BatchRequestBuilder,
    BatchTransientError,
    OpenAIBatchError,
)

MODEL = "gpt-4o-mini"
COUNTRIES = ["France", "Japan", "Brazil"]


class Capital(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: str
    capital: str
    fun_fact: str


def strip_titles(obj: Any) -> Any:
    """Recursively remove 'title' keys from a JSON schema dict."""
    if isinstance(obj, dict):
        return {k: strip_titles(v) for k, v in obj.items() if k != "title"}
    if isinstance(obj, list):
        return [strip_titles(v) for v in obj]
    return obj


openai_schema = strip_titles(deepcopy(Capital.model_json_schema()))

CAPITAL_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "capital_response",
        "schema": openai_schema,
        "strict": True,
    },
}


@dataclass
class CountryInput:
    index: int
    name: str


def show_progress(batch: Any) -> None:
    rc = batch.request_counts
    print(f"  status={batch.status}  completed={rc.completed}/{rc.total}  failed={rc.failed}")


def _submit_and_wait(
    builder: BatchRequestBuilder,
    client: OpenAI,
    registry: BatchRegistry,
    description: str,
) -> Any:
    """Submit a builder, track it, wait for completion, and update the registry status."""
    job = builder.submit(client, description=description)
    registry.track(job)
    print(f"Submitted batch: {job.batch_id}")
    try:
        result = job.wait(poll_interval=15, on_progress=show_progress)
    except BatchJobError as e:
        # Batch reached a terminal state other than "completed" (failed/expired/cancelled).
        print(f"Batch ended with non-completed status: {e.status}")
        raise
    except BatchTransientError as e:
        # All retries exhausted — API was unavailable for an extended period.
        print(
            f"API unavailable after retries: status_code={e.status_code} request_id={e.request_id}"
        )
        raise
    except OpenAIBatchError as e:
        print(f"Unexpected batch error: {e}")
        raise
    finally:
        registry.update_status(job.batch_id, job.status)
    return job, result


def test_plain_text(client: OpenAI, registry: BatchRegistry) -> BatchJob:
    """Test 1: plain text responses. Returns the completed job for use in later tests."""
    print("\n=== Test 1: Plain text responses ===")

    builder = BatchRequestBuilder()
    for i, country in enumerate(COUNTRIES):
        builder.add(
            messages=[
                {"role": "user", "content": f"Name the capital of {country}. One word only."}
            ],
            model=MODEL,
            max_completion_tokens=10,
            temperature=0.0,
            custom_id=f"capital-plain-{i}",
        )

    print(f"Prepared {len(builder)} requests")
    job, result = _submit_and_wait(builder, client, registry, "live test — plain text")
    print(f"  (tracked in registry as {job.batch_id})")

    print(f"\nSucceeded: {len(result.succeeded)}  Failed: {len(result.failed)}")
    for item in result.succeeded:
        print(f"  {item.custom_id}: {item.content!r}")
    for item in result.failed:
        print(f"  FAILED {item.custom_id}: {item.error}")

    return job


def test_structured_output(client: OpenAI, registry: BatchRegistry) -> None:
    """Test 2: structured output + Pydantic parse + .join()."""
    print("\n=== Test 2: Structured output + Pydantic parse + join() ===")

    inputs = [CountryInput(index=i, name=country) for i, country in enumerate(COUNTRIES)]

    builder = BatchRequestBuilder()
    for inp in inputs:
        builder.add(
            messages=[
                {"role": "user", "content": f"Give me the capital of {inp.name} and a fun fact."}
            ],
            model=MODEL,
            response_format=CAPITAL_SCHEMA,
            temperature=0.0,
            custom_id=f"capital-structured-{inp.index}",
        )

    _, result = _submit_and_wait(builder, client, registry, "live test — structured output")

    capitals: list[Capital] = result.parse(Capital)
    print(f"\nParsed {len(capitals)} Capital objects:")
    for cap in capitals:
        print(f"  {cap.country}: {cap.capital} — {cap.fun_fact}")

    print("\nJoined results:")
    for joined in result.join(inputs, key=lambda inp: f"capital-structured-{inp.index}"):
        if joined.output is not None and joined.output.content is not None:
            print(f"  [{joined.input.name}] -> {joined.output.content[:60]!r}...")
        else:
            print(f"  [{joined.input.name}] -> no result")


def test_logprobs(client: OpenAI, registry: BatchRegistry) -> None:
    """Test 3: raw_response access (logprobs)."""
    print("\n=== Test 3: raw_response / logprobs ===")

    builder = BatchRequestBuilder()
    builder.add(
        messages=[{"role": "user", "content": "Is Paris the capital of France? Reply Yes or No."}],
        model="gpt-4o-mini",  # logprobs not supported on all models
        max_tokens=1,
        temperature=0.0,
        logprobs=True,
        top_logprobs=5,
        custom_id="logprob-test",
    )

    _, result = _submit_and_wait(builder, client, registry, "live test — logprobs")

    if result.failed:
        print("\nLogprob test failed:")
        for item in result.failed:
            print(f"  {item.custom_id}: {item.error}")
        return

    item = result.succeeded[0]
    print(f"\ncontent: {item.content!r}")
    top = item.raw_response["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
    print("top logprobs:")
    for lp in top:
        print(f"  {lp['token']!r}: {lp['logprob']:.4f}")


def test_registry(registry: BatchRegistry) -> None:
    """Test 4: list all tracked jobs from the registry."""
    print("\n=== Test 4: BatchRegistry contents ===")
    for record in registry.list():
        print(f"  {record.batch_id}  status={record.status}  desc={record.description!r}")


def test_reconnect(client: OpenAI, batch_id: str) -> None:
    """Test 5: reconnect to an existing batch via BatchJob.from_id."""
    print("\n=== Test 5: BatchJob.from_id (reconnect) ===")
    reconnected = BatchJob.from_id(client, batch_id)
    print(f"  Reconnected to {reconnected.batch_id}")
    print(f"  status={reconnected.status}  description={reconnected.description!r}")


def main() -> None:
    load_dotenv()
    client = OpenAI()
    registry = BatchRegistry()

    job = test_plain_text(client, registry)
    test_structured_output(client, registry)
    test_logprobs(client, registry)
    test_registry(registry)
    test_reconnect(client, job.batch_id)


if __name__ == "__main__":
    main()
