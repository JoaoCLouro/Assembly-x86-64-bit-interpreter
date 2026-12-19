from typing import Any, ClassVar

from rich.markup import escape
from textual.app import App, ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, RichLog, Static

from interpreter._src.parsing.debugger import Command, Debugger, StopReason


class DebugCLI(App[None]):
    CSS_PATH = "debug.tcss"

    def __init__(self, debugger: Debugger) -> None:
        super().__init__()
        self.debugger: Debugger = debugger
        self.command_history: list[str] = []
        self.history_index: int = -1

    BINDINGS: ClassVar[list[BindingType]] = [
        ("q", "quit", "Quit"),
        ("up", "history_up", "Previous Command"),
        ("down", "history_down", "Next Command"),
    ]

    # Single-bit flags hidden from individual register rows (TF is dropped).
    FLAG_KEYS: ClassVar[frozenset[str]] = frozenset(
        {"ZF", "CF", "SF", "OF", "PF", "TF"}
    )
    # Standard x86 EFLAGS order (MSB -> LSB): OF(11), SF(7), ZF(6), PF(2), CF(0).
    DISPLAY_FLAGS: ClassVar[tuple[tuple[str, str], ...]] = (
        ("OF", "O"),
        ("SF", "S"),
        ("ZF", "Z"),
        ("PF", "P"),
        ("CF", "C"),
    )
    FLAGS_LABEL_WIDTH: ClassVar[int] = 8  # len(f"{'FLAGS':<7} ")
    MIN_FLAG_GAP: ClassVar[int] = 1
    MAX_FLAG_GAP: ClassVar[int] = 2

    def on_mount(self) -> None:
        self.update_panels()
        note = self.debugger.source_note
        if note:
            self.query_one(".debug_output", RichLog).write(escape(note))
        self.query_one("#debug_input").focus()

    def on_resize(self) -> None:
        if self.is_mounted:
            self.call_after_refresh(self.update_panels)

    async def action_quit(self) -> None:
        self.exit()

    def action_history_up(self) -> None:
        if not self.command_history:
            return
        if self.history_index < len(self.command_history) - 1:
            self.history_index += 1
            cmd = self.command_history[-(self.history_index + 1)]
            self.query_one("#debug_input", Input).value = cmd

    def action_history_down(self) -> None:
        if not self.command_history:
            return
        if self.history_index > 0:
            self.history_index -= 1
            cmd = self.command_history[-(self.history_index + 1)]
            self.query_one("#debug_input", Input).value = cmd
        elif self.history_index == 0:
            self.history_index = -1
            self.query_one("#debug_input", Input).value = ""

    def on_input_submitted(self, event: Input.Submitted) -> None:
        user_input = event.value.strip()
        if not user_input:
            return

        self.command_history.append(user_input)
        self.history_index = -1
        event.input.value = ""

        output_log = self.query_one(".debug_output", RichLog)
        # Escaped because source lines and program output can contain "[...]"
        # (e.g. "mov rax, [rbx]"), which the log would read as markup.
        output_log.write(f"[bold cyan]>>> {escape(user_input)}[/bold cyan]")

        tokens = user_input.lower().split()
        if tokens[:2] == ["no", "help"] or tokens[0] in ("nohelp", "nh"):
            extra = tokens[2:] if tokens[:2] == ["no", "help"] else tokens[1:]
            if extra:
                output_log.write("'no help' takes no arguments.")
            else:
                self._set_help_visible(False, output_log)
            return

        result = self.debugger.submit(user_input)

        if result.command is Command.HELP and result.ok:
            self._set_help_visible(True, output_log)
            return

        for line in result.lines:
            output_log.write(escape(line))
        if result.output:
            output_log.write(escape(result.output))

        self.update_panels()

        if result.quit:
            self.exit()
            return

        if result.stop and result.stop.reason in (
            StopReason.FINISHED,
            StopReason.EXITED,
            StopReason.FAULT,
        ):
            output_log.write(
                f"\n[bold red]Execution stopped: {result.stop.reason.value}[/bold red]"
            )

    def _set_help_visible(self, visible: bool, output_log: RichLog) -> None:
        help_panel = self.query_one(".help_wrapper", Vertical)
        if help_panel.display == visible:
            state = "shown" if visible else "hidden"
            output_log.write(f"Help panel is already {state}.")
            return
        help_panel.display = visible
        output_log.write("Help panel shown." if visible else "Help panel hidden.")

    def _cli_help_text(self) -> str:
        lines = self.debugger.help_text().splitlines()
        hide_line = "  no help (nh)                         hide this panel"
        for i, line in enumerate(lines):
            if line.lstrip().startswith("help (h)"):
                lines.insert(i + 1, hide_line)
                return "\n".join(lines)
        lines.append(hide_line)
        return "\n".join(lines)

    @staticmethod
    def _is_flag_set(value: int | str) -> bool:
        return (value if isinstance(value, int) else int(value, 0)) == 1

    @classmethod
    def _format_flags_line(
        cls, flag_values: dict[str, int | str], panel_width: int
    ) -> str:
        count = len(cls.DISPLAY_FLAGS)
        if panel_width <= 0:
            gap = cls.MAX_FLAG_GAP
        else:
            fit_gap = (panel_width - cls.FLAGS_LABEL_WIDTH - count) // (count - 1)
            gap = max(cls.MIN_FLAG_GAP, min(cls.MAX_FLAG_GAP, fit_gap))

        sep = " " * gap
        flags_display = sep.join(
            label if cls._is_flag_set(flag_values.get(key, 0)) else " "
            for key, label in cls.DISPLAY_FLAGS
        )
        return f"[bold text-muted]{'FLAGS':<7}[/] {flags_display}"

    def get_ui_state(self) -> dict[str, Any]:
        return {"registers": self.debugger.read_registers(num_rep=16)}

    def update_panels(self) -> None:
        program_widget = self.query_one(".program Static", Static)
        program_widget.update("\n".join(self.debugger.program_lines()))

        state = self.get_ui_state()
        regs = state["registers"]

        # EFLAGS is part of the register map, so it is listed like the others.
        # Individual flags are replaced by a single fixed-position FLAGS line
        # directly below EFLAGS (TF is omitted).
        flag_values: dict[str, int | str] = {}
        reg_lines: list[str] = []
        eflags_index: int | None = None
        for r, val in regs.items():
            name = r.upper()
            if name in self.FLAG_KEYS:
                flag_values[name] = val
                continue
            reg_lines.append(f"[bold text-muted]{name:<7}[/] {val}")
            if name == "EFLAGS":
                eflags_index = len(reg_lines)

        reg_widget = self.query_one(".registers Static", Static)
        flags_line = self._format_flags_line(
            flag_values, reg_widget.content_region.width
        )
        if eflags_index is not None:
            reg_lines.insert(eflags_index, flags_line)
        else:
            reg_lines.append(flags_line)

        reg_widget.update("\n".join(reg_lines))

    def compose(self) -> ComposeResult:
        with Horizontal():
            program_panel = Vertical(classes="program")
            program_panel.border_title = " Program Source "
            with program_panel:
                yield Static(markup=False)

            with Vertical(classes="center_panel"):
                # New Help Panel
                help_panel = Vertical(classes="help_wrapper")
                help_panel.border_title = "  Commands "
                with help_panel:
                    yield Static(
                        self._cli_help_text(), classes="help_text", markup=False
                    )

                # Output Log
                output_panel = Vertical(classes="debug_wrapper")
                output_panel.border_title = " Output Log "
                with output_panel:
                    yield RichLog(highlight=True, markup=True, classes="debug_output")

                cmd_input = Input(placeholder=">>> ", id="debug_input")
                cmd_input.border_title = " Command Prompt "
                yield cmd_input

            # Registers Panel
            reg_panel = Vertical(classes="registers")
            reg_panel.border_title = " Registers "
            with reg_panel:
                yield Static(markup=True)
