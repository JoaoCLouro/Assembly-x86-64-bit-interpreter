"""Unit tests for the CLI runner's runtime exit-status propagation."""

import sys

import pytest

from interpreter import runner
from interpreter.exit_codes import ExitCode


class _FakeLoader:
    exit_status = ExitCode.SUCCESS


class _FakeControlUnit:
    exit_code = ExitCode.SUCCESS

    def __init__(self, loader):
        self.loader = loader

    def run(self):
        return self.exit_code

    def get_state(self, section, num_rep):
        return {}


@pytest.fixture
def run_main(tmp_path, monkeypatch):
    asm_file = tmp_path / "program.asm"
    asm_file.write_text("; test\n", encoding="utf-8")

    monkeypatch.setattr(runner, "Segment_Mapper", lambda *a, **k: _FakeLoader())
    monkeypatch.setattr(runner, "Control_Unit", _FakeControlUnit)
    monkeypatch.setattr(runner.Storage, "clean_cache", staticmethod(lambda: None))

    def _run(exit_code):
        monkeypatch.setattr(_FakeControlUnit, "exit_code", exit_code)
        monkeypatch.setattr(sys, "argv", ["interpreter", str(asm_file), "-s", "-q"])
        with pytest.raises(SystemExit) as exc_info:
            runner.main()
        return exc_info.value.code

    return _run


def test_runtime_failure_exit_code_is_propagated(run_main):
    assert (
        run_main(ExitCode.INVALID_INSTRUCTION_SYNTAX)
        == ExitCode.INVALID_INSTRUCTION_SYNTAX
    )


def test_runtime_guest_exit_code_is_propagated(run_main):
    assert run_main(42) == 42


def test_success_exits_zero(run_main):
    assert run_main(ExitCode.SUCCESS) == 0
