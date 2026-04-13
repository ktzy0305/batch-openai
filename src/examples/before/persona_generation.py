"""
Persona Generation — Before (raw OpenAI API, no batch-openai)
-------------------------------------------------------------
Generates structured user personas from forum posts using strict JSON schema output.
This is the "before" version. The "after" using batch-openai is at:
src/examples/after/persona_generation.py

Same data, same output, same domain logic — only the batch lifecycle differs.

Run:   python src/examples/before/persona_generation.py
Needs: OPENAI_API_KEY in environment or .env file.
"""

import json
import time
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel

MODEL = "gpt-4o-mini"

PERSONA_PROMPT = """\
You are given a post written by someone seeking support on a digital mental health forum.
Read the post and identify a persona by filling all required fields.

Topic: {topic}
Written By: {username}
Post: {post}

Return a JSON object with: name, age_range, gender, background, mental_health_symptoms,
perspective, motivations, emotional_state, needs, conversational_stance, type ("Identified")."""

# Reused verbatim from the original — already correct for strict mode
PERSONA_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "persona_response",
        "schema": {
            "type": "object",
            "properties": {
                "name":                   {"type": "string"},
                "age_range":              {"type": "string"},
                "gender":                 {"type": "string"},
                "background":             {"type": "string"},
                "mental_health_symptoms": {"type": "string"},
                "perspective":            {"type": "string"},
                "motivations":            {"type": "string"},
                "emotional_state":        {"type": "string"},
                "needs":                  {"type": "string"},
                "conversational_stance":  {"type": "string"},
                "type": {"type": "string", "enum": ["Identified", "Diversified"]},
            },
            "required": [
                "name", "age_range", "gender", "background", "mental_health_symptoms",
                "perspective", "motivations", "emotional_state", "needs",
                "conversational_stance", "type",
            ],
            "additionalProperties": False,
        },
        "strict": True,
    },
}


class Persona(BaseModel):
    name: str
    age_range: str
    gender: str
    background: str
    mental_health_symptoms: str
    perspective: str
    motivations: str
    emotional_state: str
    needs: str
    conversational_stance: str
    type: Literal["Identified", "Diversified"]


# Sample posts — mirrors the original DB schema {topic, username, post}
POSTS = [
    {
        "topic": "Overwhelmed by work pressure",
        "username": "stressed_out_dev",
        "post": (
            "I've been working 12-hour days for the past month. My manager keeps adding "
            "more to my plate and I don't know how to say no. I feel like I'm drowning "
            "and starting to resent my job, which I used to love. I can't sleep anymore."
        ),
    },
    {
        "topic": "Struggling with loneliness after moving cities",
        "username": "new_in_town_42",
        "post": (
            "Moved to a new city 6 months ago for a promotion but I haven't made any "
            "real friends. I go home after work and just sit alone. Video calls with my "
            "old friends make it worse somehow. I wonder if the career move was worth it."
        ),
    },
    {
        "topic": "Grief after losing a parent",
        "username": "missing_dad",
        "post": (
            "My father passed away three months ago. Everyone keeps telling me I should "
            "be feeling better by now but I still cry every day. I feel guilty whenever "
            "I have a moment of happiness. He was my biggest supporter."
        ),
    },
]

TERMINAL_STATES = {"completed", "failed", "expired", "cancelled"}


def _save_jsonl(records: list[dict[str, Any]], path: Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")


def main() -> None:
    load_dotenv()
    client = OpenAI()

    # ------------------------------------------------------------------
    # 1. Build request dicts manually — one per post
    # ------------------------------------------------------------------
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

    # ------------------------------------------------------------------
    # 2. Write requests to a JSONL file on disk
    # ------------------------------------------------------------------
    jsonl_path = Path("./persona_requests.jsonl")
    _save_jsonl(batch_requests, jsonl_path)
    print(f"Wrote {len(batch_requests)} requests to {jsonl_path}")

    # ------------------------------------------------------------------
    # 3. Upload the file to the OpenAI Files API
    # ------------------------------------------------------------------
    with open(jsonl_path, "rb") as f:
        uploaded_file = client.files.create(file=f, purpose="batch")
    print(f"Uploaded file: {uploaded_file.id}")

    # ------------------------------------------------------------------
    # 4. Create the batch
    # ------------------------------------------------------------------
    batch_obj = client.batches.create(
        input_file_id=uploaded_file.id,
        endpoint="/v1/chat/completions",
        completion_window="24h",
        metadata={"description": "persona generation"},
    )
    print(f"Batch created: {batch_obj.id}")

    # ------------------------------------------------------------------
    # 5. Persist the batch ID to disk so the process can be restarted
    #    (batch-openai handles this automatically via BatchRegistry)
    # ------------------------------------------------------------------
    state_path = Path("./persona_batch_state.json")
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump({"batch_id": batch_obj.id, "file_id": uploaded_file.id}, f)

    # ------------------------------------------------------------------
    # 6. Poll until the batch reaches a terminal state
    # ------------------------------------------------------------------
    while True:
        batch_obj = client.batches.retrieve(batch_obj.id)
        rc = batch_obj.request_counts
        print(f"  {batch_obj.status}: {rc.completed}/{rc.total} completed")
        if batch_obj.status in TERMINAL_STATES:
            break
        time.sleep(30)

    if batch_obj.status != "completed":
        raise RuntimeError(f"Batch ended with status {batch_obj.status!r}")

    # ------------------------------------------------------------------
    # 7. Download the output file and parse JSONL line by line
    # ------------------------------------------------------------------
    file_response = client.files.content(batch_obj.output_file_id)

    responses: list[dict[str, Any]] = []
    for line in file_response.text.strip().splitlines():
        if not line:
            continue
        try:
            responses.append(json.loads(line))
        except json.JSONDecodeError as exc:
            print(f"Error decoding line: {exc}")

    # ------------------------------------------------------------------
    # 8. Navigate nested response dict and validate with Pydantic
    # ------------------------------------------------------------------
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

    print(f"\n{len(personas)} personas generated, {n_fail} failed.\n")

    for i, persona in enumerate(personas):
        print(f"Persona {i + 1}: {persona.name} ({persona.age_range}, {persona.gender})")
        print(f"  Emotional state: {persona.emotional_state}")
        print(f"  Needs: {persona.needs}")
        print()

    # Clean up temp files
    jsonl_path.unlink(missing_ok=True)
    state_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
