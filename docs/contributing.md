# Contributing and Development

## Prerequisites

* **Python 3.11+** (`requires-python = ">=3.11"` in `pyproject.toml`)
* A C compiler toolchain, because the package builds four native Python C
  extensions through `setuptools`:
  * Linux: `gcc` or `clang` (for example `build-essential` on Debian/Ubuntu
    or `base-devel` on Arch)
  * macOS: Xcode Command Line Tools (`xcode-select --install`)
  * Windows: Microsoft C++ Build Tools (MSVC)
* Recommended: [`uv`](https://docs.astral.sh/uv/) for environment management

The built extensions provide the register file, paged memory, ALU
operations, and host syscall layer. Normal `uv sync` / `pip install -e .`
builds them automatically; a manual `make` is only needed for the legacy
shared-library targets and pure C test binaries.

## Set up a development checkout

```bash
git clone https://github.com/JoaoCLouro/Assembly-x86-64-bit-interpreter.git
cd Assembly-x86-64-bit-interpreter

uv sync --dev
uv run pre-commit install
```

If you are not using `uv`:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[test]"
pip install pre-commit ruff pytest
```

Check that the CLI and native modules load:

```bash
uv run interpreter --help
uv run python -c "import interpreter; print(interpreter.__file__)"
```

## Validation workflow

Run these before opening a pull request:

```bash
# Formatting / linting / general hooks
uv run pre-commit run --all-files
uv run ruff check .
uv run ruff format --check .

# Python test suite
uv run pytest

# Optional: focused suites
uv run pytest tests/parser/ -v
uv run pytest tests/bridge/ -v
uv run pytest tests/integration/ -v
```

`pre-commit` runs general file hygiene hooks (`trailing-whitespace`,
`end-of-file-fixer`, YAML checks, private-key detection, merge-conflict
detection, large-file checks), Ruff lint/format hooks, and a local
`pytest --testmon` hook. See [Testing guide](testing_guide.md) for the full
test layout and CI matrix.

Pure C tests are built and run separately with:

```bash
make test
```

That target compiles `liboperations.so`, `libmmu.so`, `libreg.so`, and
`libscl.so` into `interpreter/_src/lib/`, then compiles and executes the C
test programs from `tests/execution_tests/` into `tests/bin/`. `make clean`
removes `build/*`, everything under `interpreter/_src/lib/`, and
`tests/bin/*`; because that also removes Python extension modules built by
`setuptools`, rebuild them afterwards with `uv sync --reinstall` or
`pip install -e .`.

## Repository layout

```text
interpreter/
├── __init__.py              # Exports Interpreter (alias of Interpreter_x86) and ExitCode
├── exit_codes.py            # ExitCode IntEnum and string names
├── interpreter.py           # Interpreter_x86 public class
├── runner.py                # CLI entry point: main()
├── _paths.py                # Package/project roots, per-process cache, C extension paths
└── _src/
    ├── bridges/             # ctypes wrappers: register_manager, data_memory, syscall
    ├── clis/                # Textual debugger UI (debug.py, debug.tcss)
    ├── execution/           # C headers and sources (memory, registers, operations, syscall)
    ├── functional_units/    # ALU, data path, FPU stub, shared ctypes structs
    ├── helpers/             # Storage and shared type aliases
    ├── lib/                 # Built native extensions (generated)
    └── parsing/             # Instruction parser, segment mapper, control unit, debugger
tests/
├── asm_files/               # Assembly fixtures for integration tests
├── bridge/                  # ctypes bridge unit tests
├── execution_tests/         # Pure C tests
├── FUs/                     # Functional-unit unit tests
├── integration/             # End-to-end subprocess tests
├── parser/                  # Parser, control unit, segment mapper, debugger, stack tests
├── storage_tests/           # Storage/cache tests
└── test_*.py                # Runner/API/debug CLI tests
docs/                        # Documentation (this directory)
Makefile                     # Legacy shared-library and C-test targets
pyproject.toml               # Packaging, dependencies, extension build definitions
```

The instruction table path is spelled `interpreter/_src/parsing/patter_matching_helpers.py`
(note the missing `n` in `patter`); imports rely on that existing name.

## Extending the interpreter

### Adding or changing an instruction

1. **Register it** in `INSTRUCTIONS` in
   `interpreter/_src/parsing/patter_matching_helpers.py` with the correct
   functional-unit group and operand count. This table also defines the
   allowed operand arity and drives validation.
2. **ALU instructions:** add the opcode to `Opcode` in
   `interpreter/_src/execution/include/operations.h`, implement its handler in
   `interpreter/_src/execution/src/operations.c`, and wire it into the
   dispatch table. Keep the C enum order synchronized with the `"alu"` order
   in `INSTRUCTIONS`: `ALU` builds its opcode lookup by ordinal enumeration
   of that dictionary. Check operand sizes, signedness, memory/register
   committing, and RFLAGS updates. Rebuild the extensions after C changes.
3. **Data-path instructions:** update the lookup tuple and validators in
   `interpreter/_src/functional_units/data_path.py`. `Data_Path` dispatches
   by ordinal into its `_execute_data_path_map`, so its order must match
   `INSTRUCTIONS["data_path"]`. Most data-path work uses the Python bridges
   directly (`Registers_Interface`, `Data_Memory`, labels).
4. **Syscalls:** extend `Syscall` in
   `interpreter/_src/bridges/syscall.py` and, if the C layer needs a new host
   operation, add it to `syscall.h` / `syscall.c`. Remember that the C layer
   only sees plain host buffers and real file descriptors; all simulated
   memory conversion belongs in Python.
5. **Tests:** add coverage at the layer where the logic lives:
   * pure C behavior in `tests/execution_tests/`
   * bridge/ctypes behavior in `tests/bridge/`
   * parser/validation/FU behavior in `tests/parser/` or `tests/FUs/`
   * end-to-end programs in `tests/asm_files/` plus an integration test in
     `tests/integration/`
   Update the assembly specification and other docs when user-visible
   behavior changes.

### Changing C headers or state structures

1. Update the header and implementation together, plus the matching Python
   `ctypes` signatures/structs in `interpreter/_src/bridges/` or
   `interpreter/_src/functional_units/common_classes.py`.
2. Rebuild all extensions:
   `uv sync --reinstall` (or `pip install -e .`).
3. Run bridge tests (`uv run pytest tests/bridge/ tests/FUs/ -v`) and C tests
   (`make test`).
4. Keep C allocation/free pairs and Python `clean()`/`__del__` cleanup in
   sync. Native resources are freed by `Registers_Interface.clean()` and
   `Data_Memory.clean()`; both are idempotent.

### Changing storage or CLI behavior

* Storage roots and cache lifecycle are centralized in
  `interpreter/_paths.py` and `interpreter/_src/helpers/storage.py`; see
  [Storage](storage.md).
* CLI parsing, prompts, state printing, and export behavior live in
  `interpreter/runner.py`; see [CLI reference](cli.md).
* Public class behavior lives in `interpreter/interpreter.py`; see
  [Programmatic Python API](api.md).

## Pull request expectations

* Branch from `main`; keep unrelated changes out of the same PR.
* Commit and PR descriptions may be AI-assisted, but review and understand
  what you submit.
* Keep C changes and their Python bindings in sync in the same commit/change.
* Include tests for new behavior and update the relevant documentation.
* Ensure CI passes. The workflow checks:
  * pre-commit on Ubuntu with Python 3.11
  * Ruff lint and format checks
  * pytest on Ubuntu, macOS, and Windows with Python 3.11 and 3.12
  * a CLI smoke test: `uv run interpreter --help`
  * coverage on Ubuntu Python 3.11 (`pytest --cov=. --cov-report=xml`)

Release builds are defined in `.github/workflows/release.yml`: an sdist is
built on Ubuntu, wheels are built with `cibuildwheel` on Linux/macOS/Windows
(macOS `universal2`; 32-bit Windows, i686 manylinux, and musllinux skipped),
and tagged `v*` builds publish assets to a GitHub Release. The workflow's
`CIBW_BUILD` list currently names `cp310-*` through `cp313-*`, while package
metadata requires Python 3.11+. The current package version in
`pyproject.toml` is the source of truth for release numbering.
