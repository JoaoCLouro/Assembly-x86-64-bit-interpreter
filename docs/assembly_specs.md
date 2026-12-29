# Assembly x86-64 Language Specification

This document defines the assembly subset accepted by the interpreter: source
format, sections, declarations, operands, registers, memory layout,
instructions, syscalls, and exit codes. The executable instruction table
lives in `INSTRUCTIONS` in
`interpreter/_src/parsing/patter_matching_helpers.py` (note the existing
`patter` spelling in the filename).

## 1. Source syntax and preprocessing

* Parsing uses Intel-style assembly syntax.
* `;` starts a comment that runs to the end of the line. Semicolons inside
  single- or double-quoted string literals are kept by
  `Storage.strip_comment`; backslash escapes are not interpreted when
  scanning for quotes.
* Lines are trimmed, blank/comment-only lines are dropped, and remaining lines
  are tokenized into words, numbers, quoted strings, labels, immediate
  expressions, and bracketed memory expressions. Instructions are not
  assembled into machine code; they remain tokenized lines executed in order.
* Instruction mnemonics, register names, section directives, and size
  specifiers must be written in lowercase exactly as documented. Labels,
  variable names, and constants are case-sensitive. The `equ` keyword is
  matched case-insensitively (`equ`/`EQU`), and `#define` uses its lowercase
  spelling.

### Operand expression rules

* A bare/immediate operand must be a single numeric literal, constant,
  `.text` label, or data variable. Nested arithmetic expressions such as
  `((4+3)*2)` are not evaluated. A code label resolves to its 0-based
  tokenized line index, while a data variable resolves to its base memory
  address.
* Numeric literals may use decimal, `0x`/`h` hexadecimal, `0b`/`b` binary,
  `0d`/`d` decimal, or `0o`/`q` octal forms, with an optional leading sign
  where the token regex allows one.
* Memory expressions are enclosed in square brackets. Inside brackets,
  whitespace is stripped by the address evaluator, so `[rbx + 4]` and
  `[rbx+4]` resolve to the same address. Preferred style has no spaces inside
  complex operands.
* Floating-point literals and unsupported expression forms are rejected.
* Immediate values are range-checked against their resolved operand width:
  a value may be signed down to `-2^(bits-1)` or unsigned up to `2^bits - 1`
  for the operand's byte width.

## 2. Program sections and entry point

Sections use the full NASM form with the `section` keyword:

```asm
section .text
section .data
section .rodata
section .bss
```

Bare section names such as `.text` on their own line are **not** recognized
as section headers.

| Section | Purpose | Memory behavior |
| :--- | :--- | :--- |
| `.text` | Executable instruction lines and code labels | Not mapped as machine code. Instructions are tokenized lines; `.text` labels map to 0-based line indices in the tokenized program. |
| `.rodata` | Initialized read-only data | Starts at `0x500000`, grows upward. |
| `.data` | Initialized writable data | Starts at `0x600000`, grows upward. |
| `.bss` | Uninitialized (zeroed) data | Starts at `0x700000`, grows upward. |

The memory base addresses are defined in
`interpreter/_src/parsing/patter_matching_helpers.py`. A `mov` or `pop`
target memory address below `0x600000` is rejected as read-only.

### Entry point

Programs must contain the standard entry declaration `global _start`
immediately followed by the `_start:` entry label:

```asm
section .text
    global _start

_start:
    ; instructions start here
```

`Segment_Mapper.skip_to_star` locates the `global _start` declaration and
sets the loader's `rip` to the following line; `Control_Unit.run()` then
advances `rip` once before its first step. Keeping `_start:` on that
following line makes the first executed instruction the one after the label.
If no valid start declaration is found, loading records `NO_START_LABEL`
(code `1`). The parser does not separately reject a missing `_start:` label
when `global _start` is present, but omitting `_start:` changes the starting
line and can skip an instruction or end in `NO_EXIT_FOUND`, so always write
`_start:` directly after `global _start`.

Duplicate labels in `.text` fail with `DUPLICATE_LABEL` (code `2`), and
reserved names fail with `RESERVED_KEYWORD_VIOLATION` (code `11`).

### Labels and names

* Labels are declared with a trailing colon: `loop_start:` or `counter:`.
  Code labels are referenced without the colon, for example
  `jmp loop_start`; data labels are referenced in memory expressions or as
  addresses.
* Variable, label, and constant names must match
  `[A-Za-z_][A-Za-z0-9_]*`.
* Reserved size/specifier words (`db`, `dw`, `dd`, `dq`, `resb`, `resw`,
  `resd`, `resq`, `byte`, `word`, `dword`, `qword`) are rejected as names,
  case-insensitively.
* `.data`, `.rodata`, and `.bss` variable names share the data-symbol space;
  duplicate data labels are rejected during section parsing. Code labels live
  in the label table, and constants live in their own map.

## 3. Declarations

### 3.1 Constants

Numeric constants are declared with `equ`/`EQU` or C-style `#define`:

```asm
MAX_SIZE equ 100
BUFFER_LEN EQU 64
#define OTHER_LIMIT 32
```

* Standard form is `<name> equ <value>`; a colon after `equ` is tolerated
  (`NAME equ: 100`), and `equ`/`EQU` is matched case-insensitively.
* `#define NAME VALUE` uses exactly three tokens.
* Constant values may be numeric literals or quoted character/string values.
  Quoted constants are primarily useful as data initializers; instruction
  operands that resolve a constant expect a numeric value.
* `$-label` size constants compute the byte size of a `.data` or `.rodata`
  variable label, including prior `times` allocations. The syntax must be
  exactly `$-label` with no spaces. The label must already exist in `.data` or
  `.rodata`.

```asm
section .data
    msg: db "hello", 0
    msg_len equ $-msg
```

Invalid constant format, duplicate names, or unknown labels used in a size
calculation exit with `CONSTANT_DECLARATION_ERROR` (`-3`).

### 3.2 Initialized data (`.data` and `.rodata`)

`.data` and `.rodata` accept initialized size specifiers only:

| Specifier | Bytes |
| :--- | :--- |
| `db` | 1 |
| `dw` | 2 |
| `dd` | 4 |
| `dq` | 8 |

Declarations use a label, colon, size specifier, and one or more
comma-separated values:

```asm
counter: dd 42
array:   dd 1, 2, 3, 4
msg:     db "hi", 0x0a
```

* Each comma-separated numeric value occupies one slot of the declared width
  and is written little-endian. Integers are range-checked against the width
  and signed values use two's-complement encoding.
* Quoted single- or double-character/string values are supported. In a
  multi-value declaration, a string expands to **one byte per character**
  regardless of the declared size specifier (so use `db` for strings), and
  can be mixed with numeric values on the same line.
* A single string initializer must fit the declared slot width; shorter
  strings are zero-padded.

#### `times`

A repeated declaration must have exactly the five-token shape

```asm
label: times <count> <size_specifier> <value>
```

For example:

```asm
buffer: times 10 db 0
vector: times 5 dd 0x01
```

`<count>` must be a positive numeric literal or integer constant. The total
allocation for one declaration is capped at `64 MiB`
(`Segment_Mapper.MAX_SECTION_BYTES`); larger or non-positive counts fail the
section format check.

### 3.3 Uninitialized data (`.bss`)

`.bss` accepts uninitialized size specifiers only:

| Specifier | Bytes |
| :--- | :--- |
| `resb` | 1 |
| `resw` | 2 |
| `resd` | 4 |
| `resq` | 8 |

Use either the reserve form or the `times` form:

```asm
buffer:  resd 8
scratch: times 5 dd 0
```

* Plain form: `<label>: resb|resw|resd|resq <count>`, where `<count>` is a
  positive numeric literal or integer constant.
* `times` form mirrors `.data`: `<label>: times <count> <size_specifier>
  <value>`. The trailing value is accepted for syntactic symmetry but is
  ignored; `.bss` memory is always zero-initialized.
* Invalid `.data`/`.rodata` declarations exit with `DATA_FORMAT_ERROR` (`-1`);
  invalid `.bss` declarations exit with `BSS_FORMAT_ERROR` (`-2`).

## 4. Registers, memory, and operand layout

### 4.1 General-purpose registers

The register file has 16 64-bit general-purpose registers in this fixed ID
order:

`rax` (0), `rbx` (1), `rcx` (2), `rdx` (3), `rsi` (4), `rdi` (5), `rbp` (6),
`rsp` (7), `r8` (8) through `r15` (15).

Recognized aliases map onto these parents:

| Width | Examples |
| :--- | :--- |
| 64-bit | `rax`, `r8`, `r15`, `rsi`, `rdi`, `rbp`, `rsp` |
| 32-bit | `eax`, `ebx`, `r8d`, `r15d`, `esi`, `edi`, `ebp`, `esp` |
| 16-bit | `ax`, `bx`, `r8w`, `r15w`, `si`, `di`, `bp`, `sp` |
| 8-bit low | `al`, `bl`, `r8b`, `r15b`, `sil`, `dil`, `bpl`, `spl` |
| 8-bit high | `ah`, `bh`, `ch`, `dh` (only for the first four parent registers) |

Register writes follow x86-64 partial-register rules:

* 64-bit writes replace all 64 bits.
* 32-bit writes replace the low 32 bits and zero-extend the upper 32 bits.
* 16-bit writes replace the low 16 bits and preserve the upper 48 bits.
* 8-bit writes replace the selected byte and preserve the other bytes. High
  byte writes target bits 8–15 of `rax`–`rdx`.

Each parent register also carries a signedness flag used when reading it back
through the bridge: writes with `signed=True` mark the parent signed, and a
read then converts the stored width back to a signed two's-complement integer.

FPU/vector register syntax (`xmm*`, `ymm*`) has no usable instructions in the
current implementation.

### 4.2 Flags

The C register file stores a 32-bit `rflags` value. The exposed individual
flags and their bit positions are:

| Flag | Bit | Meaning |
| :--- | :--- | :--- |
| `CF` | 0 | Carry |
| `PF` | 2 | Parity |
| `ZF` | 6 | Zero |
| `SF` | 7 | Sign |
| `TF` | 8 | Trap flag |
| `OF` | 11 | Overflow |

`Registers_Interface` reads them as booleans and can write raw flags,
exchange an arbitrary bit 0–31, or toggle `TF`. `get_state` emits flags in the
order `ZF`, `CF`, `SF`, `OF`, `PF`, `TF` after the 16 GPRs.

### 4.3 Memory addressing

`Data_Memory` uses 4 KB pages in a lazy 4-level page table (PML4 → PDPT → PD →
PT). Pages are allocated on write when page creation is enabled; reads into
unmapped memory fail. All integers in memory are little-endian.

Instruction memory operands use bracket expressions such as:

```asm
[msg]
[rax]
[rbx+4]
[rax+rcx*4+8]
[msg+16]
```

Inside the brackets:

* Terms are separated by `+` or `-` and may be general-purpose registers,
  register-times-scale terms (`reg*1`, `reg*2`, `reg*4`, `reg*8`), numeric
  literals, or labels/constants/data variables.
* A data variable name or data label resolves to its base memory address (or
  constant value); `.text` labels resolve to line indices and are intended
  for jump/call targets, not data addressing.
* Scales other than `1`, `2`, `4`, and `8` are rejected.
* The effective address is computed at execution time from current register
  contents.

Memory operands generally need a width. A `byte` (1), `word` (2), `dword`
(4), or `qword` (8) prefix supplies it explicitly:

```asm
mov byte [rax], 1
mov rax, qword [msg]
```

When an operand has no explicit size, the parser infers it from a register
operand on the other side when possible (for example `mov rax, [msg]` infers
8 bytes from `rax`). If neither operand supplies a width, the operand remains
unsized and validation fails.

### 4.4 Stack

The stack is a downward-growing region of 8-byte cells. The initial stack
pointer is `STACK_START = 0x7FFFFFFFE000` (segment constants use
`0x7FFFFFFFE000`). The loader initializes:

1. UTF-8 argument strings (each NUL-terminated, packed into 8-byte chunks).
2. Alignment padding so the final pointer block is 16-byte aligned.
3. An `envp` NULL qword.
4. An `argv` NULL qword.
5. One 8-byte pointer per argument.
6. The `argc` count.

`rsp` points at `argc` on entry; ascending memory holds the argument pointers,
argv NULL, envp NULL, and strings. The loader's default lower bound is
`stack_limit = 0x7FFF00000000`; bootstrap alignment/overflow failures report
`STACK_OVERFLOW` (`5`). Runtime `push`/`pop` in `Data_Memory` additionally
enforce its `STACK_LIMIT = 0xE000000000` and never allow `pop` when
`rsp >= STACK_START`.

## 5. Instructions

The instruction set is grouped in `INSTRUCTIONS` by functional unit:
`cpu` (syscalls), `data_path`, `alu`, and `fpu` (currently empty). A line is
dispatched to the group that registers the mnemonic, and operand counts must
match exactly.

### 5.1 CPU

| Instruction | Operands | Notes |
| :--- | :--- | :--- |
| `syscall` | 0 | Invokes `Syscall.syscall()` using `rax`, `rdi`, `rsi`, `rdx`. See [System calls](#7-system-calls). |

### 5.2 Data path

| Instruction | Operands | Behavior and constraints |
| :--- | :--- | :--- |
| `mov` | 2 | Copies source to destination. Destination must be a register or memory (never immediate). Memory-to-memory is rejected. Destination memory below `0x600000` is read-only. When both non-immediate operands have sizes, widths must match. Mixing a high-byte register (`ah`–`dh`) with a 64-bit/extended-byte form is rejected. Source may be immediate, register, or memory. |
| `lea` | 2 | Destination must be a register; source must be a bracketed memory expression. Writes the computed effective address without dereferencing memory. |
| `push` | 1 | Pushes an immediate, register, or memory value as one padded 8-byte stack cell. Values wider than 8 bytes are rejected; `rsp` decrements by 8 before the write. |
| `pop` | 1 | Pops an 8-byte stack cell and clears the popped slot. Destination may be a register or writable memory (not an immediate; memory below `0x600000` is rejected). `rsp` increments by 8. |
| `call` | 1 | Target must be a defined label. Pushes the current line index as an 8-byte value, then jumps to the label's line index. |
| `ret` | 0 | Pops an 8-byte line index and jumps there. |
| `jmp` | 1 | Unconditional jump to a label. |
| `je`, `jz` | 1 | Jump if `ZF == 1`. |
| `jne`, `jnz` | 1 | Jump if `ZF == 0`. |
| `jb`, `jc`, `jnae` | 1 | Jump if `CF == 1`. |
| `jnb`, `jnc`, `jae` | 1 | Jump if `CF == 0`. |
| `ja`, `jnbe` | 1 | Jump if `CF == 0 and ZF == 0`. |
| `jbe`, `jna` | 1 | Jump if `CF == 1 or ZF == 1`. |
| `jl`, `jnge` | 1 | Jump if `SF != OF`. |
| `jge`, `jnl` | 1 | Jump if `SF == OF`. |
| `jg`, `jnle` | 1 | Jump if `ZF == 0 and SF == OF`. |
| `jle`, `jng` | 1 | Jump if `ZF == 1 or SF != OF`. |
| `js` | 1 | Jump if `SF == 1`. |
| `jns` | 1 | Jump if `SF == 0`. |
| `jo` | 1 | Jump if `OF == 1`. |
| `jno` | 1 | Jump if `OF == 0`. |
| `jp`, `jpe` | 1 | Jump if `PF == 1`. |
| `jnp`, `jpo` | 1 | Jump if `PF == 0`. |

All jump targets are label tokens. A taken jump sets the control unit's
instruction index to the label's line index; untaken conditional jumps fall
through. Labels are skipped as no-op lines during execution.

### 5.3 ALU

ALU instructions are decoded by `ALU` and executed in C by `liboperations`.
Operands may be registers, memory, immediates, or resolved labels/constants as
allowed by their operand count and the common parser rules.

**Two-operand ALU instructions:**

| Instruction | Meaning |
| :--- | :--- |
| `cmp` | Compare (flags only; no result writeback) |
| `add`, `adc` | Add; add with carry |
| `sub`, `sbb` | Subtract; subtract with borrow |
| `and`, `or`, `xor` | Bitwise logical operations |
| `xchg` | Exchange the two operands |
| `shl`, `sal` | Shift left (aliases) |
| `shr`, `sar` | Logical / arithmetic shift right |
| `rol`, `ror` | Rotate left / right |
| `rcl`, `rcr` | Rotate through carry left / right |

**One-operand ALU instructions:**

| Instruction | Meaning |
| :--- | :--- |
| `inc`, `dec` | Increment / decrement |
| `not`, `neg` | Bitwise complement / two's-complement negation |
| `mul`, `imul` | Unsigned / signed multiply (single-operand form only) |
| `div`, `idiv` | Unsigned / signed divide (single-operand form only) |

Only the standard single-operand forms of `mul`, `imul`, `div`, and `idiv`
are supported; two- and three-operand `imul` forms are not. There is no
`test` instruction. `div`/`idiv` by zero produces
`BY_0_DIVISION_ERROR` (`15`). Arithmetic and logical operations update the
integer flags in the C register file; `cmp` updates flags without writing its
destination.

### 5.4 FPU

`functional_units/fpu.py` exists as a stub and `INSTRUCTIONS["fpu"]` is empty.
No floating-point instructions are available yet.

### 5.5 Invalid instructions and syntax

* Malformed line layout, bad operand syntax, wrong operand count, or invalid
  immediate width produce `INVALID_INSTRUCTION_SYNTAX` (`10`).
* Unrecognized mnemonics or unsupported/invalid execution paths produce
  `INVALID_OR_UNSUPPORTED_INSTRUCTION` (`14`).
* Empty instruction lines fetched at runtime produce `SOFTWARE_ERROR`
  (`109101`).
* Running past the end of the tokenized program without an exit produces
  `NO_EXIT_FOUND` (`13`).

## 6. Data memory and explicit initialization

`Segment_Mapper` writes all `.data`/`.rodata` bytes and zero-initializes
`.bss` through `Data_Memory.write_bytes` with page creation enabled. `.data`
and `.rodata` addresses begin at `0x600000` and `0x500000` respectively, and
each section increments its own address pointer for every slot. The C paging
engine supports arbitrary byte lengths (though the Python docstrings mention
common widths), crosses page boundaries correctly, and returns an error code
for unmapped reads or writes with page creation disabled. The Python bridge
raises `MemoryError` (`Segmentation Fault at ...`) on those failures and
requires `data` length to equal `size` when writing.

## 7. System calls

Syscall numbers follow the Linux x86-64 ABI. Programs place the syscall number
in `rax`, up to three arguments in `rdi`, `rsi`, and `rdx`, and execute
`syscall`.

```text
control_unit
     |
     v
Syscall.syscall()  (Python, bridges/syscall.py)
  ├─ reads rax/rdi/rsi/rdx through Registers_Interface
  ├─ translates simulated addresses <-> byte buffers via Data_Memory
  └─ calls libsyscall (C, via ctypes) for host I/O/fd/CSPRNG work
```

The C syscall module operates only on plain host byte buffers and real file
descriptors. It has no knowledge of simulated virtual addresses or paging;
Python translates between simulated memory and host buffers before and after
C calls. Supported numbers:

| Number | Name | Registers | Behavior |
| :--- | :--- | :--- | :--- |
| `0` | `read` | `rdi`=fd, `rsi`=address, `rdx`=size | Reads from a real fd into simulated memory. Returns the actual byte count in `rax`, or `-1`. A positive short read is zero-padded over the full requested region in simulated memory while still returning the actual count. |
| `1` | `write` | `rdi`=fd, `rsi`=address, `rdx`=size | Reads simulated memory and writes to a real fd. Returns the byte count in `rax`, or `-1`. If the debugger attached `Syscall.on_write` and `fd` is `1` or `2`, output is routed to the callback instead of the C writer. |
| `2` | `open` | `rdi`=path address, `rsi`=Linux `O_*` flags, `rdx`=mode | Reads a NUL-terminated path from simulated memory (one byte at a time, at most 4096 bytes) and opens a real host file inside the sandbox root. Returns a real fd in `rax`, or `-1`. |
| `3` | `close` | `rdi`=fd | Closes a real fd returned by `open`. Refuses `0`, `1`, and `2` with `-1`. Returns `0` on success, `-1` on error. |
| `60` | `exit` | `rdi`=status | Terminates execution immediately using the low 8 bits of `rdi` as the guest status. No `rax` result is written. |
| `318` | `getrandom` | `rdi`=address, `rsi`=size | Fills simulated memory with host CSPRNG bytes. Returns bytes written in `rax`, or `-1`. A short positive result is padded like `read`. |

### Descriptor and I/O limits

* FDs `0`, `1`, and `2` are stdin, stdout, and stderr. Other FDs are real host
  descriptors obtained from `open`; the simulator keeps no separate fd table.
* `read`, `write`, and `getrandom` reject negative sizes or sizes greater than
  `MAX_IO_SIZE` (`1 MiB`) by returning `-1`.
* `open` resolves paths against `open_root` (default: `realpath` of the
  interpreter process's current working directory). Relative paths are joined
  to that root; absolute paths are allowed only if their resolved real path
  remains inside the root. Empty paths and paths escaping the root via `..` or
  symlinks are rejected with `-1`. The resolved canonical path is passed to
  the C layer.
* On Linux, `open` uses host `open` with Linux `O_*` flags. On Windows, the C
  layer translates common Linux flag bits to the CRT `_open` flags.
* `getrandom` uses `getrandom(2)` on Linux, `BCryptGenRandom` on Windows, and
  `/dev/urandom` on other POSIX hosts.
* Syscall handler results (including `-1`) are written back to `rax` as a
  signed 64-bit value. An unknown syscall number returns
  `SyscallSignal.UNKNOWN` and the control unit terminates with
  `INVALID_SYSCALL` (`12`).
* There is no `errno` value; failures are reported only as `-1`.

### Exit code status reference

`ExitCode` is an `IntEnum` in `interpreter/exit_codes.py`. Its `__str__`
returns the member name, or `UNKNOWN_ERROR_<n>` for an unrecognized value.
`Control_Unit.run()` returns an `ExitCode` for interpreter/parse/runtime
failures or the guest's plain `int` status for `exit`.

| Code | Enum constant | Description |
| :--- | :--- | :--- |
| `-1000` | `IRRECOVERABLE_ERROR` | Critical unrecoverable runtime/state error; also returned by `Interpreter.run()` when loading failed. |
| `-3` | `CONSTANT_DECLARATION_ERROR` | Invalid constant declaration format or unusable size-calculation label. |
| `-2` | `BSS_FORMAT_ERROR` | Invalid `.bss` declaration or allocation. |
| `-1` | `DATA_FORMAT_ERROR` | Invalid `.data`/`.rodata` declaration or allocation. |
| `0` | `SUCCESS` | Successful completion/exit status. |
| `1` | `NO_START_LABEL` | Missing or invalid entry point (`global _start` / `_start:`). |
| `2` | `DUPLICATE_LABEL` | Duplicate label declaration. |
| `4` | `UNOPENABLE_FILE` | Source file could not be opened/read. |
| `5` | `STACK_OVERFLOW` | Initial stack construction exceeded the configured stack limit. |
| `10` | `INVALID_INSTRUCTION_SYNTAX` | Invalid instruction layout/operand syntax, wrong operand count, or data-path execution/validation error. |
| `11` | `RESERVED_KEYWORD_VIOLATION` | Label/name conflicts with a reserved keyword. |
| `12` | `INVALID_SYSCALL` | Unsupported or malformed system call. |
| `13` | `NO_EXIT_FOUND` | Program reached the end of its tokenized lines without terminating. |
| `14` | `INVALID_OR_UNSUPPORTED_INSTRUCTION` | Unrecognized mnemonic or unsupported/invalid execution path. |
| `15` | `BY_0_DIVISION_ERROR` | Division by zero. |
| `109101` | `SOFTWARE_ERROR` | Internal software/parsing invariant failure (for example an empty fetched line). |

For the CLI, non-debug runs exit the host process with `int(exit_code)` and
print the state unless `-q` is passed; negative internal values wrap modulo
256 at the OS process boundary on POSIX. See [CLI reference](cli.md) and
[Python API reference](api.md) for platform-facing exit behavior and state
formatting.
