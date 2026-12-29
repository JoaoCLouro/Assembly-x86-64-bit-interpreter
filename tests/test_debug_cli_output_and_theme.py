"""Tests for DebugCLI output routing, stop styling, and theme commands."""

import asyncio

import pytest
from textual.widgets import Input, RichLog

from interpreter._src.clis.debug import DebugCLI
from interpreter._src.helpers.storage import Storage
from interpreter._src.parsing.debugger import (
    Command,
    CommandResult,
    InvalidCommandError,
    SourceLine,
    Stop,
    StopReason,
)


class _FakeDebugger:
    source_note = ""

    def source_lines(self):
        return [SourceLine(1, "_start:", is_current=True)]

    def read_registers(self, num_rep=16):
        return {"rax": 0, "rip": 1, "EFLAGS": 0x246}

    def help_text(self):
        return "help (h) show this text\n"

    def parse(self, line):
        raise InvalidCommandError(f"unexpected command: {line}")

    def submit(self, line):
        return CommandResult(None, [f"submitted: {line}"])


async def _submit(app, pilot, text):
    prompt = app.query_one("#debug_input", Input)
    prompt.focus()
    prompt.value = text
    await pilot.press("enter")
    await pilot.pause()


def test_handle_result_routes_stdout_to_terminal_and_errors_to_log():
    async def scenario():
        app = DebugCLI(_FakeDebugger())
        async with app.run_test() as pilot:
            await pilot.pause()
            output_log = app.query_one(".debug_output", RichLog)
            terminal_log = app.query_one(".program_terminal", RichLog)

            app._handle_result(
                CommandResult(
                    Command.RUN,
                    ["Program exited with code 0 (SUCCESS)."],
                    output="hello stdout\n",
                    stderr="guest stderr\n",
                    stop=Stop(
                        StopReason.EXITED,
                        line=1,
                        exit_code=0,
                        exit_name="SUCCESS",
                    ),
                ),
                output_log,
                terminal_log,
            )
            await pilot.pause()

            assert app._terminal_entries == [("stdout", "hello stdout")]
            assert (
                "plain",
                "Program exited with code 0 (SUCCESS).",
            ) in app._log_entries
            assert ("error", "guest stderr") in app._log_entries
            assert ("plain", "\nExecution stopped: exited") in app._log_entries

            app._handle_result(
                CommandResult(
                    Command.RUN,
                    ["CPU exception: boom at line 1."],
                    stop=Stop(StopReason.FAULT, line=1, message="boom"),
                ),
                output_log,
                terminal_log,
            )
            app._handle_result(
                CommandResult(None, ["Unknown register: 'foo'."], ok=False),
                output_log,
                terminal_log,
            )
            await pilot.pause()

            assert app._log_entries[-3] == (
                "plain",
                "CPU exception: boom at line 1.",
            )
            assert app._log_entries[-2] == ("error", "\nExecution stopped: fault")
            assert app._log_entries[-1] == ("error", "Unknown register: 'foo'.")
            assert app._terminal_entries == [("stdout", "hello stdout")]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "stop, expected",
    [
        (Stop(StopReason.FINISHED), False),
        (Stop(StopReason.EXITED, exit_code=0), False),
        (Stop(StopReason.EXITED, exit_code=1), True),
        (Stop(StopReason.EXITED, exit_code=None, message="boom"), True),
        (Stop(StopReason.FAULT, message="boom"), True),
        (Stop(StopReason.BREAKPOINT, line=2), False),
        (Stop(StopReason.STEPPED, line=2), False),
    ],
)
def test_is_error_stop_only_flags_faults_and_failed_exits(stop, expected):
    assert DebugCLI._is_error_stop(stop) is expected


def test_theme_commands_and_monochrome_toggle_update_app_state():
    async def scenario():
        app = DebugCLI(_FakeDebugger())
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app._light_mode is False
            assert app._mono_mode is False
            assert not app.screen.has_class("light")
            assert not app.screen.has_class("mono")

            await _submit(app, pilot, "theme light")
            assert app.theme == "textual-light"
            assert app._light_mode is True
            assert app.screen.has_class("light")
            assert app._log_entries[-1] == ("plain", "Switched to light mode.")

            await _submit(app, pilot, "theme mono")
            assert app._mono_mode is True
            assert app.screen.has_class("light")
            assert app.screen.has_class("mono")
            assert app._log_entries[-1] == ("plain", "Switched to monochrome mode.")

            await _submit(app, pilot, "theme mono")
            assert app._log_entries[-1] == (
                "plain",
                "Already in monochrome mode.",
            )

            app.action_toggle_mono()
            await pilot.pause()
            assert app._mono_mode is False
            assert not app.screen.has_class("mono")
            assert app._log_entries[-1] == ("plain", "Switched to default mode.")

            await _submit(app, pilot, "theme dark")
            assert app.theme == "textual-dark"
            assert app._light_mode is False
            assert not app.screen.has_class("light")
            assert app._log_entries[-1] == ("plain", "Switched to dark mode.")

            await _submit(app, pilot, "theme")
            assert app.theme == "textual-light"
            assert app._light_mode is True
            assert app._log_entries[-1] == ("plain", "Switched to light mode.")

            await _submit(app, pilot, "theme bogus")
            assert app._log_entries[-1] == (
                "plain",
                "Usage: theme [light|dark|mono|default]",
            )

    asyncio.run(scenario())


@pytest.mark.parametrize("key", ["f2", "ctrl+m"])
def test_mono_shortcut_toggles_while_prompt_focused_and_unfocused(key):
    async def scenario():
        app = DebugCLI(_FakeDebugger())
        async with app.run_test() as pilot:
            await pilot.pause()
            prompt = app.query_one("#debug_input", Input)
            assert app.focused is prompt

            await pilot.press(key)
            await pilot.pause()
            assert app._mono_mode is True
            assert app._log_entries[-1] == (
                "plain",
                "Switched to monochrome mode.",
            )

            await pilot.press("escape")
            await pilot.pause()
            assert app.focused is None
            await pilot.press(key)
            await pilot.pause()
            assert app._mono_mode is False
            assert app._log_entries[-1] == ("plain", "Switched to default mode.")

    asyncio.run(scenario())


def test_enter_no_longer_hijacks_ctrl_m_to_focus_prompt():
    async def scenario():
        app = DebugCLI(_FakeDebugger())
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert app.focused is None

            # Legacy terminals send Enter and Ctrl+M as the same key event.
            await pilot.press("enter")
            await pilot.pause()
            assert app.focused is None
            assert app._mono_mode is False

            await pilot.press("i")
            await pilot.pause()
            assert app.focused is app.query_one("#debug_input", Input)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "line",
    [
        '    msg: db "a\\"; b" ; tail',
        "    mov rax, 1 # not a comment",
        "#define LIMIT 5",
    ],
)
def test_cli_comment_splitting_matches_parser_and_debugger(line):
    from interpreter._src.parsing.debugger import Debugger

    code = Storage.strip_comment(line)
    assert DebugCLI._split_comment(line) == (code, line[len(code) :])
    assert Debugger._split_comment(line) == DebugCLI._split_comment(line)
