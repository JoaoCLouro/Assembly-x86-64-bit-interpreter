# Command-Line Interface

The package installs the `interpreter` command:

```toml
[project.scripts]
interpreter = "interpreter.runner:main"
```

You can run it through an installed tool or an activated environment, through
`uv run` inside a checkout, or as a module:

```bash
interpreter program.asm
uv run interpreter program.asm
python -m interpreter.runner program.asm
```

> The embedded help text in `interpreter/runner.py` still shows legacy
> `python main.py` examples for historical reasons. The actual installed
> entry point is `interpreter`; see [Programmatic Python API](api.md) if you
> prefer to embed the interpreter instead of using the CLI.

## Synopsis

```text
interpreter [<path-to-assembly-file>] [flags] [-- program-args...]
```

* The assembly file must be the **first positional argument**. A path
  supplied on the command line must exist and end in `.asm` (ignoring case);
  otherwise the runner prints an error to stderr and exits with code `2`. If
  the path is omitted entirely (`interpreter` with no arguments), the runner
  prompts repeatedly until an existing `.asm` file is supplied; missing files
  and other extensions are rejected and re-prompt.
* Flags come after the file path and before the first `--`.
* The first `--` ends interpreter option parsing. Every token after it is
  forwarded **verbatim** to the simulated program as `argv`, including
  tokens that look like interpreter flags and any later `--` tokens.
* `-h` / `--help` is checked before the first `--` and exits immediately
  without loading a program. It is the only flag accepted without a file
  path.

```bash
interpreter --help
interpreter program.asm
interpreter program.asm -d -- arg1 arg2
interpreter program.asm -s -r 16 -o state.json
interpreter program.asm -q -o state.json
interpreter program.asm -s -- -d --help -- arg-after-dd
```

## Flags

| Flag | Effect |
| :--- | :--- |
| `-d` | Force debugging mode **on** and skip the interactive debug prompt. Launches the Textual debugger (`DebugCLI`). |
| `-s` | Strict mode: force debugging **off** and skip the interactive `argv` prompt when no arguments were supplied after `--`. |
| `-q`, `--quiet` | Suppress the `CPU State Code` / `Final State` printout. State export with `-o` still works. |
| `-r`, `--num-rep <base>` | Base for the final state printout and JSON export: `2`, `8`, `10` (default), or `16`. Also accepts `--num-rep=<base>`. |
| `-o`, `--output <path>` | Export the final state as JSON to the exact file path `<path>` (its parent directory must already exist). Also accepts `--output=<path>`. |
| `-h`, `--help` | Print usage help and exit immediately. |
| `--` | End interpreter flag parsing. All remaining tokens are forwarded as guest `argv`. |

Short boolean flags can be combined: `-ds`, `-sq`, and `-dq` are equivalent
to passing the flags separately. `-d` wins over `-s` for debug mode, though
`-s` still suppresses the prompt for guest arguments.

### Option-value error handling

* A missing or unsupported value for `-r` / `--num-rep` prints a warning and
  falls back to base `10`.
* A missing value for `-o` / `--output` prints a message and skips the
  export.
* Unknown options and unexpected positional arguments before `--` are
  errors: a message is written to stderr and the process exits with code `2`.
* A missing or nonexistent supplied assembly path exits with code `2`. A
  non-option first argument that does not exist is reported as a missing
  assembly file.
* A supplied existing file whose name does not end in `.asm` (case-insensitive)
  prints `Error: file '<path>' does not have a .asm extension.` to stderr and
  exits with code `2`.

### Interactive prompts

When neither `-d` nor `-s` is given, the runner asks:

```text
Run debugging mode? (yes/no):
```

Only `yes` and `no` are accepted (case-insensitive); anything else asks again.
`-d` forces yes without prompting, and `-s` forces no without prompting.

When no `--` was supplied and `-s` was not supplied, the runner also asks
for the simulated program's arguments:

```text
Enter command-line arguments separated by spaces (or press Enter for none):
```

The input is split on whitespace. An empty answer means no guest arguments.
Supplying `--` skips this prompt; everything after it is used as-is, even if
empty (`program.asm --` passes no arguments and does not prompt).

## Execution flow

1. Parse CLI tokens and validate the first assembly file path, including the
   `.asm` extension check for both supplied and prompted paths.
2. `Storage.clean_cache()` clears intermediate files from the per-process
   cache (see [Storage](storage.md)).
3. `Segment_Mapper` converts, tokenizes, maps, and validates the program.
4. If `loader.exit_status` is not `ExitCode.SUCCESS`, the process exits with
   that status code. This is the parser's detailed error code (for example
   `DATA_FORMAT_ERROR` or `NO_START_LABEL`), not `IRRECOVERABLE_ERROR`.
5. Debug mode attaches the original source text to the debugger (the
   debugger compacts its display by stripping comments and blank lines; see
   [Debugger](debugger.md#textual-tui-debugcli)) and runs `DebugCLI`.
   Non-debug mode runs `Control_Unit.run()` to completion.
6. In non-debug mode, `Control_Unit.get_state("all", num_rep)` is always
   computed (even with `-q`). Unless `-q` is set, the runner prints:

   ```text
   CPU State Code:
    <exit code>
   Final State:
    <state dictionary>
   ```

   `<exit code>` is the `ExitCode` name for internal statuses (for example
   `SUCCESS` or `NO_EXIT_FOUND`) or the plain integer returned by a guest
   `exit` syscall. The state is a flat Python dictionary of memory variables
   and registers/flags rendered in the selected base.
7. If `-o` was given and the run did not end in `ExitCode.IRRECOVERABLE_ERROR`,
   the state is written as JSON. The parent directory is never created; a
   missing parent prints a message and skips the write. Successful writes
   print `State exported to <path>`. Write `OSError`s are caught and reported
   to stderr.
8. Non-debug mode exits the host process with `int(exit_code)`. Guest exit
   statuses are already restricted to the low 8 bits; on POSIX, negative
   internal enum values wrap modulo 256 at the operating-system level.

Debug mode is controlled by the Textual UI; see
[Debugger](debugger.md) for its commands, shortcuts, and layout.
[Python API reference](api.md) documents the full state shape and numerical
formatting rules.

## Example scripts

```asm
section .data
    msg: db "Hello from the interpreter!", 0x0a
    msg_len equ $-msg

section .text
    global _start

_start:
    mov rax, 1          ; write
    mov rdi, 1          ; stdout
    mov rsi, msg        ; buffer
    mov rdx, msg_len    ; length
    syscall

    mov rax, 60         ; exit
    xor rdi, rdi
    syscall
```

Run it normally and export decimal state:

```bash
interpreter hello.asm -s -q -r 10 -o hello-state.json
```

Run it in the debugger with two guest arguments:

```bash
interpreter hello.asm -d -- first second
```

See [Assembly language specification](assembly_specs.md) for syntax,
instructions, syscalls, and exit codes.
