import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from openai import OpenAI

from batch_openai._job import BatchJob

logger = logging.getLogger(__name__)

_DEFAULT_DIR = Path.home() / ".batch_openai"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    batch_id      TEXT PRIMARY KEY,
    input_file_id TEXT NOT NULL,
    description   TEXT,
    status        TEXT NOT NULL,
    created_at    TEXT NOT NULL
)
"""


@dataclass
class BatchRecord:
    """Metadata for a tracked batch job."""

    batch_id: str
    input_file_id: str
    description: str | None
    status: str
    created_at: datetime


class BatchRegistry:
    """
    Local SQLite registry for tracking OpenAI batch jobs across sessions.

    Persists batch IDs and metadata so jobs can be reconnected after the
    originating process exits.

    Args:
        path: Directory for the registry database.
               Defaults to ~/.batch_openai/registry.db.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        if path is not None:
            directory = Path(path)
        elif env := os.environ.get("OPENAI_BATCH_REGISTRY"):
            directory = Path(env)
        else:
            directory = _DEFAULT_DIR
        directory.mkdir(parents=True, exist_ok=True)
        self._db_path = directory / "registry.db"
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """
        Open a SQLite connection, commit on clean exit, and always close.

        Yields:
            sqlite3.Connection: An open connection with row_factory set to sqlite3.Row.
        """
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def track(self, job: BatchJob) -> None:
        """
        Save a BatchJob to the registry.

        If the batch_id already exists, its status is updated.

        Args:
            job: The BatchJob to persist.
        """
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO batches (batch_id, input_file_id, description, status, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(batch_id) DO UPDATE SET status = excluded.status
                """,
                (
                    job.batch_id,
                    job.input_file_id,
                    job.description,
                    job.status,
                    datetime.now(UTC).isoformat(),
                ),
            )
        logger.info("Tracked batch %r (status=%r)", job.batch_id, job.status)

    def update_status(self, batch_id: str, status: str) -> None:
        """
        Update the stored status for a tracked batch.

        Args:
            batch_id: The batch ID to update.
            status: The new status string.
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE batches SET status = ? WHERE batch_id = ?",
                (status, batch_id),
            )
        logger.info("Updated batch %r status to %r", batch_id, status)

    def get(self, batch_id: str, client: OpenAI) -> BatchJob:
        """
        Reconstruct a BatchJob from its ID.

        Makes one API call to retrieve the current batch state.

        Args:
            batch_id: The batch ID to look up.
            client: An OpenAI client instance.

        Returns:
            BatchJob: A job handle ready to call .wait() or inspect .status.

        Raises:
            KeyError: If the batch_id is not in the registry.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()

        if row is None:
            logger.warning("Batch %r not found in registry", batch_id)
            raise KeyError(f"Batch {batch_id!r} not found in registry")

        return BatchJob.from_id(client, batch_id)

    def list(self) -> list[BatchRecord]:
        """
        Return all tracked batches, newest first.

        Returns:
            list[BatchRecord]: All persisted batch records.
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM batches ORDER BY created_at DESC"
            ).fetchall()

        return [
            BatchRecord(
                batch_id=row["batch_id"],
                input_file_id=row["input_file_id"],
                description=row["description"],
                status=row["status"],
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    def delete(self, batch_id: str) -> None:
        """
        Remove a batch from the registry.

        Args:
            batch_id: The batch ID to remove.
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM batches WHERE batch_id = ?", (batch_id,))
        logger.debug("Deleted batch %r from registry", batch_id)
