# CLI Guide

The `openai-batch` command lets you manage batch jobs from the terminal without writing code. It reads `OPENAI_API_KEY` from the environment or a `.env` file for commands that call the API.

---

## Installation

The CLI is installed automatically with the package:

```bash
pip install openai-batch
# or
uv add openai-batch
```

Verify the installation:

```bash
openai-batch --help
```

```
usage: openai-batch [-h] [--registry PATH] {list,status,cancel,download} ...

Manage OpenAI batch jobs via the local registry and API.

positional arguments:
  {list,status,cancel,download}
    list                List all batches tracked in the local registry
    status              Show the live status of a batch
    cancel              Cancel a running batch
    download            Download batch result JSONL

options:
  -h, --help            show this help message and exit
  --registry PATH       Registry directory (default: ~/.openai_batch)
```

---

## Commands

### `list`

List all batches tracked in the local registry. **No API call — reads SQLite only.**

```bash
openai-batch list
```

```
BATCH ID                 DESCRIPTION              STATUS         CREATED
batch_abc123             persona generation       completed      2026-04-13 10:00 UTC
batch_xyz456             llm-evaluator            in_progress    2026-04-13 11:30 UTC
batch_def789             nightly eval             cancelled      2026-04-12 23:00 UTC
```

Use `--registry` to point at a non-default database:

```bash
openai-batch --registry ./my_project/.batch list
```

---

### `status <batch_id>`

Fetch the current status of a batch directly from the OpenAI API and display request counts.

```bash
openai-batch status batch_abc123
```

```
Batch:       batch_abc123
Description: persona generation
Status:      completed
Requests:    50 total, 48 completed, 2 failed
```

If the batch is tracked in the local registry, its stored status is updated automatically.

---

### `cancel <batch_id>`

Request cancellation of a running batch.

```bash
openai-batch cancel batch_xyz456
```

```
Batch batch_xyz456 cancel requested. Status: cancelling
```

OpenAI processes the cancellation asynchronously — the status will move from `cancelling` to `cancelled` within a few minutes. Run `status` again to confirm:

```bash
openai-batch status batch_xyz456
# Status: cancelled
```

---

### `download <batch_id>`

Download the result JSONL for a completed batch. Output and error records are merged into a single stream.

**To stdout** (pipe into `jq`, redirect to a file, etc.):

```bash
openai-batch download batch_abc123
```

```json
{"id":"batch_req_001","custom_id":"persona-001","response":{"status_code":200,"body":{...}},"error":null}
{"id":"batch_req_002","custom_id":"persona-002","response":{"status_code":200,"body":{...}},"error":null}
```

**To a file:**

```bash
openai-batch download batch_abc123 --output results.jsonl
# Wrote 48 records to results.jsonl
```

The command exits with code `1` if the batch is not yet in a terminal state (`completed`, `failed`, `expired`, or `cancelled`):

```bash
openai-batch download batch_xyz456
# Batch is not in a terminal state (status='in_progress'). Try again later.
```

---

## Common Workflows

### Workflow 1 — Submit in code, monitor from terminal

Submit a batch from Python, then track it without keeping the script running:

```python
# submit.py
from openai import OpenAI
from openai_batch import BatchRequestBuilder, BatchRegistry

client = OpenAI()
registry = BatchRegistry()

builder = BatchRequestBuilder()
# ... builder.add(...)

job = builder.submit(client, description="nightly eval")
registry.track(job)
print(f"Submitted: {job.batch_id}")
```

```bash
python submit.py
# Submitted: batch_abc123

# Check back later — no Python needed
openai-batch status batch_abc123
openai-batch download batch_abc123 --output results.jsonl
```

---

### Workflow 2 — Reconnect after a restart

If a batch was submitted in a previous session and tracked in the registry:

```bash
# Find the batch ID
openai-batch list

# Check if it's done
openai-batch status batch_abc123

# Download when completed
openai-batch download batch_abc123 --output results.jsonl
```

To process results back in Python:

```python
import json
from openai_batch import BatchResult

lines = [json.loads(l) for l in open("results.jsonl")]
result = BatchResult._from_jsonl_lines(lines)
# result.succeeded, result.failed, result.parse(MyModel), etc.
```

---

### Workflow 3 — Inspect raw results with `jq`

```bash
# Pretty-print a single record
openai-batch download batch_abc123 | head -1 | jq .

# Extract all custom_ids
openai-batch download batch_abc123 | jq -r '.custom_id'

# Count failed responses
openai-batch download batch_abc123 | jq 'select(.error != null)' | wc -l

# Extract message content from all successful responses
openai-batch download batch_abc123 \
  | jq -r 'select(.error == null) | .response.body.choices[0].message.content'
```

---

## Registry Location

The default registry is stored at `~/.openai_batch/registry.db` (SQLite).

Override with `--registry` for project-specific isolation:

```bash
# Store registry alongside your project
openai-batch --registry ./my_project/.batch list

# Or set it via environment variable in your shell profile
export OPENAI_BATCH_REGISTRY=~/.openai_batch_work
openai-batch list
```

> **Note:** `--registry` accepts a directory path, not a file path. The `registry.db` file is created inside that directory automatically.
