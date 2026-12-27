"""Tests that the CLI debugging mode attaches the original source text."""

import sys

from interpreter import runner
from interpreter.exit_codes import ExitCode


class _FakeLoader:
    exit_status = ExitCode.SUCCESS


def test_debugging_mode_attaches_original_source(tmp_path, monkeypatch):
    asm_text = "section .text\nglobal _start\n_start:\n    mov rax, 60\n    syscall\n"
    asm_file = tmp_path / "program.asm"
    asm_file.write_text(asm_text, encoding="utf-8")

    captured = {}

    class FakeDebugger:
        def __init__(self, cpu):
            self.cpu = cpu

        def attach_source(self, source):
            captured["source"] = source
            return True

    class FakeDebugCLI:
        def __init__(self, debugger):
            self.debugger = debugger

        def run(self):
            captured["ran"] = True

    monkeypatch.setattr(runner, "Segment_Mapper", lambda *a, **k: _FakeLoader())
    monkeypatch.setattr(runner, "Control_Unit", lambda loader: object())
    monkeypatch.setattr(runner, "Debugger", FakeDebugger)
    monkeypatch.setattr(runner, "DebugCLI", FakeDebugCLI)
    monkeypatch.setattr(runner.Storage, "clean_cache", staticmethod(lambda: None))
    monkeypatch.setattr(sys, "argv", ["interpreter", str(asm_file), "-d", "-s"])

    runner.main()

    assert captured == {"source": asm_text, "ran": True}
