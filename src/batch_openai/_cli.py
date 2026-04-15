import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from batch_openai._constants import TERMINAL_STATES
from batch_openai._registry import BatchRegistry

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_client() -> OpenAI:
    load_dotenv()
    return OpenAI()


def _make_registry(path: str | None) -> BatchRegistry:
    return BatchRegistry(path)


# ---------------------------------------------------------------------------
# Subcommand implementations
# ---------------------------------------------------------------------------


def cmd_list(args: argparse.Namespace) -> None:
    """List all batches tracked in the local registry."""
    registry = _make_registry(args.registry)
    records = registry.list()

    if not records:
        print("No batches tracked.")
        return

    fmt = "{:<24} {:<24} {:<14} {}"
    print(fmt.format("BATCH ID", "DESCRIPTION", "STATUS", "CREATED"))
    print("-" * 80)
    for r in records:
        desc = (r.description or "")[:22]
        created = r.created_at.strftime("%Y-%m-%d %H:%M UTC")
        print(fmt.format(r.batch_id[:22], desc, r.status, created))


def cmd_status(args: argparse.Namespace) -> None:
    """Show the live status of a batch from the OpenAI API."""
    client = _make_client()
    batch = client.batches.retrieve(args.batch_id)

    registry = _make_registry(args.registry)
    try:
        registry.update_status(args.batch_id, batch.status)
    except Exception:
        pass  # batch may not be in registry — that's fine

    print(f"Batch:       {batch.id}")
    meta = batch.metadata or {}
    print(f"Description: {meta.get('description', '—')}")
    print(f"Status:      {batch.status}")
    if batch.request_counts:
        c = batch.request_counts
        print(f"Requests:    {c.total} total, {c.completed} completed, {c.failed} failed")


def cmd_cancel(args: argparse.Namespace) -> None:
    """Cancel a batch job."""
    client = _make_client()
    batch = client.batches.cancel(args.batch_id)

    registry = _make_registry(args.registry)
    try:
        registry.update_status(args.batch_id, batch.status)
    except Exception:
        pass

    print(f"Batch {args.batch_id} cancel requested. Status: {batch.status}")


def cmd_download(args: argparse.Namespace) -> None:
    """Download batch result JSONL (output + error records merged)."""
    client = _make_client()
    batch = client.batches.retrieve(args.batch_id)

    if batch.status not in TERMINAL_STATES:
        print(
            f"Batch is not in a terminal state (status={batch.status!r}). Try again later.",
            file=sys.stderr,
        )
        sys.exit(1)

    lines: list[str] = []

    if batch.output_file_id:
        content = client.files.content(batch.output_file_id)
        lines += [row for row in content.text.strip().splitlines() if row]

    if batch.error_file_id:
        content = client.files.content(batch.error_file_id)
        lines += [row for row in content.text.strip().splitlines() if row]

    output = "\n".join(lines) + ("\n" if lines else "")

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"Wrote {len(lines)} records to {args.output}")
    else:
        sys.stdout.write(output)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="batch-openai",
        description="Manage OpenAI batch jobs via the local registry and API.",
    )
    parser.add_argument(
        "--registry",
        metavar="PATH",
        default=None,
        help="Registry directory (default: $OPENAI_BATCH_REGISTRY or ~/.batch_openai)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List all batches tracked in the local registry")

    p_status = sub.add_parser("status", help="Show the live status of a batch")
    p_status.add_argument("batch_id", help="OpenAI batch ID (e.g. batch_abc123)")

    p_cancel = sub.add_parser("cancel", help="Cancel a running batch")
    p_cancel.add_argument("batch_id", help="OpenAI batch ID to cancel")

    p_dl = sub.add_parser("download", help="Download batch result JSONL")
    p_dl.add_argument("batch_id", help="OpenAI batch ID to download")
    p_dl.add_argument(
        "--output",
        "-o",
        metavar="FILE",
        default=None,
        help="Write JSONL to FILE instead of stdout",
    )

    args = parser.parse_args()
    dispatch = {
        "list": cmd_list,
        "status": cmd_status,
        "cancel": cmd_cancel,
        "download": cmd_download,
    }
    dispatch[args.command](args)
