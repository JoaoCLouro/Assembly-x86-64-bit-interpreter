# C Engine

The native layer lives under `interpreter/_src/execution/` and is split into
four small C modules. Python loads them through `ctypes` bridges and the
functional units; normal package installation builds them as Python C
extensions with `setuptools`.

| Source / header | Built extension | Main purpose |
| :--- | :--- | :--- |
| `src/memory_eng.c`, `include/memory_eng.h` | `libmmu` | Lazy 4-level paged memory |
| `src/registers.c`, `include/registers.h` | `libregisters` | 16 general-purpose registers and RFLAGS |
| `src/operations.c`, `include/operations.h` | `liboperations` | Integer ALU dispatch and flag updates |
| `src/syscall.c`, `include/syscall.h` | `libsyscall` | Host file/random/descriptor operations |

The headers use an `EXPORT` macro that expands to `__declspec(dllexport)` on
Windows. Each C source also defines a minimal `PyInit_<name>` export on
Windows so `setuptools` can produce importable extension modules. No Python C
API calls are made by the engine; the `ctypes` bridges call the exported
functions directly.

## Memory engine (`memory_eng`)

### API

```c
typedef struct Table Table;

Table *table_init(void);
void free_table(Table *table);
int write_mem(Table *table, uint64_t v_addr, uint8_t *data,
              size_t size, uint8_t create_page);
int read_mem(Table *table, uint64_t v_addr, uint8_t *buffer, size_t size);
```

| Function | Behavior |
| :--- | :--- |
| `table_init` | Allocates and zero-initializes the root table (PML4 level). Returns `NULL` on allocation failure. |
| `free_table` | Recursively frees all allocated lower-level tables and 4 KB pages, then the root. Safe with `NULL`. |
| `write_mem` | Copies `size` bytes from `data` into virtual memory starting at `v_addr`. Returns `0` on success or `1` if a target page is unmapped and cannot be created. |
| `read_mem` | Copies `size` bytes from virtual memory at `v_addr` into `buffer`. Returns `0` on success or `1` if any part of the range is unmapped. Reads never allocate pages. |

### Structures and address translation

`Table` is an opaque structure to callers. Internally the root and every
intermediate table hold 512 entries (`void *entries[512]`); leaf entries point
to 4 KB pages (`PAGE_SIZE = 4096`). Address translation splits the low 48
bits of `v_addr` into:

| Bits | Index |
| :--- | :--- |
| 47–39 | PML4 |
| 38–30 | PDPT |
| 29–21 | PD |
| 20–12 | PT |
| 11–0 | Offset within the 4 KB page |

`decompose_address(CR3, v_addr, create_page)` walks the four levels. If an
entry is missing and `create_page` is non-zero, it allocates the next-level
table or leaf page; with `create_page == 0` it returns `NULL`. Writes from the
Python bridge use `create_page=1` by default, while reads pass `0`.

Both `write_mem` and `read_mem` handle crossing 4 KB page boundaries by
looping over contiguous page slices. Although header comments mention common
sizes `1, 2, 4, 8`, the API takes `size_t` and supports arbitrary byte lengths;
a zero-length request writes/reads nothing and returns success. The function
assumes the block does not exceed the virtual address space. `write_mem` has a
single-byte fast path; other sizes use the block loop.

Python's `Data_Memory` bridge wraps this API, converts failures into
`MemoryError("Segmentation Fault at ...")`, and validates negative sizes and
exact buffer lengths before calling C. Stack push/pop limits live in that
Python bridge, not in `memory_eng.c`.

## Register engine (`registers`)

### API

```c
typedef struct CPURegs CPURegs;

CPURegs *CPURegs_create(void);
void CPURegs_free(CPURegs *c);

void set_reg_sign(CPURegs *c, uint8_t reg_id, uint8_t is_signed);
int  is_signed(CPURegs *c, uint8_t reg_id);

void write_reg(CPURegs *c, uint8_t reg_id, int64_t value,
               uint8_t size, uint8_t is_high);

uint64_t read_8b_reg(CPURegs *c, uint8_t reg_id);
uint32_t read_4b_reg(CPURegs *c, uint8_t reg_id);
uint16_t read_2b_reg(CPURegs *c, uint8_t reg_id);
uint8_t  read_1b_reg(CPURegs *c, uint8_t reg_id, uint8_t is_high);

uint32_t read_rflags(CPURegs *c);
uint8_t  read_trap_flag(CPURegs *c);
uint8_t  read_carry_flag(CPURegs *c);
uint8_t  read_zero_flag(CPURegs *c);
uint8_t  read_sign_flag(CPURegs *c);
uint8_t  read_overflow_flag(CPURegs *c);
uint8_t  read_parity_flag(CPURegs *c);
void     write_rflags(CPURegs *c, uint32_t value);
void     exch_rflag(CPURegs *c, uint8_t flag_id);
void     set_trap_flag(CPURegs *c);
```

### Internal layout and semantics

`CPURegs` is an opaque struct containing `x86_reg_t regs[16]` and a 32-bit
`rflags` field. Each register stores a union:

```c
typedef union x86_aliased_registers {
    uint64_t r64;
    uint32_t e32;
    uint16_t x16;
    struct {
        uint8_t l; /* bits 0-7 */
        uint8_t h; /* bits 8-15 */
    } r8;
} x86_aliased_registers;

typedef struct x86_reg_t {
    x86_aliased_registers reg;
    uint8_t is_signed;
} x86_reg_t;
```

The fixed register IDs follow the order in `Registers_Interface.REGISTERS_MAP`:
`rax=0`, `rbx=1`, `rcx=2`, `rdx=3`, `rsi=4`, `rdi=5`, `rbp=6`, `rsp=7`,
`r8=8`, ..., `r15=15`. Out-of-range IDs return `NULL`/zero in accessors, and
`set_reg_sign`/`write_reg` silently do nothing for invalid IDs.

* `write_reg` accepts `size` of `8`, `4`, `2`, or `1`. An 8-byte write replaces
  `r64`; a 4-byte write replaces `r64` with the zero-extended 32-bit value; a
  2-byte write replaces `x16` preserving the upper 48 bits; a 1-byte write
  targets `r8.h` only when `is_high != 0` and `reg_id < 4`, otherwise `r8.l`.
  Other sizes do nothing.
* `read_*` functions return the corresponding union member; an invalid ID
  returns `0`.
* `set_reg_sign`/`is_signed` store and report the per-parent signedness byte.
  `is_signed` returns `-1` for invalid register pointers/IDs. The Python
  bridge uses this flag to convert read values to signed two's-complement
  integers when `signed=True` was used on a write.
* Flag bits: `CF` bit 0, `PF` bit 2, `ZF` bit 6, `SF` bit 7, `TF` bit 8,
  `OF` bit 11. `exch_rflag` XORs bit `flag_id` for `0..31`; `set_trap_flag`
  specifically toggles bit 8 (`TF`).

The C layer intentionally works with parent register IDs and widths only.
Sub-register name parsing (`eax`, `ax`, `al`, `ah`, `r8b`, `sil`, ...) and
value-range validation live in `interpreter/_src/bridges/register_manager.py`.

## Operations engine (`operations`)

### API

```c
typedef struct Info Info;

typedef enum {
    OP_MEMORY = 0,
    OP_REGISTER = 1,
    OP_IMMEDIATE = 2
} OpType;

typedef enum {
    OP_NULL = -1,
    OP_CMP, OP_ADD, OP_ADC, OP_SUB, OP_SBB, OP_INC, OP_DEC,
    OP_AND, OP_OR, OP_XOR, OP_NOT, OP_NEG, OP_XCHG,
    OP_MUL, OP_IMUL, OP_DIV, OP_IDIV,
    OP_SHL, OP_SAL, OP_SHR, OP_SAR, OP_ROL, OP_ROR, OP_RCL, OP_RCR,
    OP_COUNT
} Opcode;

Info *create_operand_state(void);
void free_operand_state(Info *ptr);
void set_registers_ref(Info *info, CPURegs *registers);
void set_table_ref(Info *info, Table *table);
void set_operand_info(Info *info, char *operand, long long address,
                      uint8_t size, uint8_t op_type, uint8_t is_high,
                      uint8_t is_signed);
void set_instruction(Info *info, uint8_t instruction);
void clean(Info *info);
uint8_t dispatch(Info *info);
```

### Internal structures

The header exposes `Info` only as an opaque type, but the implementation and
the `ctypes` mirror in `functional_units/common_classes.py` define:

```c
typedef struct Operand {
    long long address; /* virtual address or register/operation index */
    OpType op_type;    /* OP_MEMORY, OP_REGISTER, OP_IMMEDIATE */
    uint8_t size;      /* operand width in bytes */
    uint8_t is_high;   /* high-byte register flag */
    uint8_t is_signed; /* signedness hint for registers */
} Operand;

struct Info {
    CPURegs *registers;
    Table *table;
    unsigned long long res_value;
    unsigned long long op1_value;
    unsigned long long op2_value;
    Operand op1;
    Operand op2;
    Operand result;
    Opcode opcode;
};
```

There are no `value` or `visual_rep` fields in the current structures; the
old text-based/display fields have been replaced by the numeric value fields
above. `set_operand_info(info, "op1", ...)` populates `op1`; any other
`operand` string populates `op2`. `set_instruction` stores the numeric opcode
cast to `uint8_t`. `clean` zeroes operand slots and value fields and sets
`opcode = OP_NULL`. `create_operand_state` uses `calloc`; `free_operand_state`
frees it.

### Opcode implementation and dispatch

`operations.c` implements the 25 ALU operations from the `Opcode` enum above
(`cmp` through `rcr`) in the same order as the Python `INSTRUCTIONS["alu"]`
table. The C `dispatch_table` is indexed directly by `Opcode`; there is no
string lookup in C. The Python `ALU` maps instruction names to ordinal
indices using `INSTRUCTIONS["alu"]`, which is why the C enum order and Python
table order must remain synchronized.

* `dispatch` returns `0` on success.
* Return `1` signals a division-by-zero attempt (`div`/`idiv` with a zero
  divisor).
* Return `2` signals an invalid or unimplemented opcode entry (header comment
  documents only `0`/`1`; the implementation also uses `2` for this case).
  The Python `ALU` maps `1` to `ZeroDivisionError` and `2` to `NameError`,
  which the control unit converts to the corresponding interpreter exit codes.
* On dispatch, operands are fetched into `op1_value`/`op2_value`, the result
  info is prepared, the handler runs, and successful instructions commit the
  result to the destination operand or perform their own writes. `cmp` and
  some single/multi-destination instructions are excluded from generic
  result writeback and update state themselves. Arithmetic/logical handlers
  update RFLAGS (`ZF`, `CF`, `SF`, `OF`, `PF`) through register-engine
  helpers.
* "Data path" operations (`mov`, `lea`, `push`, `pop`, jumps, `call`, `ret`)
  are **not** in `operations.c`; they are implemented in Python in
  `functional_units/data_path.py`. FPU opcodes are reserved for later and are
  not implemented; `INSTRUCTIONS["fpu"]` is empty.

## Syscall engine (`syscall`)

### API

```c
int64_t sys_read(int fd, uint8_t *buffer, size_t size);
int64_t sys_write(int fd, const uint8_t *buffer, size_t size);
int64_t sys_open(const char *path, int flags, int mode);
int64_t sys_close(int fd);
int64_t sys_getrandom(uint8_t *buffer, size_t size);
```

All functions operate on **host** buffers and real file descriptors. Python
(`bridges/syscall.py`) is responsible for reading/writing simulated memory and
for path sandboxing before calling these wrappers.

* `sys_read`/`sys_write` call host `read`/`write` (or `_read`/`_write` on
  Windows, clamping a chunk to `UINT_MAX`); negative results become `-1`,
  otherwise the byte count is returned.
* `sys_open` wraps host `open(path, flags, mode)`. On Windows, Linux `O_*`
  access/creation/truncate/append bits are translated into CRT `_open` flags
  and permission bits into `_S_IREAD`/`_S_IWRITE`; the CRT fd is returned.
* `sys_close` rejects `0`, `1`, and `2` with `-1`; otherwise it closes the
  descriptor and returns `0` or `-1`.
* `sys_getrandom` fills the host buffer using `BCryptGenRandom` on Windows,
  `getrandom(2)` on Linux, or `/dev/urandom` on other POSIX systems, returning
  bytes written or `-1`.

The Python `Syscall` layer enforces `MAX_IO_SIZE` (1 MiB), reads NUL-terminated
paths byte-by-byte from simulated memory up to `MAX_PATH_LEN` (4096), confines
`open` paths to `open_root` after `realpath`, and handles debugger output
interception via `on_write`. See
[assembly specification §7](assembly_specs.md#7-system-calls) and
[bridges](integration.md) for details.

## Building the engine

### Normal Python build (recommended)

`pyproject.toml` defines four `setuptools` extension modules and their source
lists:

| Extension module | Sources |
| :--- | :--- |
| `interpreter._src.lib.libmmu` | `memory_eng.c` |
| `interpreter._src.lib.libregisters` | `registers.c` |
| `interpreter._src.lib.liboperations` | `operations.c`, `memory_eng.c`, `registers.c` |
| `interpreter._src.lib.libsyscall` | `syscall.c`, `memory_eng.c`, `registers.c` |

The include directory is `interpreter/_src/execution/include`; C sources,
headers, and any compiled `.so`/`.dylib`/`.dll`/`.pyd` files under
`interpreter/_src/lib/` are included as package data. Build with:

```bash
uv sync
# or
uv sync --reinstall
# or
pip install -e .
```

On Linux, compiled extensions appear in `interpreter/_src/lib/` with CPython
tags such as `libmmu.cpython-312-x86_64-linux-gnu.so`; on Windows they end in
`.pyd`; macOS builds produce `.so`/`.dylib`-style extension artifacts resolved
by `_paths.py`.

`interpreter/_paths.py` resolves each library by checking
`importlib.util.find_spec("interpreter._src.lib.<name>")`, then falling back
to the first matching `<name>.*` file with `.so`, `.pyd`, or `.dylib` in
`interpreter/_src/lib/`. If missing, it raises:

```text
Compiled C extension '<name>' not found. Run 'uv sync' or 'pip install -e .'.
```

`LIBS_PRESENT` specifically checks `libregisters` and `libmmu` existence.
`_paths.py` also creates `CACHE_DIR` and inserts `SRC_ROOT` on `sys.path` at
import time. See [Storage](storage.md).

### Legacy Makefile build

The root `Makefile` is separate from setuptools. It uses `gcc` with
`-O3 -fPIC -I./interpreter/_src/execution/include`, builds object files in
`build/`, and produces four shared objects under `interpreter/_src/lib/`:

* `libreg.so` from `registers.c`
* `libmmu.so` from `memory_eng.c`
* `liboperations.so` from `operations.c`, linked against `libreg` and `libmmu`
  with `-Wl,-rpath,'$ORIGIN'`
* `libscl.so` from `syscall.c`

It also compiles the pure C test programs from `tests/execution_tests/` into
`tests/bin/`, linked with `-loperations -lmmu -lreg -lscl`.

| Target | Effect |
| :--- | :--- |
| `make` (`all`) | Creates `interpreter/_src/lib/`, `build/`, `tests/bin/`; builds all four shared libraries and C test binaries |
| `make test` | Builds everything, then runs each `tests/bin/*` executable sequentially, stopping on first failure |
| `make clean` | Deletes `build/*`, `interpreter/_src/lib/*`, and `tests/bin/*` |

Because `make clean` also deletes compiled Python extensions inside
`interpreter/_src/lib/`, rebuild them afterwards with
`uv sync --reinstall` or `pip install -e .`. The Python bridges resolve
extension modules named `libregisters`, `libmmu`, `liboperations`, and
`libsyscall` through `_paths.py`; the Makefile's `libreg.so`/`libscl.so`
filenames are used by the standalone C test/shared-library flow, not the
normal Python package flow.
