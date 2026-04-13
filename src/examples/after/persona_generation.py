"""
Persona Generation — After (using openai-batch)
------------------------------------------------
Generates structured user personas from forum posts using strict JSON schema output.
This is the "after" version of docs/before/persona_generation.py.

The batch lifecycle (build → submit → wait → parse) is reduced from
~73 lines of boilerplate to ~16 using openai-batch.

Run:   python src/examples/persona_generation.py
Needs: OPENAI_API_KEY in environment or .env file.
"""

from typing import Literal

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel

from openai_batch import BatchRequestBuilder

MODEL = "gpt-4o-mini"  # original used gpt-4o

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


def main() -> None:
    load_dotenv()
    client = OpenAI()

    builder = BatchRequestBuilder()
    for i, post in enumerate(POSTS):
        builder.add(
            messages=[{"role": "system", "content": PERSONA_PROMPT.format(**post)}],
            model=MODEL,
            response_format=PERSONA_SCHEMA,
            custom_id=f"persona-{i + 1:03d}",
        )

    print(f"Submitting {len(builder)} persona generation requests...")
    job = builder.submit(client, description="persona generation")

    result = job.wait(
        poll_interval=30,
        on_progress=lambda b: print(
            f"  {b.status}: {b.request_counts.completed}/{b.request_counts.total} completed"
        ),
    )

    personas = result.parse(Persona)
    print(f"\n{len(personas)} personas generated, {len(result.failed)} failed.\n")

    for i, persona in enumerate(personas):
        print(f"Persona {i + 1}: {persona.name} ({persona.age_range}, {persona.gender})")
        print(f"  Emotional state: {persona.emotional_state}")
        print(f"  Needs: {persona.needs}")
        print()


if __name__ == "__main__":
    main()
