"""Tests for numerical-representation validation in the Python API."""

import json

import pytest

from interpreter.exit_codes import ExitCode
from interpreter.interpreter import Interpreter_x86


class _FakeControlUnit:
    def __init__(self):
        self.calls = []

    def get_state(self, section, num_rep):
        self.calls.append((section, num_rep))
        return {"rax": 7}


def _bare_interpreter():
    interp = object.__new__(Interpreter_x86)
    interp.cpu = _FakeControlUnit()
    interp.loader = None
    interp.memory = None
    interp.register = None
    interp.state_code = ExitCode.SUCCESS
    interp.state = {}
    return interp


@pytest.mark.parametrize("bad", [0, 3, 12, 32])
def test_get_state_rejects_unsupported_representation(bad):
    interp = _bare_interpreter()

    with pytest.raises(ValueError, match="UNSUPPORTED NUMERICAL REPRESENTATION"):
        interp.get_state("all", bad)

    assert interp.cpu.calls == []


def test_get_state_accepts_supported_representation():
    interp = _bare_interpreter()

    assert interp.get_state("registers", 8) == {"rax": 7}
    assert interp.cpu.calls == [("registers", 8)]


def test_to_json_rejects_unsupported_representation(tmp_path):
    interp = _bare_interpreter()
    dest = tmp_path / "state.json"

    with pytest.raises(ValueError, match="UNSUPPORTED NUMERICAL REPRESENTATION"):
        interp.to_json(str(dest), 3)

    assert not dest.exists()


def test_to_json_writes_supported_representation(tmp_path):
    interp = _bare_interpreter()
    dest = tmp_path / "state.json"

    result = interp.to_json(str(dest), 10)

    assert result == str(dest)
    assert json.loads(dest.read_text(encoding="utf-8")) == {"rax": 7}
