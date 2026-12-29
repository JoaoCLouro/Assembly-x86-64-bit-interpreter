# Debugger

A GDB-style debugger for the x86-64 interpreter. It wraps a `Control_Unit` and lets you pause execution, step through instructions, set breakpoints, and inspect registers, the stack, and memory using commands modelled on [GDB](https://sourceware.org/gdb/documentation/).

It is built in layers so any front end can sit on top of it:

* A **plain-terminal prompt** (`repl()`) is included in the core debugger.

* A **Textual TUI front end** (`DebugCLI` in `interpreter/_src/clis/debug.py`) sits on top of the same parsing, execution, and data methods, adding syntax highlighting on a compacted source view, a split output terminal, a toggleable stack viewer, a compact flags bar, and light/dark/monochrome styles.

* [Starting the debugger](#starting-the-debugger)

* [Sample session](#sample-session)

* [How commands are matched](#how-commands-are-matched)

* [Command reference](#command-reference)

* [Textual TUI (`DebugCLI`)](#textual-tui-debugcli)

* [What the debugger prints](#what-the-debugger-prints)

* [Examples](#examples)

* [Differences from GDB](#differences-from-gdb)

* [Notes and limitations](#notes-and-limitations)

* [Using it from code](#using-it-from-code)

* [Testing](#testing)

* [Where to learn more](#where-to-learn-more)

## Starting the debugger

The debugger wraps an existing `Control_Unit` (`interpreter._src.parsing.control_unit`). It does not create one. The [architecture guide](architecture.md) shows how `Segment_Mapper`, `Control_Unit`, and the debugger relate.

```python
from interpreter._src.parsing.debugger import Debugger

Debugger(control_unit).repl()
```

`repl()` shows the line about to run, then reads commands at the `(debugger)` prompt until you quit. When you quit, `repl()` **returns** instead of exiting the process, so the caller decides what happens next.

To launch the Textual TUI from the command line, pass `-d` when running the interpreter (use `--` to separate interpreter options from program arguments):

```bash
uv run interpreter program.asm -d -- arg1 arg2
```

In CLI debug mode, the runner attaches the original source to the debugger. The TUI then displays a compacted source view with comments and blank lines removed and lines renumbered; see [Textual TUI](#textual-tui-debugcli) and [Notes and limitations](#notes-and-limitations) for the exact rules.

See the [CLI reference](cli.md) for all interpreter flags and prompting rules, and the [Python API reference](api.md) if you want to run programs programmatically without the debugger UI.

## Sample session

This is real output. The program is small, with a breakpoint at line 4.

```
1: _start:
(debugger) break 4
Breakpoint set at line 4.
(debugger) run
Breakpoint hit at line 4.
4: add rax, rbx
(debugger) stepi
5: push rax
(debugger) info registers rax
rax     3
(debugger) radix hex
Output radix set to hexadecimal (base 16).
(debugger) info registers eflags
eflags  0x246
(debugger) x/2wx $rsp
0x1000:   0x12345678   0xffffffff
(debugger) x/2dw $rsp
0x1000:   305419896    -1
(debugger) x/4bx msg
0x600000: 0x68 0x69 0x0a 0x00
(debugger) continue
hello from the program
Program finished.
(debugger) quit
Exiting debugger.
```

Text the program itself prints while it runs (`hello from the program` above) appears before the message saying why execution stopped.

Type `help` at any time to list the available commands.

## How commands are matched

Input is case-insensitive and matched in three steps, so you rarely need to type a full command:

1. **Exact aliases** are checked first (`r`, `s`, `si`, `c`, `b`, `d`, `i`, `h`, `q`).
2. **Exact command names** come next.
3. **Unique prefixes** are accepted last. If a prefix matches more than one command, you get an "ambiguous" error instead of a guess.

This works on both words of `info` commands, so all of these mean the same thing:

```
info registers
inf re
i r
```

Bad input never ends the session. You get an error message and the prompt comes back. Blank lines are ignored.

## Command reference

### Core debugger commands

| Command | Aliases | What it does |
| --- | --- | --- |
| `run` | `r` | Run until a breakpoint or the end of the program |
| `step instruction` | `s`, `si`, `stepi`, `step` | Execute exactly one instruction |
| `continue` | `c` | Resume until the next breakpoint or the end |
| `break LINE` | `b` | Set a breakpoint at a line number |
| `delete LINE` | `d` | Remove the breakpoint at a line number |
| `info breakpoints` | `i b`, `info b` | List all breakpoints |
| `info registers [REG]` | `i r`, `info reg` | Show all registers, or just one |
| `x/NFU ADDRESS` | `x` | Examine memory |
| `radix [BASE]` |  | Show or change the numerical representation |
| `help` | `h` | List commands |
| `quit` | `q`, `exit` | Leave the debugger |

`run` and `continue` do the same thing. Neither restarts the program.

### Textual TUI commands

These commands are handled directly by `DebugCLI` (`interpreter/_src/clis/debug.py`):

| Command | Aliases | What it does |
| --- | --- | --- |
| `help` | `h` | Show the Commands help panel |
| `no help` | `nohelp`, `nh` | Hide the Commands help panel |
| `stack [show\|hide]` | `st`, `st on`, `st off` | Toggle, show, or hide the Stack panel |
| `no stack` | `nostack`, `nst` | Hide the Stack panel |
| `theme [light\|dark\|mono\|default]` | `light`, `dark` | Toggle or switch styles: bare `theme` toggles light/dark, `theme mono`/`theme default` switches the monochrome chrome on/off, and `light`/`dark` switch directly |

### Running

* **`step instruction`** executes one instruction and shows the next line.
* **`run` / `continue`** execute until a breakpoint is reached or the program ends. The first instruction always runs before breakpoints are checked, so continuing while stopped on a breakpoint moves past it. The same applies to `run` from the starting line: a breakpoint on that line does not stop it.
* After the program has ended, `continue` says `The program is not being run.` and `step` says `Program has finished.` Neither executes anything.

### Breakpoints

* `break LINE` and `delete LINE` take a positive line number, counted from 1.
* Setting a breakpoint that already exists, or deleting one that doesn't, is reported and changes nothing.
* `info breakpoints` lists the lines currently set, in numeric order.
* When the CLI attaches the original source, line numbers refer to the debugger's compacted display (comments and blank lines removed), not to physical lines in the source file.

### Registers

`info registers` shows every register. `info registers REG` shows one. The leading `$` is optional here (`rax` and `$rax` are equivalent), and names are case-insensitive.

You can request:

* **64-bit general-purpose registers:** `rax`, `rbx`, `rcx`, `rdx`, `rsi`, `rdi`, `rbp`, `rsp`, `r8` to `r15`
* **Sub-registers:** `eax`, `ax`, `al`, `ah`, `si`, `sil`, `r8d`, and so on, shown at their real width
* **`rip`:** the instruction pointer (displayed 1-based to match line numbers; see [Notes](#notes-and-limitations))
* **`eflags`:** the whole flags register, read directly from the register file
* **Individual flags:** `zf`, `cf`, `sf`, `of`, `pf`, `tf`

### Examining memory

```
x/NFU ADDRESS
```

`N`, `F` and `U` are all optional. The count comes first, then the format and unit letters in any order.

| Part | Meaning | Values | Default |
| --- | --- | --- | --- |
| `N` | How many units to show | any positive number | `1` |
| `F` | Format | `x` hex, `d` signed decimal, `u` unsigned decimal | `x` |
| `U` | Unit size | `b` 1 byte, `h` 2 bytes, `w` 4 bytes, `g` 8 bytes | `g` |

`ADDRESS` can be:

* A literal number (`0x4010a0` or `4198560`)
* A register written **with** a `$` (`$rsp`)
* A **label/variable name** defined in the program (e.g. `msg`, `exit_code`)

Memory is read little-endian.

### Numerical representation

```
radix            show the current base
radix 16         switch to hexadecimal
radix hex        same thing
```

Accepted values are `2`, `8`, `10`, `16`, or `bin`, `oct`, `dec`, `hex`. The default is `10`.

The radix applies to **register output**. `x/` has its own format letters and is not affected by it.

## Textual TUI (`DebugCLI`)

The Textual interface (`interpreter/_src/clis/debug.py` and its stylesheet `interpreter/_src/clis/debug.tcss`) organizes the session into three columns:

1. **Left — Program Source:**
   * Displays a flush-left cyan `->` arrow on the current line and a `b` marker on breakpoints.
   * Line numbers are right-aligned so the last digit and `:` stay aligned across 1-, 2-, and 3-digit lines.
   * When the CLI attaches the original source, the view is compacted: blank lines and comment-only lines are removed, inline comments are stripped, and remaining lines are renumbered from 1. Labels, instructions, directives, and `#define` lines are kept. If source attachment fails, the debugger falls back to the parsed program lines.
   * Syntax highlighting distinguishes **instructions** (green in dark mode, green in light mode) and **keywords/directives** (red in both modes) while skipping comments and quoted strings.
2. **Center — Commands, Output Log / Stack, and Command Prompt:**
   * **Commands panel:** Toggleable with `help` (`h`) and `no help` (`nh`).
   * **Output Log & Stack panel:** Side-by-side in the middle row. The `Stack` panel starts hidden so `Output Log` spans the full center width; toggle it with `stack` (`st`) or hide it with `no stack` (`nst`). When visible, it shows up to 16 8-byte slots starting at `RSP`, marking `RSP`, `RBP`, or `S/B` (when equal).
   * **Command Prompt:** Accepts all debugger and TUI commands with command history navigation (`Up` / `Down`).
3. **Right — Registers & Output Terminal:**
   * **Registers panel:** Shows general-purpose registers, `RIP` (1-based), `EFLAGS`, and a single compact `FLAGS` line directly below `EFLAGS`.
     * Flags appear in x86 bit order (`MSB → LSB`): `O` (OF, bit 11), `S` (SF, bit 7), `Z` (ZF, bit 6), `P` (PF, bit 2), `C` (CF, bit 0). `TF` is omitted.
     * Only **set** (`1`) flags display their letter; unset (`0`) flags render as spaces so positions stay fixed.
     * Spacing adapts automatically on resize (2 spaces normally, dropping to 1 space on narrow panes).
   * **Output Terminal:** Splits the remaining height below `Registers` to display captured program `stdout` (`syscall` writes to fd 1) only. Command echoes, help/status/error messages, execution-stop messages, and guest `stderr` (fd 2) appear in the `Output Log` (errors and guest stderr in red there).

### Keyboard shortcuts

| Key | Action |
| --- | --- |
| `Esc` | Unfocus the Command Prompt |
| `i` | Refocus the Command Prompt (when unfocused) |
| `Ctrl+T` | Toggle light/dark mode |
| `F2` | Toggle monochrome/default style (works in all terminals) |
| `Ctrl+M` | Toggle monochrome/default style on terminals that distinguish `Ctrl+M` from `Enter` |
| `Up` / `Down` | Cycle command history (when prompt is focused) |
| `q` | Quit (when prompt is unfocused) |

### Light, dark, and monochrome modes

Toggle light/dark with `Ctrl+T`, the `theme` command, or the `light`/`dark` shortcuts. Toggle monochrome chrome with `F2`, `Ctrl+M` (on terminals with enhanced keyboard reporting), or `theme mono` / `theme default`. Most legacy terminals send the same key code for `Ctrl+M` and `Enter`, so `F2` is the reliable shortcut. Monochrome switches panel backgrounds, borders, and the arrow/prompt accents to a grayscale palette while keeping syntax highlighting and error colors.

Existing `Output Log` and `Output Terminal` entries re-render automatically when switching styles. In light mode, most UI and syntax colors use exact RGB inverses (`color ^ 0xFFFFFF`) with deliberate exceptions: cyan arrows/prompts and red keywords/errors are darkened to keep their hues, and instructions stay green rather than inverting to muted purple.

## What the debugger prints

| Situation | Output |
| --- | --- |
| Stopped after a step | `5: push rax` (the next line, as `N: instruction`) |
| Stopped at a breakpoint | `Breakpoint hit at line 4.` then the line |
| Program ended normally | `Program finished.` |
| Program called `sys.exit` | `Program exited with code 3 at line 7.` (with the code's name when it has one, e.g. `7 (INVALID_SYSCALL)`) |
| Emulated CPU fault | `CPU exception: <message> at line 4.` |
| `info registers` | One row per register: the name padded to 8 characters, then the value |
| `x/NFU` | Rows of an address and then the values. Hex values are zero-padded to the unit width. Rows hold 8 bytes or halfwords, 4 words, or 2 giants |
| Problem with a command | The error message, for example `Unknown register: 'foo'.` or `Cannot access memory at 0x9000: ...` |

If a line is a label, it is shown as the label (`1: _start:`).

In the Textual TUI, command output, status/error lines (including the
`Execution stopped: ...` message), and guest `stderr` are written to the
`Output Log`; only captured program `stdout` is written to the `Output
Terminal`. Clean stops and clean exits are shown as status text, while CPU
faults and nonzero exits are styled as errors.

## Examples

Stop at line 20 and look at the state:

```
(debugger) break 20
(debugger) run
(debugger) info registers
(debugger) info registers rax
(debugger) info registers eflags
```

Walk the program one instruction at a time:

```
(debugger) stepi
(debugger) si
(debugger) info registers rip
```

See registers in hexadecimal, then go back:

```
(debugger) radix hex
(debugger) info registers
(debugger) radix dec
```

Look at the top of the stack or a label:

```
(debugger) x/4gx $rsp         4 eight-byte values, in hex
(debugger) x/8bx $rsp         8 single bytes, in hex
(debugger) x/2dw $rsp         2 four-byte values, signed decimal
(debugger) x/gx 0x7ffe0000    one eight-byte value at a fixed address
(debugger) x/4bx msg          4 bytes at the address of label `msg`
```

Manage breakpoints:

```
(debugger) break 12
(debugger) break 30
(debugger) info breakpoints
(debugger) delete 12
(debugger) continue
```

Partial commands:

```
(debugger) inf re rax         info registers rax
(debugger) br 12              break 12
(debugger) cont               continue
(debugger) ra hex             radix hex
```

TUI layout and theme commands:

```
>>> nh                        hide Commands panel
>>> h                         show Commands panel
>>> st                        toggle Stack panel
>>> nst                       hide Stack panel
>>> theme light               switch to light mode
>>> theme mono                switch to monochrome chrome
>>> theme default             return to the default color style
```

## Differences from GDB

| GDB | This debugger |
| --- | --- |
| `stepi` / `si` | `step instruction`, with `stepi`, `si` and `s` as aliases |
| `set output-radix 16` | `radix 16` |
| `run` restarts the program | `run` behaves like `continue` |
| An empty line repeats the last command | Empty lines are ignored |
| `info registers` shows `rip` as an address | `rip` is an instruction index (1-based for display) |
| `info registers eflags` decodes flags, like `[ ZF PF ]` | `eflags` is shown as a number; the TUI adds a compact `FLAGS` line (`O S Z P C`) below it |
| `x/s`, `x/i`, `x/c`, `x/o`, `x/t` | Only formats `x`, `d`, `u` |
| Unit letters `b h w g` | Same |
| Breakpoints by function, symbol or `*address` | Breakpoints by line number only |

## Notes and limitations

* **`rip` is an instruction index, not a memory address.** Internally it is 0-based; the debugger displays it **1-based** so it matches displayed program line numbers. Breakpoints are compared against it, so `break N` stops at displayed line `N`. Label lines count as lines, so the first line shown can be the `_start:` label. Stepping past it is a no-op. When the original source is attached, displayed line numbers are the compacted source numbers, not physical file lines.
* **Attached source is compacted for display.** `attach_source()` strips inline comments, removes blank and comment-only lines, keeps labels/directives/`#define` lines, and renumbers the result from 1; instruction mappings, breakpoints, and stop messages are updated to those displayed numbers. Comment stripping matches the parser (`Storage.strip_comment`): `;` starts a comment outside single- or double-quoted strings, backslash escapes are not interpreted when scanning for quotes, and `#` is not treated as a comment marker (so `#define` lines and any other `#` text are preserved). If source attachment or mapping fails, the debugger shows the parsed program lines instead.
* **Registers in addresses are read as numbers.** `x/4gx $rsp` works in any radix, because the address lookup always uses base 10 internally.
* **Radix only affects registers.** Use `x/` format letters to choose how memory is shown.
* **Unreadable memory is reported, not fatal.** Only `MemoryError` from the memory model is turned into a "Cannot access memory" message. Any other exception from it is a bug and propagates.
* **Program output is captured via `Syscall.on_write`.** During `step()` and `run_chunk()`, the debugger attaches an optional `on_write` callback to `Control_Unit.syscall` (and wraps `sys.stdout`) to capture `fd 1` (`stdout`) and `fd 2` (`stderr`) separately as cross-platform text buffers without altering normal execution or OS file descriptors. Real file descriptors (`fd >= 3` from `open()`) continue to call the compiled C library directly.
* **CPU exits are caught and turned into stops.** The control unit raises `CPUExit` on some errors, such as a bad instruction or a missing exit (and `SystemExit` from the guest exit syscall). The debugger reports these as a stop (`Program exited with code N`) and carries on without exiting the process.
* **`quit` does not exit the process.** It ends `repl()` or sets `CommandResult.quit`. The caller decides what happens next.
* **Errors never end the session.** Only `quit` and Ctrl-D do. Ctrl-C at the prompt prints a reminder instead of quitting.

## Using it from code

Everything except `read_command` and `repl` is free of `print`, `input` and `sys.exit`, so a GUI or TUI can use it safely. A test enforces this.

### Layers

| Layer | Methods | Returns |
| --- | --- | --- |
| Parsing | `parse(line)` | A validated `ExecutionCommand`. No I/O. Raises `InvalidCommandError` for bad input |
| Executing | `execute(ec)`, `submit(line)` | A `CommandResult`. Never raises for user errors. `submit` also parses, and returns an empty result for a blank line |
| Running | `step()`, `run_chunk(n)`, `continue_execution()` | A `Stop`. `run_chunk` returns `None` if `n` instructions ran and the program is still going |
| Fetching | `read_registers(reg, num_rep)`, `examine_memory(addr, count, unit, fmt)`, `resolve_address(ec)` | Dicts of values |
| Breakpoints | `add_breakpoint(line)`, `remove_breakpoint(line)`, `breakpoint_lines()` | `bool`, `bool`, `list[int]` (1-based) |
| Source | `source_lines()`, `current_line()`, `program_lines()` | `SourceLine` objects, or display strings |
| Settings | `set_radix(base=None)` | The base in effect (queries it when `base` is `None`) |
| Output | `take_output()`, `take_error_output()` | Captured `stdout` or `stderr` text since the last call, then cleared |
| Console | `read_command()`, `repl()` | The only methods that use the terminal |

### Result types

* **`CommandResult`:** `lines` holds the text to show, `ok` is `False` when the command was rejected, `output` is captured program text, and `quit` is set by `quit`. The other fields carry the same information as data so panels need no text parsing: `stop`, `registers`, `memory` (with `memory_unit` and `memory_fmt`), `breakpoints` and `radix`. `text` joins `lines`.
* **`Stop`:** `reason` is a `StopReason` (`STEPPED`, `BREAKPOINT`, `FINISHED`, `EXITED`, `FAULT`), plus `line` (1-based, the next line to run) and, for exits and faults, `exit_code`, `exit_name` and `message`.
* **`SourceLine`:** `number` (1-based), `text`, `is_current` and `has_breakpoint`.

### Staying responsive

`run` and `continue` block until the program stops, so `execute` blocks on them too. A front end that must stay responsive should run the program in chunks instead:

```python
stop = None
while stop is None:
    stop = debugger.run_chunk(1000)
    await asyncio.sleep(0)  # let the UI breathe
result = debugger.stop_result(Command.CONTINUE, stop)  # lines + captured output
```

Because chunks run on the event loop, the front end can also stop between them, and nothing reads the simulator's state from another thread.

After each command, refresh the panels from `read_registers()`, `source_lines()` and `breakpoint_lines()`, and close when `result.quit` is set.

## Testing

Core debugger tests are in `tests/parser/test_debugger.py`, and the Textual CLI's chunked-execution behavior is tested in `tests/test_debug_cli_chunked_run.py`. They run with `pytest`; the debugger tests use small fakes of the control unit, register file and memory, so they don't need the compiled C library.

Two settings at the top of the test file may need adjusting:

* `DEBUGGER_MODULE` is the import path of the debugger.
* `UNMAPPED_ERROR` is the exception the fake memory raises for an unmapped address. It is `MemoryError`, matching what `Data_Memory.read_bytes` raises.

`TestRealRegisterPattern` runs against the project's real `REGISTER_PATTERN`, so a failure there means the parser rejects a register name the register file supports.

`tests/bridge/test_syscall.py` tests `Syscall.write()` directly; because its fixture constructs `Syscall` via `__new__`, `Syscall.write()` guards `on_write` with `getattr(self, "on_write", None)`.

## Where to learn more

Project documentation:

* [Assembly language specification](assembly_specs.md) — registers, flags, memory, instruction conditions, and exit codes referenced by debugger output.
* [Architecture](architecture.md) — how `Segment_Mapper`, `Control_Unit`, functional units, and bridges work together.
* [CLI reference](cli.md) — launching the debugger with `-d` and forwarding guest arguments after `--`.
* [Python API reference](api.md) — running a program directly through `Interpreter` without the UI.

Since the command syntax follows GDB, its documentation is the best reference for anything not covered here.

* **GDB documentation home:** <https://sourceware.org/gdb/documentation/>
* **GDB User Manual (current):** <https://sourceware.org/gdb/current/onlinedocs/gdb/>
* **Breakpoints:** <https://sourceware.org/gdb/current/onlinedocs/gdb/Set-Breaks.html>
* **Continuing and stepping:** <https://sourceware.org/gdb/current/onlinedocs/gdb/Continuing-and-Stepping.html>
* **Examining memory (`x`):** <https://sourceware.org/gdb/current/onlinedocs/gdb/Memory.html>
* **Registers:** <https://sourceware.org/gdb/current/onlinedocs/gdb/Registers.html>
* **Output formats and radix:** <https://sourceware.org/gdb/current/onlinedocs/gdb/Output-Formats.html> and <https://sourceware.org/gdb/current/onlinedocs/gdb/Numbers.html>

If GDB is installed locally, `help COMMAND` inside it (for example `help x`) and `info gdb` in a terminal show the same material offline.
