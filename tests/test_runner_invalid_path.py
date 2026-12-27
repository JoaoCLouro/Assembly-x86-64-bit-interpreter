"""Tests for handling an invalid assembly path supplied to the CLI runner."""

import builtins
import sys

import pytest

from interpreter import runner


def test_missing_supplied_path_exits_instead_of_prompting(
    tmp_path, monkeypatch, capsys
):
    missing = tmp_path / "does_not_exist.asm"
    monkeypatch.setattr(sys, "argv", ["interpreter", str(missing), "-s"])

    def fail_if_prompted(*args, **kwargs):
        raise AssertionError("runner must not prompt when a path was supplied")

    monkeypatch.setattr(builtins, "input", fail_if_prompted)

    with pytest.raises(SystemExit) as exc_info:
        runner.main()

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert "assembly file not found" in captured.err
    assert str(missing) in captured.err
    assert captured.out == ""
