"""
Unit tests for the openai-batch CLI.

All OpenAI API calls and registry I/O are mocked — no network or disk access required.
"""

import argparse
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from openai_batch._cli import cmd_cancel, cmd_download, cmd_list, cmd_status
from openai_batch._registry import BatchRecord

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE_TIME = datetime(2026, 4, 13, 10, 0, 0, tzinfo=UTC)


def _args(**kwargs: object) -> argparse.Namespace:
    """Build a minimal Namespace with registry=None plus any overrides."""
    defaults = {"registry": None}
    defaults.update(kwargs)
    return argparse.Namespace(**defaults)


def _record(
    batch_id: str = "batch_abc",
    description: str | None = "test batch",
    status: str = "completed",
) -> BatchRecord:
    return BatchRecord(
        batch_id=batch_id,
        input_file_id="file_xyz",
        description=description,
        status=status,
        created_at=_BASE_TIME,
    )


def _fake_batch(
    batch_id: str = "batch_abc",
    status: str = "completed",
    description: str | None = "test batch",
    output_file_id: str | None = "file_out",
    error_file_id: str | None = None,
) -> MagicMock:
    b = MagicMock()
    b.id = batch_id
    b.status = status
    b.metadata = {"description": description} if description else {}
    b.output_file_id = output_file_id
    b.error_file_id = error_file_id
    b.request_counts = MagicMock(total=10, completed=9, failed=1)
    return b


# ---------------------------------------------------------------------------
# cmd_list
# ---------------------------------------------------------------------------


def test_list_empty(mocker, capsys):
    mocker.patch("openai_batch._cli.BatchRegistry.list", return_value=[])
    cmd_list(_args())
    assert "No batches tracked." in capsys.readouterr().out


def test_list_with_records(mocker, capsys):
    records = [
        _record("batch_abc123", "persona gen", "completed"),
        _record("batch_xyz456", None, "in_progress"),
    ]
    mocker.patch("openai_batch._cli.BatchRegistry.list", return_value=records)
    cmd_list(_args())
    out = capsys.readouterr().out
    assert "batch_abc123" in out
    assert "persona gen" in out
    assert "completed" in out
    assert "batch_xyz456" in out
    assert "in_progress" in out


def test_list_header_printed(mocker, capsys):
    mocker.patch("openai_batch._cli.BatchRegistry.list", return_value=[_record()])
    cmd_list(_args())
    out = capsys.readouterr().out
    assert "BATCH ID" in out
    assert "STATUS" in out
    assert "CREATED" in out


# ---------------------------------------------------------------------------
# cmd_status
# ---------------------------------------------------------------------------


def test_status_prints_fields(mocker, capsys):
    batch = _fake_batch()
    mocker.patch("openai_batch._cli._make_client", return_value=MagicMock(
        batches=MagicMock(retrieve=MagicMock(return_value=batch))
    ))
    mocker.patch("openai_batch._cli.BatchRegistry.update_status")
    cmd_status(_args(batch_id="batch_abc"))
    out = capsys.readouterr().out
    assert "batch_abc" in out
    assert "completed" in out
    assert "test batch" in out
    assert "10 total" in out
    assert "9 completed" in out
    assert "1 failed" in out


def test_status_untracked_batch_does_not_raise(mocker, capsys):
    """update_status KeyError is swallowed — batch need not be in registry."""
    batch = _fake_batch()
    mocker.patch("openai_batch._cli._make_client", return_value=MagicMock(
        batches=MagicMock(retrieve=MagicMock(return_value=batch))
    ))
    mocker.patch(
        "openai_batch._cli.BatchRegistry.update_status",
        side_effect=KeyError("not found"),
    )
    cmd_status(_args(batch_id="batch_abc"))  # must not raise
    assert "completed" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# cmd_cancel
# ---------------------------------------------------------------------------


def test_cancel_calls_api(mocker, capsys):
    batch = _fake_batch(status="cancelling")
    client_mock = MagicMock(batches=MagicMock(cancel=MagicMock(return_value=batch)))
    mocker.patch("openai_batch._cli._make_client", return_value=client_mock)
    mocker.patch("openai_batch._cli.BatchRegistry.update_status")
    cmd_cancel(_args(batch_id="batch_abc"))
    client_mock.batches.cancel.assert_called_once_with("batch_abc")
    assert "cancelling" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# cmd_download
# ---------------------------------------------------------------------------


def test_download_not_terminal_exits(mocker):
    batch = _fake_batch(status="in_progress")
    mocker.patch("openai_batch._cli._make_client", return_value=MagicMock(
        batches=MagicMock(retrieve=MagicMock(return_value=batch))
    ))
    with pytest.raises(SystemExit) as exc:
        cmd_download(_args(batch_id="batch_abc", output=None))
    assert exc.value.code == 1


def test_download_writes_stdout(mocker, capsys):
    batch = _fake_batch(status="completed", output_file_id="file_out", error_file_id=None)
    content = MagicMock(text='{"custom_id":"r1"}\n{"custom_id":"r2"}\n')
    client_mock = MagicMock(
        batches=MagicMock(retrieve=MagicMock(return_value=batch)),
        files=MagicMock(content=MagicMock(return_value=content)),
    )
    mocker.patch("openai_batch._cli._make_client", return_value=client_mock)
    cmd_download(_args(batch_id="batch_abc", output=None))
    out = capsys.readouterr().out
    assert '{"custom_id":"r1"}' in out
    assert '{"custom_id":"r2"}' in out


def test_download_writes_file(mocker, tmp_path, capsys):
    batch = _fake_batch(status="completed", output_file_id="file_out", error_file_id=None)
    content = MagicMock(text='{"custom_id":"r1"}\n')
    client_mock = MagicMock(
        batches=MagicMock(retrieve=MagicMock(return_value=batch)),
        files=MagicMock(content=MagicMock(return_value=content)),
    )
    mocker.patch("openai_batch._cli._make_client", return_value=client_mock)
    out_file = tmp_path / "results.jsonl"
    cmd_download(_args(batch_id="batch_abc", output=str(out_file)))
    assert out_file.read_text(encoding="utf-8") == '{"custom_id":"r1"}\n'
    assert "Wrote 1 records" in capsys.readouterr().out


def test_download_merges_output_and_error_files(mocker, capsys):
    batch = _fake_batch(
        status="completed", output_file_id="file_out", error_file_id="file_err"
    )
    out_content = MagicMock(text='{"custom_id":"r1"}\n')
    err_content = MagicMock(text='{"custom_id":"r2","error":{"code":"500"}}\n')

    def _files_content(file_id: str) -> MagicMock:
        return out_content if file_id == "file_out" else err_content

    client_mock = MagicMock(
        batches=MagicMock(retrieve=MagicMock(return_value=batch)),
        files=MagicMock(content=MagicMock(side_effect=_files_content)),
    )
    mocker.patch("openai_batch._cli._make_client", return_value=client_mock)
    cmd_download(_args(batch_id="batch_abc", output=None))
    out = capsys.readouterr().out
    assert '{"custom_id":"r1"}' in out
    assert '{"custom_id":"r2"' in out
