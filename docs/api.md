# Programmatic Python API

The top-level package exports two names:

```python
from interpreter import Interpreter, ExitCode
```

`Interpreter` is the public alias for `interpreter.interpreter.Interpreter_x86`.
The class loads and maps an assembly program, exposes its CPU state, can run
it to completion, can export the final state to JSON, and frees its native
resources. It is not a CLI wrapper and does not implement the debugger UI;
see [Debugger](debugger.md) for the debugger's Python API.

## Quick example

```python
from interpreter import ExitCode, Interpreter

sim = Interpreter("program.asm", args=[])

exit_code = sim.run()
if exit_code == ExitCode.SUCCESS:
    print(sim.get_state("registers", numerical_representation=16))
    sim.to_json("run_state.json", numerical_representation=10)
else:
    print(f"Execution ended with {exit_code}")

final_state = sim.exit()
```

## `Interpreter(file_name: str | None, args: list[str] | None)`

Both parameters are required positional arguments (there is **no**
`debugging` parameter). The constructor:

1. If `file_name` is falsy (`None` or `""`), falls back to
   `Interpreter_x86._get_file()`. That helper uses `sys.argv[1]` only when
   the process was invoked with exactly one argument and that path exists;
   otherwise it prompts interactively with `input()` until a valid file is
   supplied. If a valid `file_name` is provided, no file prompt is shown.
2. Converts `args` to a list (`None` becomes `[]`). Empty or `None` means the
   guest receives no arguments and **never prompts**. Strings in `args` are
   passed to the guest `argc`/`argv` stack layout as supplied.
3. Calls `Storage.clean_cache()`.
4. Builds `Segment_Mapper(file_name, len(args), args)` and `Control_Unit`.
5. Does **not** execute the program. Call `.run()` afterwards.

Unlike the CLI runner, the Python API does not require the source filename to
end in `.asm`; any existing file path accepted by `Storage` can be loaded.

An unopenable source file can propagate `SystemExit(ExitCode.UNOPENABLE_FILE)`
from the storage conversion path during construction. Syntax and mapping
errors caught by `Segment_Mapper` are stored in `loader.exit_status` and are
surfaced by `.run()` as `ExitCode.IRRECOVERABLE_ERROR`; the detailed parser
status remains available on `sim.loader.exit_status` when needed.

Useful attributes after construction:

| Attribute | Description |
| :--- | :--- |
| `loader` | The `Segment_Mapper` holding parsed sections, labels, constants, and loader status |
| `cpu` | The `Control_Unit` that executes instructions and produces state |
| `memory` | The `Data_Memory` bridge to the C paged memory table |
| `register` | The `Registers_Interface` bridge to the C register file |
| `state` | Initially `{}`; populated by `.exit()` |
| `state_code` | Set by `.run()`; the returned exit status |

## `run() -> int`

Runs the loaded program:

* If `loader.exit_status != ExitCode.SUCCESS`, returns
  `ExitCode.IRRECOVERABLE_ERROR` immediately without executing instructions.
* Otherwise calls `Control_Unit.run()` and returns its result.
* The return value is an `ExitCode` for interpreter/runtime failures or a
  plain `int` for a guest `exit` syscall status.
* Stores the value in `self.state_code`.

`run()` catches CPU termination paths internally. Some execution failures
are reported as `ExitCode` values rather than exceptions, and `Control_Unit`
prints messages for CPU exceptions and certain exit paths.

## `get_state(section: str, numerical_representation: int = 16)`

Returns a snapshot of observable CPU/memory state as a flat
`dict[str, int | str]` for the requested section. It can be called after
construction or after execution (until `.exit()` frees native resources).

Valid `section` values:

| Section | Contents |
| :--- | :--- |
| `"registers"` | The 16 general-purpose registers plus `ZF`, `CF`, `SF`, `OF`, `PF`, `TF` |
| `"data"` | Variables declared in `.data` |
| `"rodata"` | Variables declared in `.rodata` |
| `"bss"` | Variables declared in `.bss` |
| `"all"` | Merge of `rodata`, `data`, `bss`, and `registers`, in that order, as one flat dictionary |

Memory values are read from simulated memory as signed little-endian
integers at each variable's declared byte size. Register names are
`rax`, `rbx`, `rcx`, `rdx`, `rsi`, `rdi`, `rbp`, `rsp`, `r8`–`r15`, followed
by flags in the order `ZF`, `CF`, `SF`, `OF`, `PF`, `TF`. A memory section
with no variables returns `{}`.

`numerical_representation` must be one of:

| Base | Output |
| :--- | :--- |
| `10` | Plain Python `int`, decimal |
| `2` | Prefixed string such as `"0b1010"` |
| `8` | Prefixed string such as `"0o12"` |
| `16` | Prefixed string such as `"0xa"` (the default for `get_state`) |

Negative values in non-decimal bases are rendered as their two's-complement
bit pattern at the value's actual width (for example, an 8-bit `-100`
becomes `"0x9c"`), not as a negative hex string. Any other base, or an
unknown section name, raises `ValueError`.

The API validates `numerical_representation` before delegating to
`Control_Unit.get_state`. Memory sections are read concurrently across up to
`os.cpu_count()` threads while preserving declaration order. This method is
not a synchronization mechanism; do not inspect state from another thread
while `run()` is mutating the machine.

## `to_json(path: str, numerical_representation: int = 10) -> str | None`

Writes `get_state("all", numerical_representation)` to `path` as JSON with
`indent=4`, overwriting any existing file.

* `path` is the full destination **file** path, not a directory. It returns
  `path` on success.
* Validates `numerical_representation` first and raises `ValueError` for
  values other than `2`, `8`, `10`, or `16`. The default is `10`.
* Returns `None` (and prints a message) if `state_code` is
  `ExitCode.IRRECOVERABLE_ERROR` or if the parent directory does not exist.
  It never creates parent directories.
* Call `.run()` before `.to_json()` so `state_code` exists.
* Unlike the CLI's `export_state()`, `to_json()` does not catch `OSError`
  from opening/writing the destination; permission and I/O errors propagate.

## `exit() -> dict[str, int | str] | None`

Call it once after `.run()` when done inspecting state. If `state_code` is
`ExitCode.IRRECOVERABLE_ERROR`, it prints an error message, frees resources,
and returns `None` without fetching state. Otherwise it fetches
`get_state("all")` (hexadecimal, the default), stores the result in
`self.state`, frees the native register/memory resources, and drops the
CPU/loader references.

* Returns the final state dictionary, or `None` for an irrecoverable error.
* Bridge cleanup is idempotent, and `__del__` performs a best-effort cleanup
  if `exit()` was not called, but do not rely on `__del__` for deterministic
  release.
* After `exit()`, do not call `get_state()` or `to_json()` because the native
  tables have been freed.

## `ExitCode`

`ExitCode` is an `IntEnum` in `interpreter/exit_codes.py`. Its `__str__`
returns the enum member name (or `UNKNOWN_ERROR_<n>` for an unrecognized
value). See
[Assembly language specification](assembly_specs.md#exit-code-status-reference)
for the full table of values and meanings.

## Related internals

* [Architecture](architecture.md) explains the parser/CPU/bridge pipeline.
* [Python ↔ C bridges](integration.md) documents `Registers_Interface`,
  `Data_Memory`, and `Syscall` if you need lower-level access.
* [Storage](storage.md) documents the parser's source/cache file handling.
