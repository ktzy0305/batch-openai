"""
Synthetic Data Generation Example
----------------------------------
Generates synthetic SaaS customer profiles using structured JSON output.
Demonstrates: BatchRequestBuilder.add(), result.parse(), Pydantic models.

Run:   python src/examples/synthetic_data.py
Needs: OPENAI_API_KEY in environment or .env file.
"""

from copy import deepcopy

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field

from openai_batch import BatchRequestBuilder

MODEL = "gpt-4o-mini"
N_PROFILES = 10

SYSTEM_PROMPT = """\
You generate realistic synthetic customer profiles for a B2B SaaS product.
Each profile must be plausible and varied across industry, company size, and role.
Return a valid JSON object matching the schema exactly — no extra fields."""


class CustomerProfile(BaseModel):
    # This is required to enable strict mode in the JSON schema,
    # which ensures the model's output matches the schema exactly.
    model_config = ConfigDict(extra="forbid")

    name: str
    job_title: str
    company: str
    industry: str
    company_size: str = Field(description="e.g. '1-10', '11-50', '51-200', '201-1000', '1000+'")
    pain_point: str = Field(description="Primary problem they need the software to solve")


def _strip_titles(obj: object) -> object:
    """Remove 'title' keys from a JSON schema so OpenAI strict mode accepts it."""
    if isinstance(obj, dict):
        return {k: _strip_titles(v) for k, v in obj.items() if k != "title"}
    if isinstance(obj, list):
        return [_strip_titles(v) for v in obj]
    return obj


def main() -> None:
    load_dotenv()
    client = OpenAI()

    schema = _strip_titles(deepcopy(CustomerProfile.model_json_schema()))
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "customer_profile", "schema": schema, "strict": True},
    }

    builder = BatchRequestBuilder()
    for i in range(N_PROFILES):
        builder.add(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Generate synthetic customer profile #{i + 1}."},
            ],
            model=MODEL,
            response_format=response_format,
            temperature=1.0,
            custom_id=f"profile-{i + 1:03d}",
        )

    print(f"Submitting {len(builder)} requests...")
    job = builder.submit(client, description="synthetic customer profiles")

    result = job.wait(
        poll_interval=30,
        on_progress=lambda b: print(
            f"  {b.status}: {b.request_counts.completed}/{b.request_counts.total} completed"
        ),
    )

    profiles = result.parse(CustomerProfile)
    print(f"\n{len(profiles)} profiles generated, {len(result.failed)} failed.\n")

    for p in profiles:
        print(f"{p.name} — {p.job_title} at {p.company} ({p.industry}, {p.company_size})")
        print(f"  Pain point: {p.pain_point}")


if __name__ == "__main__":
    main()
