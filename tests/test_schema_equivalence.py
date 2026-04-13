from copy import deepcopy
from typing import Any

from pydantic import BaseModel, ConfigDict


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

print(type(openai_schema))

print(openai_schema)

EXPECTED_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "capital_response",
        "schema": {
            "type": "object",
            "properties": {
                "country": {"type": "string"},
                "capital": {"type": "string"},
                "fun_fact": {"type": "string"},
            },
            "required": ["country", "capital", "fun_fact"],
            "additionalProperties": False,
        },
        "strict": True,
    },
}

assert openai_schema == EXPECTED_SCHEMA["json_schema"]["schema"], (
    "Stripped schema does not match expected schema"
)
