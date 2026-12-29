"""Tests for the CLI runner's .asm extension validation."""

import builtins
import sys

import pytest

from interpreter import runner
from interpreter.exit_codes import ExitCode


class _FakeLoader:
    exit_status = ExitCode.SUCCESS


class _FakeControlUnit:
    def __init__(self, loader):
        self.loader = loader

    def run(self):
        return ExitCode.SUCCESS

    def get_state(self, section, num_rep):
        return {}


def test_non_asm_supplied_path_is_rejected(tmp_path, monkeypatch, capsys):
    program = tmp_path / "program.txt"
    program.write_text("; test\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["interpreter", str(program), "-s"])
    monkeypatch.setattr(
        builtins,
        "input",
        lambda *a, **k: pytest.fail("runner must not prompt for a supplied path"),
    )
    monkeypatch.setattr(
        runner,
        "Segment_Mapper",
        lambda *a, **k: pytest.fail(
            "invalid extension must be rejected before loading"
        ),
    )

    with pytest.raises(SystemExit) as exc_info:
        runner.main()

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.err == (
        f"Error: file '{program}' does not have a .asm extension.\n"
    )
    assert captured.out == ""


def test_uppercase_asm_extension_is_accepted(tmp_path, monkeypatch):
    program = tmp_path / "program.ASM"
    program.write_text("; test\n", encoding="utf-8")
    loaded_paths = []

    def fake_loader(file_name, *args, **kwargs):
        loaded_paths.append(file_name)
        return _FakeLoader()

    monkeypatch.setattr(runner, "Segment_Mapper", fake_loader)
    monkeypatch.setattr(runner, "Control_Unit", _FakeControlUnit)
    monkeypatch.setattr(runner.Storage, "clean_cache", staticmethod(lambda: None))
    monkeypatch.setattr(sys, "argv", ["interpreter", str(program), "-s", "-q"])

    with pytest.raises(SystemExit) as exc_info:
        runner.main()

    assert exc_info.value.code == 0
    assert loaded_paths == [str(program)]


def test_interactive_prompt_rejects_non_asm_and_reprompts(
    tmp_path, monkeypatch, capsys
):
    wrong = tmp_path / "program.txt"
    good = tmp_path / "program.asm"
    wrong.write_text("; not assembly\n", encoding="utf-8")
    good.write_text("; assembly\n", encoding="utf-8")
    answers = iter([str(wrong), str(good)])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(answers))

    assert runner.get_file() == str(good)
    captured = capsys.readouterr()
    assert f"File '{wrong}' does not have a .asm extension." in captured.out


def test_valid_file_accepts_uppercase_asm_extension(tmp_path, capsys):
    program = tmp_path / "program.ASM"
    program.write_text("; test\n", encoding="utf-8")

    assert runner.valid_file(str(program)) is True
    assert capsys.readouterr().out == ""
