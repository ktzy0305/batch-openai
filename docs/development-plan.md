# batch-openai Development Plan

## Goal

A Python package (`batch-openai`) that eliminates the boilerplate of OpenAI's Batch API. The raw API requires ~50 lines and 7 manual steps every time; this library does it in ~10.

## Use Cases

1. **LLM as a Judge** — batch evaluation of model/prompt quality across large datasets
2. **Synthetic Data Generation** — generate large volumes of structured data cost-efficiently
3. **Bulk Document Labelling, Extraction, or Summarization** — process large document sets in one API call
4. **Bulk Content Generation** — marketing, social media, content pipelines
5. **Bulk Content Transformation** — translation, paraphrasing, reformatting

---

## MVP (v0.1.0) — Implemented

Core lifecycle: build → submit → wait → parse.

### Public API

```python
from batch_openai import BatchRequestBuilder, BatchJob, BatchResult, BatchResultItem, BatchJobError
```

| Class | Responsibility |
|---|---|
| `BatchRequestBuilder` | Accumulate requests, write JSONL, submit as a batch |
| `BatchJob` | Hold batch/file IDs, poll until terminal state, return results |
| `BatchResult` | Iterate succeeded/failed items, parse into Pydantic models |
| `BatchResultItem` | Single result: `custom_id`, `content`, `error`, `raw_response` |
| `BatchJobError` | Raised when batch ends in `failed`, `expired`, or `cancelled` state |

### Key Design Decisions

- **`.submit()` on the builder** — enforces the correct lifecycle; no dangling `BatchJob` construction
- **Tempfile in `.submit()`** — user never manages a JSONL file path just to do a submit
- **Both `output_file_id` + `error_file_id` fetched** — partial failures surface in `result.failed` rather than crashing
- **`raw_response` on `BatchResultItem`** — exposes full `response.body` for logprobs, usage, finish_reason access
- **`BatchResult` is eagerly materialised** — sufficient for batch sizes the API supports (up to 50k requests)

### Usage Example

```python
from openai import OpenAI
from batch_openai import BatchRequestBuilder, BatchJobError
from pydantic import BaseModel

client = OpenAI()

class Persona(BaseModel):
    name: str
    age_range: str

builder = BatchRequestBuilder()
for post in posts:
    builder.add(
        messages=[{"role": "system", "content": PROMPT.format(post=post)}],
        model="gpt-4o",
        response_format={...},
        custom_id=f"post-{post.id}",  # optional; auto-generated if omitted
    )

job = builder.submit(client, description="persona generation")

result = job.wait(
    poll_interval=60,
    on_progress=lambda b: print(b.status, b.request_counts.completed),
)

personas = result.parse(Persona)

for item in result.failed:
    print(item.custom_id, item.error)
```

---

## Beta (v0.2.0) — Implemented

### Local `BatchRegistry` (SQLite)

Persist batch/file IDs locally so jobs can be reconnected across sessions. Eliminates the `file_ids.json` / `batch_ids.json` pattern users currently manage by hand.

```python
from batch_openai import BatchRegistry

registry = BatchRegistry()            # stores to ~/.batch_openai/ by default
job = registry.get("persona generation")
result = job.wait()
```

### `.join(inputs, key)` — Input/Output Correlation

Map results back to original input objects by `custom_id`, removing the manual string-splitting pattern.

```python
for item in result.join(posts, key=lambda p: p.id):
    print(item.input.content, item.output.name)
```

---

## Beta (v0.3.0) — Implemented

### 1. Auto-retry on Transient API Errors

All OpenAI API calls wrapped with exponential backoff + full jitter. Covers connection errors, timeouts, 429 rate limits, 5xx server errors. Auth errors (401) get one retry based on observed transient failures.

```python
# Transparent — no user-facing API change
job = builder.submit(client)   # files.create + batches.create both retry
result = job.wait()            # batches.retrieve + files.content both retry
```

### 2. Structured Exception Hierarchy

```python
from batch_openai import (
    OpenAIBatchError,       # base
    BatchTransientError,    # retries exhausted (429/5xx/connection)
    BatchAuthError,         # 401 after single retry
    BatchValidationError,   # 400/422 — non-retryable
    BatchJobError,          # batch ended in failed/expired/cancelled
    BatchParseError,        # output parsing failure
)
```

### 3. Unit Test Suite

`tests/test_retry.py` — 11 tests covering all retry scenarios. Fully mocked, no network access required.

### 4. CLI Skeleton

Provides ops-level visibility into batches without writing code. Uses stdlib `argparse`, zero dependencies.

```python
# Entry point: `batch-openai`
batch-openai list                          # show all tracked batches (no API call)
batch-openai status batch_abc123           # live status from OpenAI API
batch-openai cancel batch_abc123           # cancel a running batch
batch-openai download batch_abc123         # JSONL to stdout
batch-openai download batch_abc123 -o out.jsonl  # JSONL to file
```

`tests/test_cli.py` — 10 unit tests, fully mocked.

---

## Beta (v0.4.0) — In Progress

### 1. Async Support

<<<<<<< HEAD
Adds async methods to the existing `BatchRequestBuilder` and `BatchJob` classes. No separate async classes — the same builder and job objects are used for both sync and async workflows.

| Sync | Async equivalent |
|---|---|
| `builder.submit(client)` | `await builder.async_submit(async_client)` |
| `job.wait(...)` | `await job.await_completion(...)` |
| `BatchJob.from_id(client, id)` | `await BatchJob.async_from_id(async_client, id)` |

Example usage:

```python
import asyncio
from openai import AsyncOpenAI
from batch_openai import BatchRequestBuilder, BatchJobError
from pydantic import BaseModel

class Persona(BaseModel):
    name: str
    age_range: str

async def main():
    client = AsyncOpenAI()
    builder = BatchRequestBuilder()

    for post in posts:
        builder.add(
            messages=[{"role": "system", "content": PROMPT.format(post=post)}],
            model="gpt-4o",
            response_format={...},
            custom_id=f"post-{post.id}",
        )

    job = await builder.async_submit(client, description="async persona generation")

    result = await job.await_completion(
        poll_interval=60,
        on_progress=lambda b: print(b.status, b.request_counts.completed),
    )

    personas = result.parse(Persona)
    for item in result.failed:
        print(item.custom_id, item.error)

asyncio.run(main())
```

`on_progress` accepts both sync and async callables. The async path uses `asyncio.sleep` for polling so it does not block the event loop.

=======
```python
await job.await_completion(
    poll_interval=60,
    on_progress=lambda b: print(b.status, b.request_counts.completed),
)
```

>>>>>>> e55c84e (feat: async support)
### 2. Cost Estimation Before Submission

When building a batch, add a method to estimate total cost based on input token counts and model pricing. Note that we can only reliably estimate input tokens, not output tokens, so this will be a lower bound.

```python
estimated_cost = builder.estimate_cost(client)
print(f"Estimated cost: ${estimated_cost:.2f}")
```

### 3. Request Deduplication by Content Hash

When adding requests to the builder, compute a hash of the input content (e.g. messages + parameters) and check if an identical request has already been added. If so, reuse the same `custom_id` and avoid submitting duplicate requests. This is especially useful for large datasets with repeated inputs.

```python
builder.add(
    messages=[{"role": "system", "content": PROMPT.format(post=post)}],
    model="gpt-4o",
    response_format={...},
    custom_id=f"post-{post.id}",
    deduplicate=True,  # new parameter to enable deduplication
)
```
