"""Tests for non-blocking RUN/CONTINUE chunk driving in the Textual CLI."""

import asyncio

from interpreter._src.clis.debug import _run_chunks_to_stop
from interpreter._src.parsing.debugger import Command, CommandResult, Stop, StopReason


class _FakeDebugger:
    def __init__(self, chunks_before_stop: int):
        self.chunks_before_stop = chunks_before_stop
        self.chunk_calls = 0
        self.stop_result_args = None

    def run_chunk(self):
        self.chunk_calls += 1
        if self.chunk_calls < self.chunks_before_stop:
            return None
        return Stop(StopReason.BREAKPOINT, line=5)

    def stop_result(self, command, stop):
        self.stop_result_args = (command, stop)
        return CommandResult(command, ["Breakpoint hit at line 5."], stop=stop)


def test_run_chunks_to_stop_loops_until_stop_and_reports_progress():
    debugger = _FakeDebugger(chunks_before_stop=3)
    progress = []

    result = asyncio.run(
        _run_chunks_to_stop(
            debugger,
            Command.RUN,
            on_progress=lambda: progress.append(debugger.chunk_calls),
        )
    )

    assert debugger.chunk_calls == 3
    assert progress == [1, 2, 3]
    assert debugger.stop_result_args[0] is Command.RUN
    assert result.command is Command.RUN
    assert result.stop.reason is StopReason.BREAKPOINT
    assert result.lines == ["Breakpoint hit at line 5."]
