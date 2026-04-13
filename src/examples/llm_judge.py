"""
LLM as a Judge Example
-----------------------
Evaluates question-answer pairs using an LLM as an automated judge.
Each answer receives a score (1–10) and one-sentence feedback.
Demonstrates: result.join() to correlate inputs with their evaluations.

Run:   python src/examples/llm_judge.py
Needs: OPENAI_API_KEY in environment or .env file.
"""

from dataclasses import dataclass

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field

from batch_openai import BatchRequestBuilder

MODEL = "gpt-4o-mini"

SYSTEM_PROMPT = """\
You are a strict but fair evaluator. Given a question and a candidate answer,
score the answer 1 (completely wrong) to 10 (perfect). Be concise.
Respond with JSON containing exactly: "score" (integer 1-10) and "feedback" (one sentence)."""

# (question, candidate answer) pairs — mix of correct, partially correct, and wrong
QA_PAIRS = [
    ("What is the capital of France?", "Paris"),
    ("What is the capital of France?", "Lyon — it's the second city"),
    ("What is the capital of France?", "Berlin"),
    ("Who wrote Hamlet?", "William Shakespeare"),
    ("Who wrote Hamlet?", "Charles Dickens"),
    ("What is the boiling point of water at sea level?", "100°C / 212°F"),
    ("What is the boiling point of water at sea level?", "Around 90 degrees"),
]


@dataclass
class QAPair:
    id: int
    question: str
    answer: str


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=1, le=10)
    feedback: str


def main() -> None:
    load_dotenv()
    client = OpenAI()

    inputs = [QAPair(i, q, a) for i, (q, a) in enumerate(QA_PAIRS)]

    builder = BatchRequestBuilder()
    for pair in inputs:
        builder.add(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"Question: {pair.question}\nAnswer: {pair.answer}",
                },
            ],
            model=MODEL,
            response_format={"type": "json_object"},
            temperature=0.0,
            custom_id=f"eval-{pair.id:03d}",
        )

    print(f"Submitting {len(builder)} evaluation requests...")
    job = builder.submit(client, description="llm-judge evaluations")

    result = job.wait(
        poll_interval=30,
        on_progress=lambda b: print(
            f"  {b.status}: {b.request_counts.completed}/{b.request_counts.total} completed"
        ),
    )

    print(f"\n{len(result.succeeded)} evaluations completed, {len(result.failed)} failed.\n")

    col = "{:>5}  {:<38} {:<30}  {}"
    print(col.format("Score", "Question", "Answer", "Feedback"))
    print("-" * 110)

    for joined in result.join(inputs, key=lambda pair: f"eval-{pair.id:03d}"):
        if joined.output is None or joined.output.content is None:
            print(col.format("—", joined.input.question[:38], joined.input.answer[:30], "(failed)"))
            continue
        ev = Evaluation.model_validate_json(joined.output.content)
        print(
            col.format(
                f"{ev.score}/10",
                joined.input.question[:38],
                joined.input.answer[:30],
                ev.feedback,
            )
        )


if __name__ == "__main__":
    main()
