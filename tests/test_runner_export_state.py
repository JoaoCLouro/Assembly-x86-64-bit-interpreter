"""Tests for CLI final-state JSON export handling."""

import json

from interpreter import runner
from interpreter.exit_codes import ExitCode


def test_export_state_writes_json(tmp_path):
    dest = tmp_path / "state.json"

    runner.export_state(str(dest), {"rax": 7}, ExitCode.SUCCESS)

    assert json.loads(dest.read_text(encoding="utf-8")) == {"rax": 7}


def test_export_state_handles_os_error_without_raising(tmp_path, capsys):
    dest = tmp_path / "existing_dir"
    dest.mkdir()

    runner.export_state(str(dest), {"rax": 7}, ExitCode.SUCCESS)

    captured = capsys.readouterr()
    assert "Failed to export state" in captured.err
    assert str(dest) in captured.err
