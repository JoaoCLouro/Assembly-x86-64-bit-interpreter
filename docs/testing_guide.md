# Testing Guide

The project has a Python test suite for the parser, functional units, native
bridges, storage helpers, public API, CLI runner, debugger, and end-to-end
assembly programs, plus a separate legacy C test suite for the raw native
modules.

## Quick commands

```bash
# Build the native extensions and install dev tools
uv sync --dev

# Run the full Python suite
uv run pytest

# Focused Python suites
uv run pytest tests/parser/ -v
uv run pytest tests/bridge/ -v
uv run pytest tests/FUs/ -v
uv run pytest tests/integration/ -v
uv run pytest tests/storage_tests/ -v
uv run pytest tests/test_runner.py -v

# Stop at the first failure
uv run pytest -x -v

# Optional legacy native build and pure C tests
make test
```

`uv sync` / `pip install -e .` builds the four Python C extensions
(`libmmu`, `libregisters`, `liboperations`, and `libsyscall`) automatically
through `setuptools`, so a manual `make` is **not** required before `pytest`.
The bridge and integration tests exercise the real extensions.

`make test` is the separate legacy C path: it builds `liboperations.so`,
`libmmu.so`, `libreg.so`, and `libscl.so` under `interpreter/_src/lib/`, then
compiles and runs the C programs in `tests/execution_tests/` from
`tests/bin/`. `make clean` deletes `build/*`, everything in
`interpreter/_src/lib/` (including the setuptools-built Python extensions),
and `tests/bin/*`; run `uv sync --reinstall` or `pip install -e .` afterward
to restore the Python extensions.

## Test layout

| Location | What it covers |
| :--- | :--- |
| `tests/test_runner.py` | CLI exit-status propagation for runtime/guest failures and success |
| `tests/test_runner_debug_source.py` | Debug mode attaches original source for the TUI (which then compacts comments/blank lines) |
| `tests/test_runner_export_state.py` | CLI JSON export success and `OSError` handling |
| `tests/test_runner_invalid_path.py` | Missing supplied path exits instead of prompting |
| `tests/test_runner_extension_validation.py` | `.asm` extension validation for supplied, case-insensitive, and prompted paths |
| `tests/test_interpreter_api_args.py` | `Interpreter(..., args=...)` never prompts |
| `tests/test_interpreter_api_state.py` | Supported/unsupported state bases and `to_json` validation |
| `tests/test_debug_cli_chunked_run.py` | Chunked `DebugCLI` runs until a stop and reports progress |
| `tests/test_debug_cli_output_and_theme.py` | `DebugCLI` stdout/stderr routing, stop styling, theme/monochrome commands |
| `tests/parser/test_segment_mapper.py` | Section layouts, declarations, constants (`equ`/`#define`/`$-label`), tokenization, labels, memory writes, stack/address validation |
| `tests/parser/test_instruction_parsing.py` | Register/memory/number/label recognition, operand shapes, size prefixes, register widths |
| `tests/parser/test_control_unit.py` | Fetch/decode/dispatch, functional-unit routing, stepping, `run()`, error mapping, state printing |
| `tests/parser/test_stack.py` | Initial stack boundaries, alignment, argument pushing, orchestration |
| `tests/parser/test_debugger.py` | Command parsing/resolution, execution commands, breakpoints, register/memory examination, source walking |
| `tests/FUs/test_alu.py` | `ALU` construction, operand-info loading, opcode lookup, `dispatch()` invocation, cleanup |
| `tests/FUs/test_data_path.py` | `Data_Path` validation and execution of `mov`/`lea`/stack/control-flow instructions |
| `tests/FUs/test_fpu.py` | `FPU` stub construction, operand loading, opcode offset, cleanup |
| `tests/bridge/test_bridge.py` | Sub-register round trips, bounds, flags, memory/stack boundary corner cases using fakes and real native helpers |
| `tests/bridge/test_registers.py` | Library loading, register resolution, range checks, signed conversion, flag methods |
| `tests/bridge/test_data_manager.py` | Page-table wrapper, exact-length byte I/O, large buffers, stack push/pop overflow and underflow |
| `tests/bridge/test_syscall.py` | Syscall dispatch, exit status, read/write/open/close/getrandom behavior, host-buffer padding, path reading |
| `tests/bridge/test_syscall_open_policy.py` | `open_root` sandbox: relative/absolute paths, traversal, symlink escapes, empty paths, defaults |
| `tests/storage_tests/test_storage.py` | Comment stripping, cache JSON save/load, cleanup behavior, error exits |
| `tests/storage_tests/test_cache_location.py` | Per-process cache outside the package tree, exists/writable, isolation |
| `tests/integration/` | End-to-end `.asm` → public `Interpreter` API runs in isolated subprocesses |
| `tests/asm_files/` | Assembly fixtures used by integration tests and manual runs |
| `tests/execution_tests/` | Pure C tests for memory, registers, operations dispatch/ALU, and syscalls |
| `tests/bin/` | Generated C test executables (not source) |

Some unit tests use fakes/mocks (for example the debugger tests and parts of
the bridge tests) so they can test Python logic independently of native
resources. Others load the real extensions and verify the Python ↔ C
contract.

## Integration test harness

`tests/integration/conftest.py` provides the `run_asm` fixture. Each test
passes a filename from `tests/asm_files/`, and the fixture launches
`tests/integration/_runner.py` in a fresh subprocess.

The runner script:

1. Constructs `Interpreter(file_name=asm_path, args=[])`.
2. Calls `run()` and captures the return value.
3. Calls `get_state("all", 10)`.
4. Writes `__EXIT_CODE__<n>` and `__STATE__<json>` markers to stdout after any
   guest program output.

`AsmResult` parses those markers into `program_output`, `exit_code`, `state`,
and `registers` (an assertion-friendly alias for `state`). Tests typically
assert register/memory results and that the guest exited cleanly.

The conftest works in both layouts:

* **Source checkout:** finds `pyproject.toml`, adds the project root to
  `sys.path` and `PYTHONPATH`, and runs with the checkout as cwd.
* **Installed wheel test** (used by `cibuildwheel`): no `pyproject.toml` is
  present above `tests/`, so the installed package is used unchanged.

Integration fixture mapping:

| Fixture | Integration test |
| :--- | :--- |
| `alu_basic.asm` | `test_alu_basic.py` |
| `loop_sum.asm` | `test_loop_sum.py` |
| `sections_state.asm` | `test_sections_state.py` |
| `stack_call.asm` | `test_stack_call.py` |
| `syscall_write.asm` | `test_syscall_write.py` |
| `comment_parsing.asm` | `test_comment_parsing.py` |

Other `.asm` files in `tests/asm_files/` are used by unit tests or manual
checks (for example `flags_setting.asm`, `mul_div_shifts.asm`,
`negative_immediates.asm`, and `syscall_exit.asm`).

## C tests

The pure C tests are standalone executables built by the `Makefile`:

* `tests/execution_tests/test_memory.c` — paging, page creation, reads/writes.
* `tests/execution_tests/test_registers.c` — register creation/aliases,
  writes, signedness, flags, trap flag.
* `tests/execution_tests/test_operations.c` — `Info` setup, ALU dispatch,
  arithmetic/logical results, flag effects, error returns.
* `tests/execution_tests/test_syscall.c` — host read/write/file lifecycle,
  close protections, invalid descriptors, getrandom.

Each program prints a per-check summary and returns nonzero on failure.
`make test` builds everything and stops on the first failing binary.

## CI pipeline

`.github/workflows/ci-pre-commit.yml` runs on pull requests and pushes to
`main`/`master`:

* **Pre-commit** on Ubuntu with Python 3.11, using `.pre-commit-config.yaml`.
  Hooks cover trailing whitespace, end-of-file newlines, YAML syntax,
  private-key detection, merge-conflict markers, large files, Ruff
  lint/format, and a local `uv run pytest --testmon` hook.
* **Quality** on Ubuntu with Python 3.11: `uv sync --frozen --dev`,
  `uv run ruff check --fix .`, and `uv run ruff format --check .`.
* **Test Suite** matrix: Ubuntu, macOS, and Windows × Python 3.11 and 3.12.
  Each job runs `uv sync --frozen --dev`, then `uv run pytest`. Ubuntu/Python
  3.11 additionally runs `uv run pytest --cov=. --cov-report=xml` and uploads
  `coverage.xml`.
* Every test job finishes with a CLI smoke test: `uv run interpreter --help`.

The release workflow (`.github/workflows/release.yml`) builds an sdist on
Ubuntu and `cibuildwheel` wheels on Linux, macOS, and Windows. Its
`CIBW_BUILD` list currently names `cp310-*` through `cp313-*`, while the
package metadata requires Python 3.11+. Wheel tests run the copied `tests/`
tree with `pytest --import-mode=importlib tests` followed by
`interpreter --help`. Tagged `v*` pushes publish the artifacts as a GitHub
Release.

## Adding tests for a change

Add coverage at the layer where the behavior lives:

* **C engine** → `tests/execution_tests/` for raw behavior, plus
  `tests/bridge/` or `tests/FUs/` if the Python binding changes.
* **Python parsing/validation** → `tests/parser/`.
* **Functional-unit dispatch/data path** → `tests/FUs/`.
* **Native bridge wrappers** → `tests/bridge/`.
* **Storage or cache behavior** → `tests/storage_tests/`.
* **Public API/CLI/debug CLI** → root `tests/test_*.py`.
* **Full instruction or program behavior** → add an `.asm` fixture in
  `tests/asm_files/` and a subprocess integration test in `tests/integration/`.

For an ALU instruction change, remember that `INSTRUCTIONS["alu"]` in
`interpreter/_src/parsing/patter_matching_helpers.py` is ordered by ordinal;
`ALU` uses that order as opcode indices, and `operations.c`'s `Opcode` enum
and dispatch table must match it. For a data-path instruction, keep
`INSTRUCTIONS["data_path"]` and `Data_Path`'s dispatch/validation order in
sync. See [Contributing](contributing.md#extending-the-interpreter) for the
full extension checklist.

## Troubleshooting

* **`Compiled C extension '...' not found`** — the native extensions are not
  built for the active environment. Run `uv sync --reinstall` (or
  `pip install -e .`). Do not rely on `make` alone; it creates `libreg.so` and
  `libscl.so`, while Python normally resolves `libregisters` and
  `libsyscall`.
* **Integration test says no state was captured** — inspect `stderr` in the
  assertion message; the subprocess likely crashed or failed during loading.
* **Cache/location surprises** — `CACHE_DIR` is a fresh per-process temporary
  directory removed at exit; see [Storage](storage.md).
* **Debugger tests** — `tests/parser/test_debugger.py` uses fakes and does
  not need native libraries; its module/exception settings are documented in
  [Debugger](debugger.md#testing).
