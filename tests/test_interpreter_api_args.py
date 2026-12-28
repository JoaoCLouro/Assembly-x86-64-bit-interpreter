"""Tests for passing program arguments through the Python API without prompting."""

import builtins

import pytest

from interpreter import interpreter as interpreter_module
from interpreter.interpreter import Interpreter_x86


class _FakeMemory:
    def clean(self):
        pass


class _FakeRegisters:
    def clean(self):
        pass


class _FakeLoader:
    def __init__(self, *args, **kwargs):
        self.memory = _FakeMemory()
        self.registers = _FakeRegisters()


class _FakeControlUnit:
    def __init__(self, loader):
        self.loader = loader


@pytest.fixture
def captured_args(tmp_path, monkeypatch):
    asm_file = tmp_path / "program.asm"
    asm_file.write_text("; test\n", encoding="utf-8")
    calls = []

    def fake_segment_mapper(file_name, argvcount, argv):
        calls.append((file_name, argvcount, argv))
        return _FakeLoader()

    monkeypatch.setattr(interpreter_module, "Segment_Mapper", fake_segment_mapper)
    monkeypatch.setattr(interpreter_module, "Control_Unit", _FakeControlUnit)
    monkeypatch.setattr(
        interpreter_module.Storage, "clean_cache", staticmethod(lambda: None)
    )
    monkeypatch.setattr(
        builtins,
        "input",
        lambda *a, **k: pytest.fail("Interpreter API must not prompt for args"),
    )
    return asm_file, calls


@pytest.mark.parametrize(
    "args,expected", [([], []), (None, []), (["a", "b"], ["a", "b"])]
)
def test_api_args_do_not_prompt(captured_args, args, expected):
    asm_file, calls = captured_args

    Interpreter_x86(str(asm_file), args=args)

    assert calls == [(str(asm_file), len(expected), expected)]
