import asyncio
import re
from collections.abc import Callable
from typing import Any, ClassVar

from rich.markup import escape
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, RichLog, Static

from interpreter._src.parsing.debugger import (
    Command,
    CommandResult,
    Debugger,
    InvalidCommandError,
    StopReason,
)
from interpreter._src.parsing.patter_matching_helpers import (
    INSTRUCTIONS,
    MASKS_DIRECTIVES,
    SIZE_DIRECTIVES,
)


def _invert_hex_color(hex_color: str) -> str:
    """Return the exact RGB opposite by XOR-masking against 0xFFFFFF."""
    return f"#{int(hex_color.lstrip('#'), 16) ^ 0xFFFFFF:06x}"


def _invert_style(style: str) -> str:
    """Replace every #rrggbb color in a Rich style string with its RGB opposite."""
    return re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: _invert_hex_color(m.group(0)), style)


async def _run_chunks_to_stop(
    debugger: Debugger,
    command: Command,
    on_progress: Callable[[], None] | None = None,
) -> CommandResult:
    """Drive run_chunk() to completion while yielding between chunks."""
    while True:
        stop = debugger.run_chunk()
        if on_progress is not None:
            on_progress()
        if stop is not None:
            return debugger.stop_result(command, stop)
        await asyncio.sleep(0)


class DebugCLI(App[None]):
    CSS_PATH = "debug.tcss"

    def __init__(self, debugger: Debugger) -> None:
        super().__init__()
        self.debugger: Debugger = debugger
        self.command_history: list[str] = []
        self.history_index: int = -1
        self._light_mode: bool = False
        self._mono_mode: bool = False
        self._log_entries: list[tuple[str, str]] = []
        self._terminal_entries: list[tuple[str, str]] = []
        self._execution_running: bool = False

    BINDINGS: ClassVar[list[BindingType]] = [
        ("q", "quit", "Quit"),
        ("ctrl+t", "toggle_dark", "Toggle Light/Dark"),
        ("ctrl+m", "toggle_mono", "Toggle Mono/Default"),
        ("escape", "unfocus_prompt", "Unfocus Prompt"),
        ("i", "focus_prompt", "Focus Prompt"),
        Binding("enter", "focus_prompt", "Focus Prompt", show=False),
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
    STACK_SLOTS: ClassVar[int] = 16

    # Syntax token groups derived from the interpreter's own tables.
    INSTRUCTION_NAMES: ClassVar[frozenset[str]] = frozenset(
        op.lower() for group in INSTRUCTIONS.values() for op in group
    )
    SIZE_DIRECTIVE_NAMES: ClassVar[frozenset[str]] = frozenset(
        k.lower() for k in SIZE_DIRECTIVES
    )
    DECLARATION_KEYWORD_NAMES: ClassVar[frozenset[str]] = SIZE_DIRECTIVE_NAMES | {
        "equ",
        "times",
    }
    MASK_KEYWORD_NAMES: ClassVar[frozenset[str]] = frozenset(
        k.lower() for k in MASKS_DIRECTIVES
    )
    LINE_KEYWORD_NAMES: ClassVar[frozenset[str]] = (
        frozenset({"section", "global", "#define"})
        | DECLARATION_KEYWORD_NAMES
        | MASK_KEYWORD_NAMES
    )
    CODE_TOKEN_RE: ClassVar[re.Pattern[str]] = re.compile(
        r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|#define\b|[A-Za-z_]\w*:?'
    )

    # Cyan and red stay their own hues in light mode (darkened for contrast instead of inverted).
    ARROW_STYLE_DARK: ClassVar[str] = "bold cyan"
    ARROW_STYLE_LIGHT: ClassVar[str] = "bold #006673"
    PROMPT_STYLE_DARK: ClassVar[str] = "bold cyan"
    PROMPT_STYLE_LIGHT: ClassVar[str] = "bold #006673"
    # Monochrome variants mute only UI arrow and prompt accents.
    ARROW_STYLE_MONO_DARK: ClassVar[str] = "bold #e4e4e7"
    ARROW_STYLE_MONO_LIGHT: ClassVar[str] = "bold #18181b"
    PROMPT_STYLE_MONO_DARK: ClassVar[str] = "bold #b4b4bc"
    PROMPT_STYLE_MONO_LIGHT: ClassVar[str] = "bold #3f3f46"
    ERROR_STYLE_DARK: ClassVar[str] = "bold red"
    ERROR_STYLE_LIGHT: ClassVar[str] = "bold #b00020"
    KEYWORD_STYLE_DARK: ClassVar[str] = "bold #ff5f56"
    KEYWORD_STYLE_LIGHT: ClassVar[str] = "bold #b00020"
    # Other UI/syntax colors are XOR-masked to their exact RGB opposites (color ^ 0xFFFFFF).
    LABEL_STYLE_DARK: ClassVar[str] = "bold #a0a0a0"
    LABEL_STYLE_LIGHT: ClassVar[str] = _invert_style(LABEL_STYLE_DARK)
    # Keep instructions green in light mode instead of inverting to muted purple (#673c86).
    INSTRUCTION_STYLE_DARK: ClassVar[str] = "bold #98c379"
    INSTRUCTION_STYLE_LIGHT: ClassVar[str] = "bold #177227"

    @property
    def _arrow_style(self) -> str:
        if self._mono_mode:
            return (
                self.ARROW_STYLE_MONO_LIGHT
                if self._light_mode
                else self.ARROW_STYLE_MONO_DARK
            )
        return self.ARROW_STYLE_LIGHT if self._light_mode else self.ARROW_STYLE_DARK

    @property
    def _prompt_style(self) -> str:
        if self._mono_mode:
            return (
                self.PROMPT_STYLE_MONO_LIGHT
                if self._light_mode
                else self.PROMPT_STYLE_MONO_DARK
            )
        return self.PROMPT_STYLE_LIGHT if self._light_mode else self.PROMPT_STYLE_DARK

    @property
    def _error_style(self) -> str:
        return self.ERROR_STYLE_LIGHT if self._light_mode else self.ERROR_STYLE_DARK

    @property
    def _label_style(self) -> str:
        return self.LABEL_STYLE_LIGHT if self._light_mode else self.LABEL_STYLE_DARK

    @property
    def _keyword_style(self) -> str:
        return self.KEYWORD_STYLE_LIGHT if self._light_mode else self.KEYWORD_STYLE_DARK

    @property
    def _instruction_style(self) -> str:
        return (
            self.INSTRUCTION_STYLE_LIGHT
            if self._light_mode
            else self.INSTRUCTION_STYLE_DARK
        )

    def on_mount(self) -> None:
        self._light_mode = self.theme == "textual-light"
        self._apply_screen_theme_class()
        self.theme_changed_signal.subscribe(self, self._on_theme_changed)
        self.update_panels()
        note = self.debugger.source_note
        if note:
            self._write_log("plain", escape(note))
        self.query_one("#debug_input").focus()

    def on_resize(self) -> None:
        if self.is_mounted:
            self.call_after_refresh(self.update_panels)

    def _apply_screen_theme_class(self) -> None:
        if self._light_mode:
            self.screen.add_class("light")
        else:
            self.screen.remove_class("light")
        if self._mono_mode:
            self.screen.add_class("mono")
        else:
            self.screen.remove_class("mono")

    def _on_theme_changed(self, theme: Any) -> None:
        self._light_mode = not bool(getattr(theme, "dark", True))
        if self.is_mounted:
            self._apply_screen_theme_class()
            self.update_panels()
            self._refresh_log()
            self._refresh_terminal()

    def _render_terminal_entry(
        self, terminal_log: RichLog, kind: str, content: str
    ) -> None:
        if kind == "error":
            terminal_log.write(Text(content, style=self._error_style))
        elif kind == "status":
            terminal_log.write(Text(content, style=self._label_style))
        else:
            terminal_log.write(content)

    def _write_terminal(
        self,
        kind: str,
        content: str,
        terminal_log: RichLog | None = None,
    ) -> None:
        self._terminal_entries.append((kind, content))
        target = (
            terminal_log
            if terminal_log is not None
            else self.query_one(".program_terminal", RichLog)
        )
        self._render_terminal_entry(target, kind, content)

    def _refresh_terminal(self) -> None:
        terminal_log = self.query_one(".program_terminal", RichLog)
        terminal_log.clear()
        for kind, content in self._terminal_entries:
            self._render_terminal_entry(terminal_log, kind, content)

    def _render_log_entry(self, output_log: RichLog, kind: str, content: str) -> None:
        if kind == "prompt":
            output_log.write(Text(content, style=self._prompt_style))
        elif kind == "error":
            output_log.write(Text(content, style=self._error_style))
        else:
            output_log.write(content)

    def _write_log(
        self, kind: str, content: str, output_log: RichLog | None = None
    ) -> None:
        self._log_entries.append((kind, content))
        target = (
            output_log
            if output_log is not None
            else self.query_one(".debug_output", RichLog)
        )
        self._render_log_entry(target, kind, content)

    def _refresh_log(self) -> None:
        output_log = self.query_one(".debug_output", RichLog)
        output_log.clear()
        for kind, content in self._log_entries:
            self._render_log_entry(output_log, kind, content)

    def action_toggle_dark(self) -> None:
        self.theme = (
            "textual-dark" if self.theme == "textual-light" else "textual-light"
        )

    def action_toggle_mono(self) -> None:
        target = "default" if self._mono_mode else "mono"
        self._set_theme(target, self.query_one(".debug_output", RichLog))

    async def action_quit(self) -> None:
        self.exit()

    def action_unfocus_prompt(self) -> None:
        self.set_focus(None)

    def action_focus_prompt(self) -> None:
        prompt = self.query_one("#debug_input", Input)
        if self.focused is not prompt:
            prompt.focus()

    def action_history_up(self) -> None:
        prompt = self.query_one("#debug_input", Input)
        if self.focused is not prompt or not self.command_history:
            return
        if self.history_index < len(self.command_history) - 1:
            self.history_index += 1
            prompt.value = self.command_history[-(self.history_index + 1)]

    def action_history_down(self) -> None:
        prompt = self.query_one("#debug_input", Input)
        if self.focused is not prompt:
            return
        if self.history_index > 0:
            self.history_index -= 1
            prompt.value = self.command_history[-(self.history_index + 1)]
        elif self.history_index == 0:
            self.history_index = -1
            prompt.value = ""

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        user_input = event.value.strip()
        if not user_input:
            return

        event.input.value = ""
        output_log = self.query_one(".debug_output", RichLog)
        terminal_log = self.query_one(".program_terminal", RichLog)
        if self._execution_running:
            self._write_log(
                "plain", "Program is running; wait for it to stop.", output_log
            )
            return

        self.command_history.append(user_input)
        self.history_index = -1
        self._write_log("prompt", f">>> {user_input}", output_log)

        tokens = user_input.lower().split()
        if tokens[:2] == ["no", "help"] or tokens[0] in ("nohelp", "nh"):
            extra = tokens[2:] if tokens[:2] == ["no", "help"] else tokens[1:]
            if extra:
                self._write_log("plain", "'no help' takes no arguments.", output_log)
            else:
                self._set_help_visible(False, output_log)
            return

        if tokens[:2] == ["no", "stack"] or tokens[0] in ("nostack", "nst"):
            extra = tokens[2:] if tokens[:2] == ["no", "stack"] else tokens[1:]
            if extra:
                self._write_log("plain", "'no stack' takes no arguments.", output_log)
            else:
                self._set_stack_visible(False, output_log)
            return

        if tokens[0] in ("stack", "st"):
            if len(tokens) == 1:
                self._set_stack_visible(None, output_log)
            elif len(tokens) == 2 and tokens[1] in ("show", "on"):
                self._set_stack_visible(True, output_log)
            elif len(tokens) == 2 and tokens[1] in ("hide", "off"):
                self._set_stack_visible(False, output_log)
            else:
                self._write_log("plain", "Usage: stack [show|hide]", output_log)
            return

        if tokens[0] in ("light", "dark"):
            if len(tokens) > 1:
                self._write_log(
                    "plain", "Usage: theme [light|dark|mono|default]", output_log
                )
            else:
                self._set_theme(tokens[0], output_log)
            return

        if tokens[0] == "theme":
            if len(tokens) == 1:
                self._set_theme("toggle", output_log)
            elif len(tokens) == 2:
                self._set_theme(tokens[1], output_log)
            else:
                self._write_log(
                    "plain", "Usage: theme [light|dark|mono|default]", output_log
                )
            return

        try:
            execution = self.debugger.parse(user_input)
        except InvalidCommandError:
            result = self.debugger.submit(user_input)
        else:
            if (
                execution.command in (Command.RUN, Command.CONTINUE)
                and not self.debugger.done
            ):
                self._execution_running = True
                try:
                    result = await _run_chunks_to_stop(
                        self.debugger,
                        execution.command,
                        on_progress=self.update_panels,
                    )
                finally:
                    self._execution_running = False
            else:
                result = self.debugger.execute(execution)
        self._handle_result(result, output_log, terminal_log)

    def _handle_result(
        self,
        result: CommandResult,
        output_log: RichLog,
        terminal_log: RichLog,
    ) -> None:
        if result.command is Command.HELP and result.ok:
            self._set_help_visible(True, output_log)
            return

        log_kind = "plain" if result.ok else "error"
        for line in result.lines:
            self._write_log(
                log_kind, line if log_kind == "error" else escape(line), output_log
            )

        if result.output:
            stdout_text = result.output.removesuffix("\n")
            self._write_terminal("stdout", stdout_text, terminal_log)

        self.update_panels()

        if result.quit:
            self.exit()
            return

        if result.stop and result.stop.reason in (
            StopReason.FINISHED,
            StopReason.EXITED,
            StopReason.FAULT,
        ):
            self._write_log(
                "error",
                f"\nExecution stopped: {result.stop.reason.value}",
                output_log,
            )

    def _set_theme(self, mode: str, output_log: RichLog) -> None:
        if mode in ("mono", "default"):
            target_mono = mode == "mono"
            label = "monochrome" if target_mono else "default"
            if self._mono_mode == target_mono:
                self._write_log("plain", f"Already in {label} mode.", output_log)
                return
            self._mono_mode = target_mono
            self._apply_screen_theme_class()
            self.update_panels()
            self._refresh_log()
            self._refresh_terminal()
            self._write_log("plain", f"Switched to {label} mode.", output_log)
            return

        if mode == "toggle":
            target = "textual-dark" if self._light_mode else "textual-light"
        elif mode == "light":
            target = "textual-light"
        elif mode == "dark":
            target = "textual-dark"
        else:
            self._write_log(
                "plain", "Usage: theme [light|dark|mono|default]", output_log
            )
            return

        label = "light" if target == "textual-light" else "dark"
        if self.theme == target:
            self._write_log("plain", f"Already in {label} mode.", output_log)
            return
        self.theme = target
        self._write_log("plain", f"Switched to {label} mode.", output_log)

    def _set_help_visible(self, visible: bool, output_log: RichLog) -> None:
        help_panel = self.query_one(".help_wrapper", Vertical)
        if help_panel.display == visible:
            state = "shown" if visible else "hidden"
            self._write_log("plain", f"Help panel is already {state}.", output_log)
            return
        help_panel.display = visible
        self._write_log(
            "plain",
            "Help panel shown." if visible else "Help panel hidden.",
            output_log,
        )

    def _set_stack_visible(self, visible: bool | None, output_log: RichLog) -> None:
        stack_panel = self.query_one(".stack_wrapper", Vertical)
        target = (not stack_panel.display) if visible is None else visible
        if stack_panel.display == target:
            state = "shown" if target else "hidden"
            self._write_log("plain", f"Stack panel is already {state}.", output_log)
            return
        stack_panel.display = target
        if target:
            self._update_stack_panel()
        self._write_log(
            "plain",
            "Stack panel shown." if target else "Stack panel hidden.",
            output_log,
        )

    @staticmethod
    def _parse_reg_int(value: int | str | None) -> int | None:
        if value is None:
            return None
        if isinstance(value, int):
            return value
        try:
            return int(value, 0)
        except ValueError:
            return None

    def _read_stack_entries(self, rsp: int) -> list[tuple[int, int]]:
        if rsp < 0:
            return []
        entries: list[tuple[int, int]] = []
        for i in range(self.STACK_SLOTS):
            addr = rsp + i * 8
            try:
                raw = self.debugger.examine_memory(addr, 1, 8, "u")[addr]
            except InvalidCommandError:
                break
            val = raw if isinstance(raw, int) else int(raw, 0)
            entries.append((addr, val))
        return entries

    def _update_stack_panel(self, regs: dict[str, int | str] | None = None) -> None:
        stack_panel = self.query_one(".stack_wrapper", Vertical)
        if not stack_panel.display:
            return

        if regs is None:
            regs = self.debugger.read_registers(num_rep=16)

        raw_rsp = regs.get("rsp") if "rsp" in regs else regs.get("RSP")
        raw_rbp = regs.get("rbp") if "rbp" in regs else regs.get("RBP")
        rsp = self._parse_reg_int(raw_rsp)
        rbp = self._parse_reg_int(raw_rbp)

        stack_widget = self.query_one(".stack_wrapper Static", Static)
        label_style = self._label_style
        if rsp is None:
            stack_widget.update(Text("(RSP unavailable)", style=label_style))
            return

        entries = self._read_stack_entries(rsp)
        if not entries:
            stack_widget.update(
                Text(f"(empty or unmapped at 0x{rsp:x})", style=label_style)
            )
            return

        addr_width = max(len(f"0x{addr:x}") for addr, _ in entries)
        arrow_style = self._arrow_style
        instruction_style = self._instruction_style
        stack_text = Text(no_wrap=True)
        for i, (addr, val) in enumerate(entries):
            if i:
                stack_text.append("\n")
            if addr == rsp and addr == rbp:
                stack_text.append("S/B ", style=arrow_style)
            elif addr == rsp:
                stack_text.append("RSP ", style=arrow_style)
            elif addr == rbp:
                stack_text.append("RBP ", style=instruction_style)
            else:
                stack_text.append("    ")
            stack_text.append(f"{f'0x{addr:x}':>{addr_width}}:", style=label_style)
            stack_text.append(f" 0x{val:016x}")
        stack_widget.update(stack_text)

    def _cli_help_text(self) -> str:
        lines = self.debugger.help_text().splitlines()
        extra_lines = [
            "  no help (nh)                         hide this panel",
            "  stack (st) [show|hide]               toggle/show/hide stack panel",
            "  no stack (nst)                       hide stack panel",
            "  theme [light|dark|mono|default]      toggle light/dark or switch style",
        ]
        for i, line in enumerate(lines):
            if line.lstrip().startswith("help (h)"):
                lines[i + 1 : i + 1] = extra_lines
                return "\n".join(lines)
        lines.extend(extra_lines)
        return "\n".join(lines)

    @staticmethod
    def _is_flag_set(value: int | str) -> bool:
        return (value if isinstance(value, int) else int(value, 0)) == 1

    @staticmethod
    def _split_comment(line: str) -> tuple[str, str]:
        quote: str | None = None
        escaped = False
        for i, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if quote is not None:
                if ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
                continue
            if ch in ("'", '"'):
                quote = ch
            elif ch == ";":
                return line[:i], line[i:]
        return line, ""

    @classmethod
    def _append_highlighted_code(
        cls,
        target: Text,
        raw_code: str,
        keyword_style: str,
        instruction_style: str,
    ) -> None:
        code_part, comment_part = cls._split_comment(raw_code)
        cursor = 0
        pos = "start"
        in_times = False
        for match in cls.CODE_TOKEN_RE.finditer(code_part):
            start, end = match.span()
            if start > cursor:
                target.append(code_part[cursor:start])
            token = match.group(0)
            style: str | None = None

            if token[0] in ("'", '"'):
                pass
            elif pos == "start":
                if token.endswith(":"):
                    pass
                else:
                    low = token.lower()
                    if low in cls.INSTRUCTION_NAMES:
                        style = instruction_style
                        pos = "operands"
                    elif low in cls.LINE_KEYWORD_NAMES:
                        style = keyword_style
                        in_times = low == "times"
                        pos = "operands"
                    else:
                        pos = "after_name"
            elif pos == "after_name":
                low = token.lower()
                if low in cls.DECLARATION_KEYWORD_NAMES:
                    style = keyword_style
                    in_times = low == "times"
                pos = "operands"
            else:
                low = token.lower()
                if low in cls.MASK_KEYWORD_NAMES:
                    style = keyword_style
                elif in_times and low in cls.SIZE_DIRECTIVE_NAMES:
                    style = keyword_style
                    in_times = False

            target.append(token, style=style) if style else target.append(token)
            cursor = end

        if cursor < len(code_part):
            target.append(code_part[cursor:])
        if comment_part:
            target.append(comment_part)

    @classmethod
    def _format_flags_line(
        cls,
        flag_values: dict[str, int | str],
        panel_width: int,
        label_style: str,
    ) -> Text:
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
        line = Text()
        line.append(f"{'FLAGS':<7}", style=label_style)
        line.append(f" {flags_display}")
        return line

    def get_ui_state(self) -> dict[str, Any]:
        return {"registers": self.debugger.read_registers(num_rep=16)}

    def update_panels(self) -> None:
        source_lines = self.debugger.source_lines()
        num_width = len(str(max((line.number for line in source_lines), default=0)))
        program_text = Text()
        arrow_style = self._arrow_style
        keyword_style = self._keyword_style
        instruction_style = self._instruction_style

        for i, line in enumerate(source_lines):
            if i:
                program_text.append("\n")
            if line.is_current and line.has_breakpoint:
                program_text.append("->", style=arrow_style)
                program_text.append("b ")
            elif line.is_current:
                program_text.append("->", style=arrow_style)
                program_text.append("  ")
            elif line.has_breakpoint:
                program_text.append("  b ")
            else:
                program_text.append("    ")
            program_text.append(f"{line.number:>{num_width}}: ")
            self._append_highlighted_code(
                program_text, line.text, keyword_style, instruction_style
            )

        program_widget = self.query_one(".program Static", Static)
        program_widget.update(program_text)

        state = self.get_ui_state()
        regs = state["registers"]

        # EFLAGS is part of the register map, so it is listed like the others.
        # Individual flags are replaced by a single fixed-position FLAGS line
        # directly below EFLAGS (TF is omitted).
        flag_values: dict[str, int | str] = {}
        reg_lines: list[Text] = []
        eflags_index: int | None = None
        label_style = self._label_style
        for r, val in regs.items():
            name = r.upper()
            if name in self.FLAG_KEYS:
                flag_values[name] = val
                continue
            row = Text()
            row.append(f"{name:<7}", style=label_style)
            row.append(f" {val}")
            reg_lines.append(row)
            if name == "EFLAGS":
                eflags_index = len(reg_lines)

        reg_widget = self.query_one(".registers Static", Static)
        flags_line = self._format_flags_line(
            flag_values, reg_widget.content_region.width, label_style
        )
        if eflags_index is not None:
            reg_lines.insert(eflags_index, flags_line)
        else:
            reg_lines.append(flags_line)

        reg_text = Text()
        for i, row in enumerate(reg_lines):
            if i:
                reg_text.append("\n")
            reg_text.append_text(row)
        reg_widget.update(reg_text)
        self._update_stack_panel(regs)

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

                # Output Log + toggleable Stack panel
                with Horizontal(classes="middle_row"):
                    output_panel = Vertical(classes="debug_wrapper")
                    output_panel.border_title = " Output Log "
                    with output_panel:
                        yield RichLog(
                            highlight=True, markup=True, classes="debug_output"
                        )

                    stack_panel = Vertical(classes="stack_wrapper")
                    stack_panel.border_title = " Stack "
                    stack_panel.display = False
                    with stack_panel:
                        yield Static(markup=False)

                cmd_input = Input(placeholder=">>> ", id="debug_input")
                cmd_input.border_title = " Command Prompt "
                yield cmd_input

            # Right Panel: Registers + Output Terminal
            with Vertical(classes="right_panel"):
                reg_panel = Vertical(classes="registers")
                reg_panel.border_title = " Registers "
                with reg_panel:
                    yield Static(markup=False)

                terminal_panel = Vertical(classes="terminal_wrapper")
                terminal_panel.border_title = " Output Terminal "
                with terminal_panel:
                    yield RichLog(
                        highlight=False,
                        markup=False,
                        wrap=True,
                        min_width=0,
                        auto_scroll=True,
                        classes="program_terminal",
                    )
