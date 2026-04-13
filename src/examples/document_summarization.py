"""
Bulk Document Summarization Example
-------------------------------------
Summarizes a collection of news article excerpts in one batch call.
Demonstrates: plain text output (no Pydantic) and result.join() for correlation.

Run:   python src/examples/document_summarization.py
Needs: OPENAI_API_KEY in environment or .env file.
"""

from dataclasses import dataclass

from dotenv import load_dotenv
from openai import OpenAI

from batch_openai import BatchRequestBuilder

MODEL = "gpt-4o-mini"

SYSTEM_PROMPT = "Summarize the article in exactly 2 sentences. Be informative and concise."

ARTICLES = [
    (
        "Mars Exploration",
        """NASA's Perseverance rover has discovered ancient organic molecules on Mars,
        suggesting the planet may have once harboured microbial life billions of years ago.
        The discovery, made near an ancient river delta, represents the most compelling
        evidence yet that Mars was once a habitable world.""",
    ),
    (
        "AI in Medicine",
        """A new AI system developed by researchers at Stanford has outperformed specialist
        physicians in diagnosing rare genetic disorders from patient medical records.
        The model, trained on millions of anonymized cases, correctly identified conditions
        in 94% of test cases compared to 72% for human specialists.""",
    ),
    (
        "Ocean Cleanup",
        """The Ocean Cleanup project has removed over 10,000 tonnes of plastic from the
        Great Pacific Garbage Patch since its inception. Using autonomous floating barriers,
        the system continuously collects debris which is then shipped ashore for recycling.
        The organization now plans to expand operations to 15 additional ocean gyres.""",
    ),
    (
        "Quantum Computing",
        """IBM announced a new 1,000-qubit quantum processor that achieves error rates
        30% lower than its predecessor. The breakthrough brings practical quantum computing
        applications in drug discovery and materials science significantly closer, with
        commercial availability expected within two years.""",
    ),
    (
        "Renewable Energy",
        """Solar energy has surpassed natural gas as the largest source of new electricity
        generation capacity globally for the first time in history. The milestone, reported
        by the International Energy Agency, reflects plummeting solar panel costs and
        aggressive clean energy targets from governments worldwide.""",
    ),
]


@dataclass
class Article:
    slug: str
    title: str
    body: str


def main() -> None:
    load_dotenv()
    client = OpenAI()

    articles = [
        Article(f"article-{i:02d}", title, body) for i, (title, body) in enumerate(ARTICLES)
    ]

    builder = BatchRequestBuilder()
    for article in articles:
        builder.add(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": article.body},
            ],
            model=MODEL,
            max_completion_tokens=120,
            temperature=0.3,
            custom_id=article.slug,
        )

    print(f"Submitting {len(builder)} summarization requests...")
    job = builder.submit(client, description="document summarization")

    result = job.wait(
        poll_interval=30,
        on_progress=lambda b: print(
            f"  {b.status}: {b.request_counts.completed}/{b.request_counts.total} completed"
        ),
    )

    print(f"\n{len(result.succeeded)} summaries completed, {len(result.failed)} failed.\n")

    for joined in result.join(articles, key=lambda a: a.slug):
        print(f"## {joined.input.title}")
        if joined.output is not None and joined.output.content is not None:
            print(joined.output.content.strip())
        else:
            print("(summarization failed)")
        print()


if __name__ == "__main__":
    main()
