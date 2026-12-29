# Python ↔ C Bridges

The bridge package (`interpreter/_src/bridges/`) connects the Python parser,
functional units, debugger, and runner to compiled C libraries. It uses only
the Python standard library (`ctypes`, `os`, `sys`) and resolves native
library paths through `interpreter/_paths.py`.

The package exposes three bridge classes:

* **`register_manager.py` — `Registers_Interface`**: wraps the C `CPURegs`
  register file (`libregisters`, declared in `execution/include/registers.h`).
* **`data_memory.py` — `Data_Memory`**: wraps the C paged memory `Table` and
  implements the 8-byte stack cells (`libmmu`, declared in
  `execution/include/memory_eng.h`). It requires a `Registers_Interface` for
  `rsp`.
* **`syscall.py` — `Syscall`**: coordinates simulated memory with the C host
  syscall wrappers (`libsyscall`, declared in
  `execution/include/syscall.h`).

`interpreter/_src/functional_units/common_classes.py` contains the matching
`ctypes` definitions for `CPURegs`, `Table`, `Operand`, and `Info`.

## Layout and requirements

```text
interpreter/_src/
├── bridges/
│   ├── __init__.py
│   ├── register_manager.py    Registers_Interface → libregisters
│   ├── data_memory.py         Data_Memory         → libmmu
│   └── syscall.py             Syscall             → libsyscall
├── functional_units/
│   ├── alu.py                 ALU                 → liboperations
│   ├── data_path.py           Data_Path (pure Python over the bridges)
│   ├── fpu.py                 FPU stub
│   └── common_classes.py      ctypes struct/pointer mirrors
├── execution/
│   ├── include/               memory_eng.h, registers.h, operations.h, syscall.h
│   └── src/                   C implementations
└── lib/                       Built Python C extensions (generated)
```

```text
┌────────────────────────────┐        ctypes         ┌────────────────────────────┐
│ bridges/ (Python)          │ ────────────────────▶ │ compiled extensions         │
│ Registers_Interface        │   libregisters        │ CPURegs + register helpers  │
│ Data_Memory(registers=...) │   libmmu              │ page table + read/write     │
│ Syscall(regs, mem, ...)    │   libsyscall          │ host fd/buffer operations   │
└────────────────────────────┘                       └────────────────────────────┘
```

Requirements:

* Python 3.11+ (`requires-python = ">=3.11"`).
* The native extensions built by `uv sync` or `pip install -e .` (or a wheel
  install). Building from C sources requires a C compiler.
* `textual>=8.2.8` is installed for the debugger TUI, though the bridge
  modules themselves use only the standard library.
* For the legacy Makefile targets, `gcc` and the shared objects under
  `interpreter/_src/lib/` are used; see [C engine](c_engine.md).

Library discovery is done in `_paths.py`:

```python
from interpreter._paths import (
    LIBMMU_PATH,
    LIBOPS_PATH,
    LIBREG_PATH,
    LIBSCL_PATH,
)
```

Each path is resolved with `importlib.util.find_spec` and a fallback search
for `lib/<name>.*` (`.so`, `.pyd`, `.dylib`). Missing libraries raise
`FileNotFoundError` telling you to run `uv sync` or `pip install -e .`.
`CACHE_DIR` is a unique per-process temporary directory removed at exit; see
[Storage](storage.md).

## `Registers_Interface`

### Construction and cleanup

```python
from interpreter._src.bridges.register_manager import Registers_Interface

regs = Registers_Interface()
```

The constructor loads `LIBREG_PATH`, configures all `ctypes` `argtypes` and
`restype` values, and calls `CPURegs_create()`. `clean()` frees the C struct
through `CPURegs_free`; it is idempotent via an internal `_cleaned` flag.
`__str__` prints every GPR and flag for debugging.

### Register names and widths

Register aliases are resolved by `get_register_parent(expression)` and map to
the fixed 16-parent order in `REGISTERS_MAP` (`rax`, `rbx`, `rcx`, `rdx`,
`rsi`, `rdi`, `rbp`, `rsp`, `r8`–`r15`):

| Form | Examples | Bytes |
| :--- | :--- | :--- |
| 64-bit | `rax`, `rbx`, `rsi`, `rdi`, `rbp`, `rsp`, `r8`–`r15` | 8 |
| 32-bit | `eax`, `ebx`, `esi`, `edi`, `ebp`, `esp`, `r8d`–`r15d` | 4 |
| 16-bit | `ax`, `bx`, `si`, `di`, `bp`, `sp`, `r8w`–`r15w` | 2 |
| 8-bit low | `al`, `bl`, `sil`, `dil`, `bpl`, `spl`, `r8b`–`r15b` | 1 |
| 8-bit high | `ah`, `bh`, `ch`, `dh` | 1 |

Names are lowercased. `is_high()` returns `1` only for two-character names
ending in `h`. Register names not matching a known form can resolve to a
parent string that later causes `ValueError` from `write_reg`/`read_reg`
(`REGISTER ... DOES NOT EXIST.`).

### Reading and writing

```python
regs.write_reg("eax", 42)
regs.write_reg("al", -5, signed=True)
value = regs.read_reg("al")
```

* `write_reg(expression, value, signed=False)` resolves the parent and byte
  width, validates the range:
  * `signed=True`: `-2^(bits-1) .. 2^(bits-1)-1`
  * `signed=False`: `0 .. 2^bits-1`
  * out-of-range values raise `ValueError`.
  It writes through to C with the width and high-byte flag, then records the
  signedness on the parent register (`set_reg_sign`).
* `read_reg(expression)` reads the requested slice from C and, if the parent
  register is currently marked signed, converts the raw bits to a signed
  two's-complement integer. Unsupported names raise `ValueError`.
* The C side zero-extends 32-bit writes, preserves upper bits for 16-bit
  writes, and updates only the selected byte for 8-bit writes (see
  [C engine](c_engine.md#register-engine-registers)).

### Flags

```python
regs.read_carry()  # bool
regs.read_zero()  # bool
regs.read_sign()  # bool
regs.read_overflow()  # bool
regs.read_parity()  # bool
regs.read_trap_flag()  # bool
regs.read_flags()  # 4 little-endian bytes of RFLAGS
regs.write_flags(value)  # write a 32-bit RFLAGS value
regs.exch_flag(flag_id)  # XOR bit 0..31; ValueError outside that range
regs.Exch_trap_flag()  # toggle TF (bit 8) via C set_trap_flag()
```

Note the historical capitalization of `Exch_trap_flag`; the lower-level
C function is `set_trap_flag` and toggles the bit rather than only setting it.

## `Data_Memory`

### Construction and cleanup

```python
from interpreter._src.bridges.data_memory import Data_Memory

mem = Data_Memory(registers=regs2, memory_base=0x500000)
```

`Data_Memory` requires a `Registers_Interface` because stack operations read
and update `rsp`. `memory_base` defaults to `RODATA_BASE = 0x500000` and is
stored as `start` for informational use; the C page table itself starts
empty. The constructor loads `LIBMMU_PATH`, binds `table_init`, `free_table`,
`write_mem`, and `read_mem`, and calls `table_init()`. A null table raises
`MemoryError("Failed to initialize memory table.")`.

`clean()` calls `free_table` once and is idempotent (`_cleaned` flag).

### Byte access

```python
mem.write_bytes(0x600000, b"\x2a\x00\x00\x00", 4)
raw = mem.read_bytes(0x600000, 4)
```

* **`read_bytes(addr, size) -> bytes`**
  * Negative `size` raises `ValueError`.
  * Allocates a `ctypes` byte buffer of `size` and calls C `read_mem`.
  * Returns the bytes in memory order. Unmapped ranges raise
    `MemoryError("Segmentation Fault at 0x...")`.
* **`write_bytes(addr, data, size, create_page=True) -> None`**
  * Negative `size` or `len(data) != size` raises `ValueError`; data is never
    silently truncated or padded here.
  * Calls C `write_mem` with the page-creation flag. With `create_page=True`
    missing tables/pages are allocated; with `False` unmapped targets raise
    `MemoryError`.
* Although the docstrings mention widths `1, 2, 4, 8`, the bridge and C API
  use `size_t` and accept other non-negative sizes, including page-spanning
  ranges. Python callers still perform little-endian integer conversions at
  the data/operation layer.
* `valid_data_length(data, size)` and `get_valid_data(data, size)` are helper
  checks exposed on the bridge; the latter raises the same length-mismatch
  `ValueError`.

### Stack operations

Every stack cell is fixed at 8 bytes. Stack bounds are class constants:

* `STACK_START = 0x7FFFFFFFE000`
* `STACK_LIMIT = 0xE000000000`

```python
mem.push(b"\x01\x00")  # padded to 8 bytes, stored at rsp-8
value = mem.pop()  # 8 bytes; clears slot and advances rsp by 8
```

* `push(value)`:
  * Raises `ValueError` if `len(value) > 8`.
  * Reads `rsp`; if `rsp - 8 < STACK_LIMIT`, raises
    `MemoryError("Stack overflow: ...")`.
  * Pads shorter values with trailing NUL bytes to 8 bytes, decrements `rsp`
    by 8, and writes the cell with page creation enabled.
* `pop()`:
  * Reads `rsp`; if `rsp >= STACK_START`, raises
    `MemoryError("Stack underflow: ...")`.
  * Reads 8 bytes at `rsp`, writes 8 zero bytes back to clear the slot, and
    increments `rsp` by 8. Returns the original 8 bytes.

The loader's initial stack setup uses these same `push` calls, so argument
strings and pointers are always qword-aligned cells. Runtime `call` pushes the
current `rip` line index as an 8-byte little-endian cell.

## `Syscall`

`Syscall` coordinates simulated memory, the register file, and the C syscall
wrappers. It is created by `Control_Unit` as
`Syscall(registers, memory)` and can also be constructed directly.

```python
from interpreter._src.bridges.syscall import Syscall

syscalls = Syscall(regs, mem, open_root=".")  # open_root optional
```

### Constants and attributes

| Name | Value | Meaning |
| :--- | :--- | :--- |
| `STDIN`, `STDOUT`, `STDERR` | `0`, `1`, `2` | Standard file descriptors |
| `SYS_READ` | `0` | Linux x86-64 `read` |
| `SYS_WRITE` | `1` | `write` |
| `SYS_OPEN` | `2` | `open` |
| `SYS_CLOSE` | `3` | `close` |
| `SYS_EXIT` | `60` | `exit` |
| `SYS_GETRANDOM` | `318` | `getrandom` |
| `MAX_PATH_LEN` | `4096` | Cap on simulated NUL-terminated path scanning |
| `MAX_IO_SIZE` | `1 << 20` (1 MiB) | Cap on guest-controlled read/write/getrandom sizes |

* `open_root`: `os.path.realpath` of the supplied path or the current working
  directory.
* `on_write`: optional `Callable[[int, bytes], int]`; when set and `write` is
  called with fd 1 or 2, the callback receives the bytes instead of the C
  host writer. The debugger uses this to capture program output.
* `lib`: loaded `LIBSCL_PATH` CDLL with `sys_read`, `sys_write`, `sys_open`,
  `sys_close`, `sys_getrandom` signatures configured.

### `syscall() -> int | SyscallSignal`

This is the entry point called by `Control_Unit` when executing `syscall`.
It reads `rax`, `rdi`, `rsi`, and `rdx` through `Registers_Interface`:

* `0`, `1`, `2`, `3`, `318` dispatch to the matching Python handler, write
  the handler result (possibly `-1`) back into `rax` with `signed=True`, and
  return the integer result.
* `60` calls `exit()`.
* Any other number returns `SyscallSignal.UNKNOWN` without changing `rax`; the
  control unit converts this to `INVALID_SYSCALL` (`12`).

#### `exit() -> NoReturn`

Reads `rdi`, masks to the low 8 bits (`& 0xFF`), and calls `sys.exit(status)`.
The control unit catches the resulting `SystemExit` and returns the status.
No `rax` result is written.

#### `read(fd, addr, size) -> int`

* Rejects negative or `> MAX_IO_SIZE` with `-1`.
* Allocates a host buffer and calls C `sys_read`.
* Returns `read_count` directly when `read_count <= 0` (including `-1` and
  `0`), without touching simulated memory.
* For a positive short read, converts only the bytes read into a `bytes`
  object, pads it with `\x00` to exactly `size` bytes, and writes the padded
  buffer to simulated memory through `Data_Memory.write_bytes` (satisfying
  the bridge's exact-length requirement). Returns the actual `read_count`.
* If writing into unmapped simulated memory fails, the `MemoryError` from
  `Data_Memory` propagates.

#### `write(fd, addr, size) -> int`

* Rejects negative or `> MAX_IO_SIZE` with `-1`.
* Reads `size` bytes from simulated memory through `Data_Memory.read_bytes`.
* If `fd` is `1` or `2` and `on_write` is attached, returns
  `on_write(fd, data[:size])` without calling the C writer.
* Otherwise calls C `sys_write` with a host buffer copy and returns its
  result (`-1` on error).

#### `open(path_addr, flags, mode) -> int`

* Reads a path from simulated memory with `_read_c_string`: one byte at a time
  via `read_bytes(addr + offset, 1)` until a NUL byte or `MAX_PATH_LEN` bytes.
  The returned bytes exclude the NUL.
* `_resolve_open_path` rejects empty paths. It decodes the bytes with
  `os.fsdecode`, computes the sandbox `root` as `realpath(open_root or cwd)`,
  joins relative paths to the root, leaves absolute paths as given, resolves
  both through `realpath`, and checks
  `os.path.commonpath([root, resolved]) == root`.
  * Relative paths inside the root are allowed.
  * Absolute paths are allowed **only if** they resolve inside the root.
  * Paths escaping via `..`, symlinks, or an absolute path outside the root
    return `None` from resolution and `open()` returns `-1`.
  * Any `OSError`/`ValueError`/`TypeError` during resolution also yields `-1`.
* On success, calls C `sys_open` with the canonical path bytes, Linux `O_*`
  flags, and mode. Returns the real host fd (or `-1`).

#### `close(fd) -> int`

Calls C `sys_close`, which refuses fd `0`, `1`, or `2` with `-1` and returns
`0` on successful close or `-1` on error.

#### `getrandom(addr, size) -> int`

* Rejects negative or `> MAX_IO_SIZE` with `-1`.
* Allocates a host buffer, calls C `sys_getrandom`, and returns directly if
  `got <= 0`.
* For a positive short result, pads to `size` with NUL bytes, writes the
  buffer into simulated memory through `Data_Memory.write_bytes`, and returns
  the actual `got` count.

## Error and cleanup summary

| Class | Allocated native resource | Cleanup |
| :--- | :--- | :--- |
| `Registers_Interface` | `CPURegs*` from `CPURegs_create` | `clean()` → `CPURegs_free` (idempotent) |
| `Data_Memory` | `Table*` from `table_init` | `clean()` → `free_table` (idempotent) |
| `Syscall` | Loaded CDLL only; no per-instance native allocation | Released with Python object |
| `ALU` / `FPU` | `Info*` from `create_operand_state` | `__del__` → `free_operand_state` |

`Interpreter_x86._clear_state()` and `__del__` call both bridge cleanups after
inspecting state; `Control_Unit.__del__` also performs best-effort cleanup.
Do not inspect state after `exit()` because the native tables have been freed.
