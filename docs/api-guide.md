# API Guide

Complete reference for all public classes in `batch-openai`.

```python
from batch_openai import (
    BatchRequestBuilder,
    BatchJob,
    BatchResult,
    BatchResultItem,
    JoinedItem,
    BatchRegistry,
    BatchRecord,
    OpenAIBatchError,
    BatchJobError,
    BatchTransientError,
    BatchAuthError,
    BatchValidationError,
    BatchParseError,
)
```

---

## BatchRequestBuilder

Accumulates chat completion requests and submits them as a single batch.

```python
from batch_openai import BatchRequestBuilder

builder = BatchRequestBuilder()
```

### `.add(messages, *, custom_id, model, **openai_params) → self`

Add one request to the builder.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `messages` | `list[dict]` | required | OpenAI messages list |
| `custom_id` | `str \| None` | `None` | Unique ID. Auto-generated as `"request-NNNN"` if omitted |
| `model` | `str` | `"gpt-4o"` | OpenAI model name |
| `**openai_params` | `Any` | — | Any chat completion parameter (see note below) |

Returns `self` for optional chaining.

> **Model compatibility:** Parameters differ across model generations.
> `gpt-4o` / `gpt-4o-mini` use `max_tokens` and support `temperature`.
> `gpt-5.x` use `max_completion_tokens` and do not support `temperature` or `logprobs`.
> Passing an unsupported parameter causes a `400 BadRequestError` — not retried.

```python
# Plain text
builder.add(
    messages=[{"role": "user", "content": "Summarise this: ..."}],
    model="gpt-4o-mini",
    max_tokens=200,
    temperature=0.3,
    custom_id="doc-001",
)

# Structured output
builder.add(
    messages=[{"role": "user", "content": "Extract: ..."}],
    model="gpt-4o-mini",
    response_format={"type": "json_object"},
    custom_id="extract-001",
)

# Logprobs
builder.add(
    messages=[{"role": "user", "content": "Is this positive? Yes or No."}],
    model="gpt-4o-mini",
    max_tokens=1,
    logprobs=True,
    top_logprobs=5,
    temperature=0.0,
)

# Chaining
builder.add(...).add(...).add(...)
```

### `.submit(client, *, description=None) → BatchJob`

Upload all accumulated requests and create the batch in one call. Returns a `BatchJob`.

```python
from openai import OpenAI

client = OpenAI()
job = builder.submit(client, description="nightly eval")
print(job.batch_id)  # batch_abc123
```

Internally: writes a temp JSONL file → uploads via `files.create` → calls `batches.create` → deletes temp file. All calls are retried automatically on transient errors. The file handle is seeked to 0 before each retry so the upload is always complete.

### `.async_submit(client, *, description=None) → BatchJob` *(coroutine)*

Async version of `.submit()`. Use with an `AsyncOpenAI` client. Returns a `BatchJob` ready for `await_completion()`.

```python
import asyncio
from openai import AsyncOpenAI
from batch_openai import BatchRequestBuilder

async def main():
    client = AsyncOpenAI()
    builder = BatchRequestBuilder()
    builder.add(messages=[{"role": "user", "content": "Summarise: ..."}], model="gpt-4o-mini")

    job = await builder.async_submit(client, description="async run")
    result = await job.await_completion(poll_interval=60)
    print(f"{len(result.succeeded)} succeeded")

asyncio.run(main())
```

### `.to_jsonl(path) → Path`

Write all accumulated requests to a JSONL file without submitting.

```python
from pathlib import Path

path = builder.to_jsonl("./requests.jsonl")
```

### `len(builder)`

Number of requests accumulated so far.

---

## BatchJob

Manages the lifecycle of a submitted batch.

Each `BatchJob` carries an internal sync/async mode set at creation time. Sync jobs (created via `submit()` or `from_id()`) must use `wait()`; async jobs (created via `async_submit()` or `async_from_id()`) must use `await_completion()`. Calling the wrong method raises `TypeError`.

### `.wait(*, poll_interval=30.0, on_progress=None) → BatchResult`

Block until the batch reaches a terminal state (`completed`, `failed`, `expired`, `cancelled`). Polls every `poll_interval` seconds.

Only available on jobs created via `submit()` or `from_id()`. Raises `TypeError` if called on an async job.

```python
from openai import OpenAI
from batch_openai import BatchRequestBuilder

client = OpenAI()
job = BatchRequestBuilder().add(...).submit(client, description="my batch")

result = job.wait(
    poll_interval=60,
    on_progress=lambda b: print(b.status, b.request_counts.completed, "/", b.request_counts.total),
)
```

`on_progress` receives an `openai.types.Batch` object after each poll. Use `batch.request_counts.completed`, `.failed`, `.total` for progress tracking.

Raises `BatchJobError` if the terminal status is not `"completed"`.

### `BatchJob.from_id(client, batch_id) → BatchJob`

Reconstruct a sync `BatchJob` from an existing batch ID. Makes one API call to retrieve the current state.

```python
from openai import OpenAI
from batch_openai import BatchJob

client = OpenAI()
job = BatchJob.from_id(client, "batch_abc123")
print(job.status)
result = job.wait()
```

### Async methods

The async constructors produce async jobs. Use these when calling from an `asyncio` event loop — they yield the event loop during polling and API calls instead of blocking.

#### `await builder.async_submit(client, *, description=None) → BatchJob`

See [`BatchRequestBuilder.async_submit`](#async_submit) above.

#### `.await_completion(*, poll_interval=30.0, on_progress=None) → BatchResult`

Async version of `.wait()`. Only available on jobs created via `async_submit()` or `async_from_id()`. Raises `TypeError` if called on a sync job.

`on_progress` accepts both sync and async callables.

```python
result = await job.await_completion(
    poll_interval=60,
    on_progress=lambda b: print(b.status, b.request_counts.completed),
)
```

#### `await BatchJob.async_from_id(client, batch_id) → BatchJob`

Reconstruct an async `BatchJob` from an existing batch ID. Requires an `AsyncOpenAI` client. The returned job must use `await_completion()`.

```python
from openai import AsyncOpenAI
from batch_openai import BatchJob

async_client = AsyncOpenAI()
job = await BatchJob.async_from_id(async_client, "batch_abc123")
result = await job.await_completion()
```

### Async methods

All sync methods have async counterparts. Use these when calling from an `asyncio` event loop — they release the event loop during polling and API calls instead of blocking.

#### `.await_completion(*, poll_interval=30.0, on_progress=None) → BatchResult`

Async version of `.wait()`. Requires the job to have been created via `async_submit()` or `async_from_id()` (i.e. with an `AsyncOpenAI` client). Raises `TypeError` otherwise.

`on_progress` accepts both sync and async callables.

```python
result = await job.await_completion(
    poll_interval=60,
    on_progress=lambda b: print(b.status, b.request_counts.completed),
)
```

#### `BatchJob.async_from_id(client, batch_id) → BatchJob` *(coroutine)*

Async version of `from_id()`. Reconnect to an existing batch using an `AsyncOpenAI` client.

```python
from openai import AsyncOpenAI

async_client = AsyncOpenAI()
job = await BatchJob.async_from_id(async_client, "batch_abc123")
result = await job.await_completion()
```

### Properties

| Property | Type | Description |
|---|---|---|
| `.batch_id` | `str` | OpenAI batch ID (e.g. `"batch_abc123"`) |
| `.input_file_id` | `str` | Uploaded JSONL file ID |
| `.status` | `str` | Last known status — **does not make a network call** |
| `.description` | `str \| None` | Description from batch metadata |

---

## BatchResult

Returned by `job.wait()` and `await job.await_completion()`. Contains all result items (succeeded and failed).

### `.succeeded` and `.failed`

```python
print(f"{len(result.succeeded)} succeeded, {len(result.failed)} failed")

for item in result.succeeded:
    print(item.custom_id, item.content)

for item in result.failed:
    print(item.custom_id, item.error)
```

### `.parse(Model) → list[Model]`

Parse `.content` of every succeeded item into a Pydantic model. Skips items where content is `None`. Raises `BatchParseError` on validation failure.

```python
from pydantic import BaseModel

class Summary(BaseModel):
    title: str
    key_points: list[str]

summaries: list[Summary] = result.parse(Summary)
```

Requires that each request used `response_format={"type": "json_object"}` or `"json_schema"`.

### `.join(inputs, key) → list[JoinedItem[T]]`

Correlate result items back to original input objects by `custom_id`. Returns one `JoinedItem` per input — even if no result was found (`.output` will be `None`).

```python
from dataclasses import dataclass

@dataclass
class Document:
    id: int
    text: str

docs = [Document(1, "..."), Document(2, "...")]

# key must return the custom_id used when calling builder.add()
for joined in result.join(docs, key=lambda doc: f"doc-{doc.id}"):
    print(joined.input.text)       # original Document
    if joined.output is not None:
        print(joined.output.content)  # the model's response
```

`JoinedItem` fields: `.input: T`, `.output: BatchResultItem | None`.

### Iteration

```python
for item in result:         # iterates all items (succeeded + failed)
    print(item.custom_id)

print(len(result))          # total item count
```

---

## BatchResultItem

A single result from the batch.

| Field | Type | Description |
|---|---|---|
| `.custom_id` | `str` | The ID set in `.add()` |
| `.content` | `str \| None` | `choices[0].message.content`. `None` on error or if finish_reason is not `"stop"` |
| `.error` | `dict \| None` | OpenAI error dict if the request failed. `None` on success |
| `.raw_response` | `dict \| None` | Full `response.body` dict. Use for logprobs, usage, finish_reason |

**Accessing logprobs:**

```python
item = result.succeeded[0]
choices = item.raw_response["choices"]
top_logprobs = choices[0]["logprobs"]["content"][0]["top_logprobs"]

import math
prob_yes = next((math.exp(lp["logprob"]) for lp in top_logprobs if lp["token"] == "Yes"), 0.0)
```

**Accessing token usage:**

```python
usage = item.raw_response["usage"]
print(usage["prompt_tokens"], usage["completion_tokens"])
```

---

## BatchRegistry

Persists batch IDs and metadata in a local SQLite database so jobs can be reconnected after a process restart. Default location: `~/.batch_openai/registry.db`.

```python
from batch_openai import BatchRegistry

registry = BatchRegistry()                      # default path
registry = BatchRegistry("./my_project/.batch") # custom path
```

### `.track(job)`

Save a `BatchJob` to the registry. If the batch ID already exists, updates its status.

```python
job = builder.submit(client, description="eval run")
registry.track(job)
```

### `.get(batch_id, client) → BatchJob`

Reconstruct a `BatchJob` from a tracked ID. Makes one API call. Raises `KeyError` if not found.

```python
job = registry.get("batch_abc123", client)
result = job.wait()
```

### `.update_status(batch_id, status)`

Update the stored status after waiting.

```python
result = job.wait()
registry.update_status(job.batch_id, job.status)
```

### `.list() → list[BatchRecord]`

All tracked batches, newest first.

```python
for record in registry.list():
    print(record.batch_id, record.status, record.description, record.created_at)
```

`BatchRecord` fields: `.batch_id`, `.input_file_id`, `.description`, `.status`, `.created_at` (UTC datetime).

### `.delete(batch_id)`

Remove a batch from the registry.

```python
registry.delete("batch_abc123")
```

---

## Exception Hierarchy

All library exceptions extend `OpenAIBatchError`. Transient errors are **automatically retried** with exponential backoff — you only see the exceptions below after all retries are exhausted.

```
OpenAIBatchError
├── BatchJobError         # .wait() — terminal state other than "completed"
├── BatchTransientError   # retries exhausted (429 / 5xx / connection)
├── BatchAuthError        # 401 after single retry
├── BatchValidationError  # 400 / 422 — bad request, never retried
└── BatchParseError       # result.parse(Model) — Pydantic validation failed
```

| Exception | Attributes | When raised |
|---|---|---|
| `BatchJobError` | `.status`, `.batch_id` | Batch ended in `failed`, `expired`, or `cancelled` |
| `BatchTransientError` | `.status_code`, `.request_id` | All retries exhausted for rate limit / server error |
| `BatchAuthError` | `.status_code`, `.request_id` | 401 persisted after a single retry |
| `BatchValidationError` | `.status_code`, `.param` | Bad request — fix your parameters and resubmit |
| `BatchParseError` | `.custom_id` | Response content failed Pydantic `model_validate_json()` |

```python
from batch_openai import OpenAIBatchError, BatchJobError, BatchTransientError, BatchValidationError

try:
    result = job.wait()
except BatchJobError as e:
    # Batch reached failed/expired/cancelled — inspect or resubmit
    print(f"Batch {e.batch_id} ended with status {e.status!r}")
except BatchTransientError as e:
    # API was unavailable for an extended period
    print(f"API unavailable: {e.status_code} — try again later")
except BatchValidationError as e:
    # Bad request — fix parameters
    print(f"Bad parameter: {e.param}")
except OpenAIBatchError as e:
    print(f"Unexpected error: {e}")
```

---

## Recipes

### Structured output with Pydantic (strict mode)

Pydantic's `model_json_schema()` includes `title` keys that OpenAI's strict mode rejects. Strip them before use:

```python
from copy import deepcopy
from pydantic import BaseModel, ConfigDict

class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")  # required for strict mode
    summary: str
    sentiment: str

def _strip_titles(obj):
    if isinstance(obj, dict):
        return {k: _strip_titles(v) for k, v in obj.items() if k != "title"}
    if isinstance(obj, list):
        return [_strip_titles(v) for v in obj]
    return obj

schema = _strip_titles(deepcopy(Report.model_json_schema()))

response_format = {
    "type": "json_schema",
    "json_schema": {"name": "report", "schema": schema, "strict": True},
}

builder.add(messages=[...], model="gpt-4o-mini", response_format=response_format)
result = builder.submit(client).wait()
reports: list[Report] = result.parse(Report)
```

---

### Mixing models in one batch

Each `.add()` call specifies its own model. Useful for routing simple requests to a cheaper model:

```python
for doc in documents:
    if doc.is_complex:
        builder.add(messages=[...], model="gpt-4o", max_tokens=500)
    else:
        builder.add(messages=[...], model="gpt-4o-mini", max_tokens=100)
```

---

### Reconnecting to a batch after restart

```python
# Session 1 — submit and track
job = builder.submit(client, description="overnight run")
registry.track(job)
print(job.batch_id)  # copy this, or find it later with `batch-openai list`

# Session 2 — reconnect
job = registry.get("batch_abc123", client)
# or without registry:
job = BatchJob.from_id(client, "batch_abc123")

result = job.wait()
```

---

### Handling partial failures

`result.failed` contains items where the API returned an error for that specific request. The batch itself is still `"completed"`:

```python
result = job.wait()  # does not raise even if some requests failed

print(f"{len(result.succeeded)} ok, {len(result.failed)} failed")

for item in result.failed:
    print(f"  {item.custom_id}: {item.error['message']}")

# Re-submit only the failed requests
retry_builder = BatchRequestBuilder()
failed_ids = {item.custom_id for item in result.failed}
for original_request in my_original_requests:
    if original_request.custom_id in failed_ids:
        retry_builder.add(...)
```
