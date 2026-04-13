# Before vs After: batch-openai

This document compares two scripts written without `batch-openai` against their equivalent implementations using the library. Both pairs use identical data, models, and output — only the batch lifecycle differs.

- Before: [`src/examples/before/`](../src/examples/before/)
- After: [`src/examples/after/`](../src/examples/after/)

---

## Overview

The comparison focuses on the **batch lifecycle** — everything needed to go from a list of inputs to a list of parsed results. Domain-specific logic (prompt construction, logprob math, Pydantic models) is the same in both versions and excluded from the count.

| Script | Before (lifecycle LOC) | After (lifecycle LOC) | Reduction |
|---|---|---|---|
| LLM Evaluator | ~80 | ~26 | **68%** |
| Persona Generation | ~71 | ~16 | **77%** |

---

## Persona Generation

**Before:** [`src/examples/before/persona_generation.py`](../src/examples/before/persona_generation.py)
**After:** [`src/examples/after/persona_generation.py`](../src/examples/after/persona_generation.py)

### Before — batch lifecycle (~71 lines)

```python
# 1. Build request dicts manually (16 lines)
batch_requests: list[dict[str, Any]] = []
for i, post in enumerate(POSTS):
    batch_requests.append(
        {
            "custom_id": f"persona-{i + 1:03d}",
            "method": "POST",
            "url": "/v1/chat/completions",
            "body": {
                "model": MODEL,
                "messages": [
                    {"role": "system", "content": PERSONA_PROMPT.format(**post)}
                ],
                "response_format": PERSONA_SCHEMA,
            },
        }
    )

# 2. Write to a JSONL file on disk (4 lines)
jsonl_path = Path("./persona_requests.jsonl")
_save_jsonl(batch_requests, jsonl_path)
print(f"Wrote {len(batch_requests)} requests to {jsonl_path}")

# 3. Upload file (4 lines)
with open(jsonl_path, "rb") as f:
    uploaded_file = client.files.create(file=f, purpose="batch")

# 4. Create batch (7 lines)
batch_obj = client.batches.create(
    input_file_id=uploaded_file.id,
    endpoint="/v1/chat/completions",
    completion_window="24h",
    metadata={"description": "persona generation"},
)

# 5. Persist batch ID to disk to survive process restart (7 lines)
state_path = Path("./persona_batch_state.json")
with open(state_path, "w", encoding="utf-8") as f:
    json.dump({"batch_id": batch_obj.id, "file_id": uploaded_file.id}, f)

# 6. Poll until terminal state (10 lines)
while True:
    batch_obj = client.batches.retrieve(batch_obj.id)
    rc = batch_obj.request_counts
    print(f"  {batch_obj.status}: {rc.completed}/{rc.total} completed")
    if batch_obj.status in TERMINAL_STATES:
        break
    time.sleep(30)

# 7. Download output file and parse JSONL line by line (12 lines)
file_response = client.files.content(batch_obj.output_file_id)
responses: list[dict[str, Any]] = []
for line in file_response.text.strip().splitlines():
    if not line:
        continue
    try:
        responses.append(json.loads(line))
    except json.JSONDecodeError as exc:
        print(f"Error decoding line: {exc}")

# 8. Navigate nested response dict and validate with Pydantic (11 lines)
personas: list[Persona] = []
n_fail = 0
for response in responses:
    if response.get("error"):
        n_fail += 1
        continue
    persona = Persona.model_validate_json(
        response["response"]["body"]["choices"][0]["message"]["content"]
    )
    personas.append(persona)
```

**Pain points in the "before" version:**
- Must write a temp file to disk just to upload it
- Batch ID and file ID must be persisted to a JSON file to survive a restart
- No retry on transient upload/create failures
- Manual JSONL parsing with per-line try/except
- Deeply nested `response["response"]["body"]["choices"][0]["message"]["content"]` path

### After — batch lifecycle (~16 lines)

```python
builder = BatchRequestBuilder()
for i, post in enumerate(POSTS):
    builder.add(
        messages=[{"role": "system", "content": PERSONA_PROMPT.format(**post)}],
        model=MODEL,
        response_format=PERSONA_SCHEMA,
        custom_id=f"persona-{i + 1:03d}",
    )

job = builder.submit(client, description="persona generation")
# registry.track(job) — one line to persist the ID across restarts

result = job.wait(poll_interval=30)
personas = result.parse(Persona)
```

### What changed

| Concern | Before | After |
|---|---|---|
| Request construction | Manual dict with `method`, `url`, `body` keys | `builder.add(messages, model, **params)` |
| JSONL file | Written to disk, path managed manually | Handled internally by `submit()` |
| File upload | `client.files.create(file=open(...))` | Inside `submit()` |
| Batch creation | `client.batches.create(...)` | Inside `submit()` |
| Session persistence | `batch_state.json` written to disk | `registry.track(job)` → SQLite |
| Polling | Manual `while True` + `time.sleep(30)` | `job.wait(poll_interval=...)` |
| Retry on failure | None | Automatic exponential backoff |
| Output parsing | Manual JSONL loop + nested dict path | `result.parse(Persona)` |

---

## LLM Evaluator

**Before:** [`src/examples/before/llm_as_an_evaluator.py`](../src/examples/before/llm_as_an_evaluator.py)
**After:** [`src/examples/after/llm_as_an_evaluator.py`](../src/examples/after/llm_as_an_evaluator.py)

Evaluates therapist-AI conversations on 8 quality aspects using logprobs.

### Before — batch lifecycle (~80 lines)

```python
# 1. Build request dicts — one per (conversation × aspect) (20 lines)
batch_requests: list[dict[str, Any]] = []
for conv in CONVERSATIONS:
    transcript = _transcript(conv["dialogue"])
    for aspect_name, question in ASPECTS:
        prompt = EVALUATION_PROMPT.format(question=question, conversation=transcript)
        batch_requests.append(
            {
                "custom_id": f"{conv['conversation_id']}-{aspect_name}",
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": {
                    "model": MODEL,
                    "messages": [{"role": "system", "content": prompt}],
                    "max_tokens": 1,
                    "logprobs": True,
                    "top_logprobs": 5,
                    "temperature": 0.0,
                },
            }
        )

# 2. Write to JSONL file (3 lines)
jsonl_path = Path("./eval_requests.jsonl")
_save_jsonl(batch_requests, jsonl_path)

# 3. Upload file (4 lines)
with open(jsonl_path, "rb") as f:
    uploaded_file = client.files.create(file=f, purpose="batch")

# 4. Create batch (7 lines)
batch_obj = client.batches.create(
    input_file_id=uploaded_file.id,
    endpoint="/v1/chat/completions",
    completion_window="24h",
    metadata={"description": "llm-evaluator therapist conversations"},
)

# 5. Persist batch ID to survive restart (4 lines)
state_path = Path("./eval_batch_state.json")
with open(state_path, "w", encoding="utf-8") as f:
    json.dump({"batch_id": batch_obj.id}, f)

# 6. Poll until terminal state (7 lines)
while True:
    batch_obj = client.batches.retrieve(batch_obj.id)
    rc = batch_obj.request_counts
    print(f"  {batch_obj.status}: {rc.completed}/{rc.total} completed")
    if batch_obj.status in TERMINAL_STATES:
        break
    time.sleep(30)

# 7. Download output and parse JSONL line by line (10 lines)
file_response = client.files.content(batch_obj.output_file_id)
responses: list[dict[str, Any]] = []
for line in file_response.text.strip().splitlines():
    if not line:
        continue
    try:
        responses.append(json.loads(line))
    except json.JSONDecodeError as exc:
        print(f"Error decoding line: {exc}")

# 8. Build lookup dict + iterate in original order (25 lines)
result_map = {r["custom_id"]: r for r in responses}
for conv in CONVERSATIONS:
    for aspect_name, _ in ASPECTS:
        custom_id = f"{conv['conversation_id']}-{aspect_name}"
        response = result_map.get(custom_id)
        top_lps = (
            response["response"]["body"]["choices"][0]
            ["logprobs"]["content"][0]["top_logprobs"]
        )
        prob_yes = next(
            (math.exp(lp["logprob"]) for lp in top_lps if lp["token"] == "Yes"), 0.0
        )
```

**Pain points in the "before" version:**
- Manual dict construction for every request (method, url, body, custom_id)
- `eval_batch_state.json` on disk is the only way to survive a restart
- Manual `while True` polling loop with no backoff
- `custom_id` must be parsed or used as a dict key to correlate results to inputs
- No retry on any API call

### After — batch lifecycle (~26 lines)

```python
eval_keys: list[EvalKey] = []
builder = BatchRequestBuilder()

for conv in CONVERSATIONS:
    transcript = _transcript(conv["dialogue"])
    for aspect_name, question in ASPECTS:
        prompt = EVALUATION_PROMPT.format(question=question, conversation=transcript)
        builder.add(
            messages=[{"role": "system", "content": prompt}],
            model=MODEL,
            max_tokens=1,
            logprobs=True,
            top_logprobs=5,
            temperature=0.0,
            custom_id=f"{conv['conversation_id']}-{aspect_name}",
        )
        eval_keys.append(EvalKey(conv["conversation_id"], aspect_name))

job = builder.submit(client, description="llm-evaluator therapist conversations")
registry.track(job)  # persists ID — no JSON files needed

result = job.wait(poll_interval=30)

# join() correlates results back to inputs without dict lookup or string parsing
for joined in result.join(eval_keys, key=lambda k: f"{k.conversation_id}-{k.aspect_name}"):
    top_lps = joined.output.raw_response["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
    prob_yes = next((math.exp(lp["logprob"]) for lp in top_lps if lp["token"] == "Yes"), 0.0)
```

### What changed

| Concern | Before | After |
|---|---|---|
| Request construction | Manual dict (20 lines) | `builder.add(...)` loop |
| JSONL file | Written to disk, path managed manually | Handled internally by `submit()` |
| State across restarts | `eval_batch_state.json` on disk | `registry.track(job)` |
| Polling | Manual `while True` + `time.sleep(30)` | `job.wait(poll_interval=...)` |
| Output correlation | `result_map = {r["custom_id"]: r for r in responses}` | `result.join(eval_keys, key=...)` |
| Retry | None | Automatic |
