# Documentation

This directory contains the user and developer documentation for the Assembly
x86-64 Interpreter. The project is a Python/C hybrid: Python handles parsing,
control flow, and the data path, while compiled C modules provide the register
file, paged memory, integer ALU operations, and the host syscall layer.

## Guides

| Document | What it covers |
| :--- | :--- |
| [CLI reference](cli.md) | Running `interpreter`, every flag, prompts, `--` program arguments, state printing/export, and process exit status |
| [Python API reference](api.md) | The public `Interpreter` class, `ExitCode`, state inspection, JSON export, resource cleanup, and examples |
| [Assembly language specification](assembly_specs.md) | Supported Intel-syntax x86-64 subset, sections, directives, constants, registers, memory, instructions, syscalls, and exit codes |
| [Architecture](architecture.md) | How parsing, control flow, functional units, bridges, C state, and storage fit together |
| [Debugger](debugger.md) | The GDB-style debugger, command reference, Textual TUI, and programmatic debugger API |
| [C engine](c_engine.md) | C headers, data structures, functions, paging, registers, operations, syscalls, and build systems |
| [Python ↔ C bridges](integration.md) | `Registers_Interface`, `Data_Memory`, and `Syscall` bridge classes and their error behavior |
| [Storage](storage.md) | `Storage` JSON helpers, source vs. cache roots, per-process cache isolation, and cleanup |
| [Testing guide](testing_guide.md) | Test layout, pytest and C test commands, fixtures, CI matrix, and release checks |
| [Contributing](contributing.md) | Development setup, pre-commit/ruff workflow, tests, and how to add instructions or engine features |

## Quick navigation

* New to the project? Start with the root [README](../README.md), then read the
  [CLI reference](cli.md) and [assembly language specification](assembly_specs.md).
* Embedding the interpreter in Python? See the [Python API reference](api.md).
* Working on the C or parsing internals? Read [Architecture](architecture.md),
  [C engine](c_engine.md), [Bridges](integration.md), and
  [Testing guide](testing_guide.md).
* Making a change? Follow [Contributing](contributing.md).
