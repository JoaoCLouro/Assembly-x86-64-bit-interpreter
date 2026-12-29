# Assembly x86-64 Interpreter

A Python + C interpreter for a practical subset of 64-bit x86 assembly written
in Intel syntax. It maps an `.asm` source file into simulated memory, executes
instructions one at a time, supports Linux x86-64-style syscalls, and exposes
both a command-line runner and a scripting API with inspectable machine state.

Python handles parsing, validation, control flow, the data path, and the
debugger. Compiled C extensions provide the register file, a lazy 4-level
paged memory model, integer ALU operations, and the host syscall layer.

## Documentation

| Guide | Contents |
| :--- | :--- |
| [Documentation index](docs/README.md) | All guides and suggested reading order |
| [CLI reference](docs/cli.md) | The `interpreter` command, flags, prompts, `--` arguments, state export |
| [Python API reference](docs/api.md) | Public `Interpreter` class, `ExitCode`, state snapshots, JSON export |
| [Assembly language specification](docs/assembly_specs.md) | Sections, directive syntax, labels, constants, instructions, syscalls, exit codes |
| [Architecture](docs/architecture.md) | How parsing, execution, functional units, bridges, C state, and storage fit together |
| [Debugger](docs/debugger.md) | Textual TUI, core debugger commands, and programmatic debugger API |
| [C engine](docs/c_engine.md) | C headers, structs, functions, paging, registers, operations, syscalls, builds |
| [Python ↔ C bridges](docs/integration.md) | Bridge classes for registers, memory, and syscalls |
| [Storage](docs/storage.md) | JSON storage helpers and the per-process cache |
| [Testing guide](docs/testing_guide.md) | Test layout, commands, fixtures, and CI matrix |
| [Contributing](docs/contributing.md) | Development setup, checks, and extension workflow |

## Features

* **Intel-syntax subset** with `.text`, `.data`, `.rodata`, and `.bss`
  sections, labels, `equ`/`#define` constants, and `times`/`db`–`dq`
  declarations.
* **64-bit register model** with 32-, 16-, and 8-bit aliases (including
  `sil`/`dil`/`bpl`/`spl` and `ah`/`bh`/`ch`/`dh`), plus `ZF`, `CF`, `SF`,
  `OF`, `PF`, and `TF` flags.
* **Paged simulated memory** backed by 4 KB pages and a 4-level page table,
  with read-only protection for the low `.rodata`/`.text` region and an
  explicit stack limit.
* **Integer ALU operations**, stack and data movement, subroutines, and
  conditional/unconditional jumps. FPU instructions are not implemented yet.
* **Syscalls** following Linux x86-64 numbering for `read`, `write`, `open`,
  `close`, `exit`, and `getrandom`, with a host syscall layer that is isolated
  from simulated memory.
* **Two front ends**: a rich Textual TUI debugger (`-d`) with light/dark and
  monochrome modes and a compacted comment-free source view, and a
  programmatic `Interpreter` class, plus a plain GDB-style terminal debugger.
* **State inspection and export** in decimal, binary, octal, or hexadecimal,
  including JSON output.

## Requirements

* **Python 3.11 or newer** (`requires-python = ">=3.11"`).
* **A C compiler toolchain** when installing from source or building locally:
  * Linux: `gcc` or `clang` (for example `build-essential` on Debian/Ubuntu
    or `base-devel` on Arch)
  * macOS: Xcode Command Line Tools (`xcode-select --install`)
  * Windows: Microsoft C++ Build Tools (MSVC)
* The runtime dependency `textual>=8.2.8` is installed automatically.
* Optional but recommended for development: [`uv`](https://docs.astral.sh/uv/).

Release wheels bundle the compiled C extensions and do not require a compiler.

## Installation

### From a release wheel

Pre-built wheels are published on the
[GitHub Releases](https://github.com/JoaoCLouro/Assembly-x86-64-bit-interpreter/releases)
page for Linux x86-64, macOS `universal2` (Intel and Apple Silicon), and
Windows x64, for CPython 3.11–3.13 (the release workflow's `CIBW_BUILD`
configuration currently lists `cp310-*` through `cp313-*`, while package
metadata requires Python 3.11+).

Download the wheel matching your OS, architecture, and Python version, then
install it with your package manager. For example, with `uv`:

```bash
# Standalone CLI tool (recommended for running programs)
uv tool install ./assembly_interpreter-<version>-cp3XX-cp3XX-<platform>.whl

# Or install into a virtual environment
uv pip install ./assembly_interpreter-<version>-cp3XX-cp3XX-<platform>.whl
```

With `pip`:

```bash
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install ./assembly_interpreter-<version>-cp3XX-cp3XX-<platform>.whl
```

Verify the CLI and native extensions:

```bash
interpreter --help
```

### From source

```bash
git clone https://github.com/JoaoCLouro/Assembly-x86-64-bit-interpreter.git
cd Assembly-x86-64-bit-interpreter

# Project-local environment (recommended)
uv sync

# Or editable install with pip
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[test]"
```

`uv sync` and `pip install -e .` compile the four native Python C extensions
(`libmmu`, `libregisters`, `liboperations`, and `libsyscall`) automatically.
No manual `make` step is required for normal Python use; see the
[Contributing guide](docs/contributing.md) for the separate Makefile targets
used for legacy shared libraries and pure C tests.

To install the CLI globally from a checkout with `uv`:

```bash
uv tool install .
```

## Quick start

Create `hello.asm`:

```asm
section .data
    msg: db "Hello from the interpreter!", 0x0a
    msg_len equ $-msg

section .text
    global _start

_start:
    mov rax, 1          ; SYS_write
    mov rdi, 1          ; stdout
    mov rsi, msg        ; buffer address
    mov rdx, msg_len    ; byte count
    syscall

    mov rax, 60         ; SYS_exit
    xor rdi, rdi        ; status 0
    syscall
```

Run it without prompts and suppress the state printout:

```bash
interpreter hello.asm -s -q
```

`-s` forces debugging off and skips the interactive argument prompt. Without
either `-d` or `-s`, the runner asks whether to start the debugger and, unless
`--` was used, asks for guest arguments interactively.

Open the debugger UI:

```bash
interpreter hello.asm -d
```

Export the final state to JSON in hexadecimal:

```bash
interpreter hello.asm -s -r 16 -o hello-state.json
```

### CLI at a glance

```text
interpreter [<path-to-assembly-file>] [flags] [-- program-args...]
```

| Flag | Effect |
| :--- | :--- |
| `-d` | Force debugging mode on and skip the debug prompt |
| `-s` | Force debugging off and skip the argument prompt |
| `-q`, `--quiet` | Suppress the final state printout |
| `-r`, `--num-rep <base>` | State base: `2`, `8`, `10` (default), or `16` |
| `-o`, `--output <path>` | Export the final state as JSON to `<path>` |
| `-h`, `--help` | Show help and exit |
| `--` | End interpreter flags; forward all remaining tokens verbatim as guest `argv` |

The assembly file must be the first positional argument. A path supplied on
the command line must exist and end in lowercase `.asm`; any other supplied
path is rejected with exit code `2`. If the path is omitted entirely, the
runner prompts for an existing file without checking the extension. See the
[CLI reference](docs/cli.md) for prompts, combined short flags, error
handling, and exact output behavior.

## Python API

The top-level package exports `Interpreter` (an alias of `Interpreter_x86`)
and `ExitCode`:

```python
from interpreter import ExitCode, Interpreter

sim = Interpreter("hello.asm", args=[])
exit_code = sim.run()

if exit_code == ExitCode.SUCCESS:
    print(sim.get_state("registers", numerical_representation=16))
    sim.to_json("final_state.json", numerical_representation=10)
else:
    print(f"Execution ended with {exit_code}")

final_state = sim.exit()
```

Both `file_name` and `args` are required positional arguments. Passing `[]`
or `None` for `args` means the program receives no arguments and never
prompts. The constructor loads and maps the program but does not execute it;
call `.run()` separately. See the [Python API reference](docs/api.md) for the
full state shape, formatting rules, error behavior, and resource cleanup.

## Supported assembly

The authoritative instruction set is defined in `INSTRUCTIONS` in
`interpreter/_src/parsing/patter_matching_helpers.py`.

* **Data movement and stack:** `mov`, `lea`, `push`, `pop`
* **Control flow:** `call`, `ret`, `jmp`
* **Conditional jumps:** `je`/`jz`, `jne`/`jnz`, `jb`/`jc`/`jnae`,
  `jnb`/`jnc`/`jae`, `ja`/`jnbe`, `jbe`/`jna`, `jl`/`jnge`,
  `jge`/`jnl`, `jg`/`jnle`, `jle`/`jng`, `js`, `jns`, `jo`, `jno`,
  `jp`/`jpe`, `jnp`/`jpo`
* **ALU:** `cmp`, `add`, `adc`, `sub`, `sbb`, `inc`, `dec`, `and`, `or`,
  `xor`, `not`, `neg`, `xchg`, `mul`, `imul`, `div`, `idiv`, `shl`, `sal`,
  `shr`, `sar`, `rol`, `ror`, `rcl`, `rcr`
* **System calls:** `syscall` — supports `read` (0), `write` (1), `open` (2),
  `close` (3), `exit` (60), and `getrandom` (318)

`mul`, `imul`, `div`, and `idiv` support only the single-operand form (for
example `mul rbx`). FPU instructions and the FPU register file are not wired
up yet. The [assembly specification](docs/assembly_specs.md) documents
section declarations, constants, `times`, memory addressing, operand sizing,
each instruction's conditions, syscall semantics, and all exit codes.

## Architecture overview

A program passes through two phases:

1. **Mapping (`segment_mapper.py`)** reads the source from storage, strips
   comments, tokenizes lines, validates sections and declarations, resolves
   labels and constants, writes `dd`-style data into simulated memory, and
   builds the initial stack (`argc`/`argv`).
2. **Execution (`control_unit.py`)** walks the tokenized lines from the
   `_start` entry point. Each instruction is decoded by
   `instruction_parser.py`, validated, and dispatched to a functional unit:
   * `functional_units/alu.py` passes ALU operands to the C `liboperations`
     extension through `ctypes`.
   * `functional_units/data_path.py` handles `mov`, `lea`, stack operations,
     calls, returns, and jumps mostly through the Python bridges.
   * `functional_units/fpu.py` exists as a stub with no instructions.
   * `cpu` dispatch invokes `bridges/syscall.py`, which translates simulated
     addresses to host byte buffers and calls the C `libsyscall` extension.

`.text` is not assembled into machine-code bytes. Instructions stay as
tokenized lines, and `.text` labels map to line indices. `.data`, `.rodata`,
and `.bss` are mapped into a C paged memory table through
`bridges/data_memory.py`; registers and flags live in C through
`bridges/register_manager.py`.

See [Architecture](docs/architecture.md) for the detailed pipeline and
address layout, and [C engine](docs/c_engine.md) and
[Python ↔ C bridges](docs/integration.md) for the native interfaces.

## Project layout

```text
interpreter/
├── __init__.py              # Public exports: Interpreter (alias of Interpreter_x86), ExitCode
├── exit_codes.py            # ExitCode IntEnum and string names
├── interpreter.py           # Interpreter_x86 public class
├── runner.py                # CLI entry point: main()
├── _paths.py                # Package/project roots, per-process cache, native library paths
└── _src/
    ├── bridges/             # ctypes wrappers: register_manager, data_memory, syscall
    ├── clis/                # Textual debugger UI (debug.py, debug.tcss)
    ├── execution/           # C headers and sources
    │   ├── include/         # memory_eng.h, registers.h, operations.h, syscall.h
    │   └── src/             # memory_eng.c, registers.c, operations.c, syscall.c
    ├── functional_units/    # ALU, data path, FPU stub, shared ctypes structs
    ├── helpers/             # Storage and shared type aliases
    ├── lib/                 # Built native extensions (generated)
    └── parsing/             # Segment mapper, instruction parser, control unit, debugger
tests/
├── asm_files/               # Assembly fixtures for integration tests
├── bridge/                  # ctypes bridge tests
├── execution_tests/         # Pure C tests
├── FUs/                     # Functional-unit tests
├── integration/             # End-to-end subprocess tests
├── parser/                  # Parser, control unit, segment mapper, debugger, stack tests
├── storage_tests/           # Storage/cache tests
└── test_*.py                # Runner, public API, and debug CLI tests
docs/                        # Documentation
Makefile                     # Legacy shared-library and C-test targets
pyproject.toml               # Packaging, dependencies, and extension build definitions
```

## Development and testing

```bash
uv sync --dev
uv run pre-commit run --all-files
uv run ruff check .
uv run ruff format --check .
uv run pytest
make test          # optional: build legacy Linux shared libraries and run pure C tests
```

The CI workflow runs pre-commit on Python 3.11, Ruff lint/format checks, a
pytest matrix across Ubuntu, macOS, and Windows with Python 3.11 and 3.12,
coverage on Ubuntu/Python 3.11, and an `interpreter --help` smoke test.
Release builds produce an sdist and `cibuildwheel` wheels. See the
[Testing guide](docs/testing_guide.md) for
details and the [Contributing guide](docs/contributing.md) for the development
workflow and how to add instructions or engine features.

## Roadmap

* Implement FPU operations and wire them into the parser and register file.
* Extend syscall coverage and error detail.
* Continue expanding validation, tests, and documentation.

## Contributors

* João Carrilho Louro
