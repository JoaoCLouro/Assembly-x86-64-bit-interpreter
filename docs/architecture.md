# Architecture

The interpreter is a hybrid Python/C system. Python owns everything that is
easier to express at a high level — source loading, tokenizing, validation,
instruction decoding, control flow, the data path, and debugging. Compiled C
extensions own fixed-layout machine state and primitive operations: registers
and flags, paged memory, integer ALU operations, and host syscall wrappers.
A thin `ctypes` bridge layer connects the two.

## Responsibility split

### Python

| Area | Modules | Responsibilities |
| :--- | :--- | :--- |
| Packaging and paths | `interpreter/_paths.py`, `interpreter/__init__.py`, `interpreter/exit_codes.py` | Locate the project root, create a per-process cache directory, resolve compiled extensions, export `Interpreter` and `ExitCode` |
| CLI | `interpreter/runner.py` | Validate the supplied `.asm` path, parse flags and guest arguments, prompt when needed, run the loader and CPU/debugger, print or export final state, propagate exit status |
| Public API | `interpreter/interpreter.py` | `Interpreter_x86` (`Interpreter`) wrapper: load, run, inspect state, export JSON, clean up |
| Storage | `interpreter/_src/helpers/storage.py` | Source text loading, comment stripping, JSON caching, cache cleanup |
| Mapping | `interpreter/_src/parsing/segment_mapper.py`, `patter_matching_helpers.py` | Validate sections and declarations, resolve constants and labels, map data into memory, initialize the stack, enforce entry point and limits |
| Decoding | `interpreter/_src/parsing/instruction_parser.py` | Parse instruction layout, size prefixes, registers, immediates, labels, constants, and memory expressions into `Operand` objects |
| Control flow | `interpreter/_src/parsing/control_unit.py` | Fetch tokenized lines, dispatch functional units, manage `rip`, classify runtime errors, expose `get_state` |
| Functional units | `interpreter/_src/functional_units/` | `ALU` (calls C), `Data_Path` (register/memory/jumps/call/ret), `FPU` stub, shared ctypes structs |
| Bridges | `interpreter/_src/bridges/` | `Registers_Interface`, `Data_Memory`, and `Syscall` wrappers around native libraries |
| Debugger | `interpreter/_src/parsing/debugger.py`, `interpreter/_src/clis/debug.py` | Command parser, execution stepping, breakpoints, register/memory inspection, plain REPL, Textual TUI |

### C

| Extension | Sources | Responsibilities |
| :--- | :--- | :--- |
| `libmmu` | `execution/src/memory_eng.c`, `include/memory_eng.h` | Opaque page-table state, lazy 4-level paging, 4 KB pages, byte/size reads and writes |
| `libregisters` | `execution/src/registers.c`, `include/registers.h` | 16 x 64-bit general-purpose registers with aliased sub-registers, per-register signedness metadata, 32-bit RFLAGS |
| `liboperations` | `execution/src/operations.c`, `include/operations.h` | `Info` execution context, opcode enum/dispatch table, integer ALU implementations and RFLAGS updates |
| `libsyscall` | `execution/src/syscall.c`, `include/syscall.h` | Host `read`, `write`, `open`, `close`, `getrandom` on plain host buffers and real file descriptors |

The C layer has no knowledge of assembly text, labels, simulated virtual
addresses (except the paged-memory engine itself), or parsing. The Python
bridges translate between those worlds. See [C engine](c_engine.md) and
[Python ↔ C bridges](integration.md).

## Execution pipeline

```text
.asm source file
      │
      ▼
Storage.convert_to_json ──► cached JSON list of cleaned source lines
      │
      ▼
Segment_Mapper
  ├─ tokenize each line (Storage.save_file overwrites the cache JSON)
  ├─ find `global _start` / `_start:` entry
  ├─ collect labels (line indices) and constants
  ├─ validate and write .rodata/.data/.bss through Data_Memory
  ├─ initialize argc/argv stack layout
  └─ record parser failures in loader.exit_status
      │
      ▼
Control_Unit (stores references to loader state)
      │
      ├── non-debug: run() loop
      │      fetch line at rip
      │      ├─ label → no-op
      │      └─ instruction → Instruction_Parser → Operand(op1, op2)
      │             ├─ cpu        → Syscall bridge
      │             ├─ data_path  → Data_Path (Registers_Interface / Data_Memory)
      │             ├─ alu        → ALU → liboperations
      │             └─ fpu        → FPU (no instructions registered)
      │
      └── debug: Debugger wraps Control_Unit for step/breakpoint execution
             │
             ▼
get_state(section, base) / to_json(path, base)
```

## Phase 1: loading and mapping

1. **Storage conversion.** `Storage.convert_to_json` reads the source (under
   `PROJECT_ROOT`, or an absolute path), strips `;` comments outside quotes,
   trims lines, drops blank/comment-only lines, and writes a JSON list into
   the per-process cache. `Segment_Mapper` then reads that JSON, tokenizes
   each line with `TOKENS_PATTERN`, filters comma/space-only tokens, and saves
   the tokenized nested list back to the cache. See [Storage](storage.md).
2. **Entry point and labels.** `Segment_Mapper._load_text` scans for the
   `global _start` / `_start:` entry, sets `rip` to the line after the
   `global _start` declaration, and walks `.text` to record code labels as
   line indices. `Control_Unit.run()` increments `rip` once before the first
   step, so execution begins at the instruction after the `_start:` label.
   Duplicate labels and reserved names fail during this pass. `.text` has no
   machine-code bytes and no entry in the memory page table.
3. **Sections and symbols.** The mapper walks the tokenized program:
   * `.rodata` starts at `0x500000`, `.data` at `0x600000`, `.bss` at
     `0x700000`, each growing upward.
   * `db`/`dw`/`dd`/`dq` declarations in `.rodata`/`.data` allocate and write
     initialized bytes. `.bss` uses `resb`/`resw`/`resd`/`resq`, or the
     `times` form with a trailing value that is ignored and zeroed.
   * `equ`/`EQU` and `#define` constants are stored in a separate `constants`
     map; `$-label` size constants resolve against `.data`/`.rodata`
     labels.
   * Names are validated against a `[A-Za-z_][A-Za-z0-9_]*` pattern and
     reserved size/specifier words.
   * Each declared allocation is capped at `64 MiB`
     (`Segment_Mapper.MAX_SECTION_BYTES`).
4. **Stack setup.** The loader sets `rsp` to `STACK_START`
   (`0x7FFFFFFFE000`), pushes UTF-8 argument strings, aligns the final
   pointer block to 16 bytes, then pushes an `envp` NULL, an `argv` NULL,
   one 8-byte pointer per argument, and `argc`. The loader's default
   `stack_limit` is `0x7FFF00000000`; initialization overflow reports
   `STACK_OVERFLOW`.
5. **Error capture.** `_load_program` runs before the loader's `try` block,
   so storage conversion/source errors propagate or exit there. `SystemExit`
   from `_load_text`, stack initialization, and section parsing is captured
   into `loader.exit_status`; a successful mapping leaves `ExitCode.SUCCESS`.

### Memory model

`.data`, `.rodata`, and `.bss` live in the C paged memory table accessed
through `Data_Memory`. The C engine uses 4 KB pages reached through four
levels of 512-entry tables (PML4 → PDPT → PD → PT), indexing 48 address bits
as `9/9/9/9/12`. Writes with page creation enabled allocate missing levels and
pages; reads never create pages. Python accesses memory as raw bytes and
performs little-endian integer encoding/decoding at the edges.

`Data_Memory` also implements the runtime stack with fixed 8-byte cells,
growing downward from `STACK_START` and refusing pushes below its
`STACK_LIMIT` (`0xE000000000`) or pops at/above `STACK_START`.

## Phase 2: decoding and execution

`Control_Unit` owns the functional-unit instances, bridges, label/constant
maps, and the 0-based `rip` index into the tokenized line list. `run()`
increments `rip` before the first `_step`, skipping the `_start:` label line
so the first fetch is the first instruction after `_start:`.

For each step:

1. **Fetch.** Empty lines raise `SOFTWARE_ERROR`. A single-token label line
   present in the label table is a no-op. Otherwise the first token must be a
   valid instruction name from `INSTRUCTIONS`.
2. **Decode.** `Instruction_Parser` validates the line's operand shape and
   count, extracts optional size keywords and operands, resolves registers to
   parent ordinals, immediates to integers, labels/constants/variables to
   addresses/values, and memory expressions to effective addresses using
   current register values. It infers an unsized memory operand's width from
   a register counterpart and checks immediate ranges.
3. **Dispatch.** The control unit selects the functional unit recorded for
   the mnemonic:
   * `"cpu"`: only `syscall`; `Syscall.syscall()` reads `rax`, `rdi`, `rsi`,
     `rdx`, dispatches, and writes results back to `rax`. Unknown numbers
     become `INVALID_SYSCALL`.
   * `"alu"`: `ALU` cleans its C `Info`, writes the opcode index and operand
     metadata, and calls `dispatch` in `liboperations`. Return code `1`
     becomes `ZeroDivisionError` (`BY_0_DIVISION_ERROR`); `2` becomes
     `NameError` (`INVALID_OR_UNSUPPORTED_INSTRUCTION`).
   * `"data_path"`: `Data_Path` validates and executes `lea`, `mov`, `push`,
     `pop`, `call`, `ret`, `jmp`, and conditional jumps. Jump/call targets are
     `.text` labels; `call` pushes the current line index and `ret` pops it.
   * `"fpu"`: the class exists but `INSTRUCTIONS["fpu"]` is empty.
4. **Loop.** The control unit updates `rip` when a branch/call/return returns
   a target. A plain increment happens at the end of `_step`. Reaching the
   end of the line list raises `NO_EXIT_FOUND` unless a guest `exit` syscall
   or other termination ended execution first.

### Runtime error mapping

`Control_Unit` translates errors into `ExitCode` outcomes instead of letting
Python exceptions escape:

| Condition | Result |
| :--- | :--- |
| Parser validation (`SyntaxError`/`ValueError`) or wrong operand count | `INVALID_INSTRUCTION_SYNTAX` (10) |
| Unknown instruction, invalid ALU result path, `NameError` from ALU | `INVALID_OR_UNSUPPORTED_INSTRUCTION` (14) |
| Data-path `RuntimeError`/`NotImplementedError`/`SyntaxError`/`MemoryError` | `INVALID_INSTRUCTION_SYNTAX` (10) |
| ALU division by zero | `BY_0_DIVISION_ERROR` (15) |
| Unknown syscall number | `INVALID_SYSCALL` (12) |
| Empty tokenized line | `SOFTWARE_ERROR` (109101) |
| End of tokenized lines without termination | `NO_EXIT_FOUND` (13) |
| `CPUException` | `IRRECOVERABLE_ERROR` (-1000) and a printed message |
| `CPUExit` | Returned as its code |
| `SystemExit` from guest `exit` | Returned as the guest status (low 8 bits) |
| `SystemExit` carrying an `ExitCode` | Returned as that code and printed |

Some parser/runtime failures print a diagnostic as they occur. Plain guest
exit statuses are returned as `int` without extra state output from the
control unit.

## State inspection and export

`Control_Unit.get_state(section, num_rep=16)` returns a flat dictionary:

* `"rodata"`, `"data"`, `"bss"`: declared variables read as signed
  little-endian integers at their declared byte width. Variables are fetched
  concurrently across up to `os.cpu_count()` threads while preserving
  declaration order in the result.
* `"registers"`: `rax`–`r15` in the fixed order `rax, rbx, rcx, rdx, rsi,
  rdi, rbp, rsp, r8`–`r15`, followed by `ZF`, `CF`, `SF`, `OF`, `PF`, `TF`.
* `"all"`: merges `rodata`, `data`, `bss`, and `registers` in that order.

Base `10` returns plain `int` values; `2`, `8`, and `16` return prefixed
strings (`0b`, `0o`, `0x`). Negative values are masked to their
two's-complement width before non-decimal formatting. Unsupported bases or
unknown section names raise `ValueError`. Both the public wrapper and CLI use
this method to print state and write JSON (`indent=4`). See
[Python API](api.md) and [CLI](cli.md).

## Debugger layers

`Debugger` wraps a `Control_Unit` and does not own program loading or native
resources. It exposes command parsing (`parse`, `submit`), execution controls
(`step`, `run_chunk`, `continue_execution`), data fetching (`read_registers`,
`examine_memory`, `source_lines`), breakpoints, and captured program output.
The plain `repl()` and Textual `DebugCLI` are front ends over those methods.
`attach_source()` maps original source lines to decoded instructions and
compacts the display by stripping comments and blank lines, keeping displayed
line numbers aligned with breakpoints and stop messages. Program stdout and
stderr are intercepted separately through `Syscall.on_write` so debugger styles
and panels can route them without writing directly to the terminal. See
[Debugger](debugger.md).

## Build and packaging

`pyproject.toml` declares the `Assembly-Interpreter` distribution and builds
four Python extension modules (`interpreter._src.lib.libmmu`,
`libregisters`, `liboperations`, `libsyscall`) with `setuptools` during
`uv sync`, editable installs, and wheel builds. Sources and headers are
included as package data. `interpreter/_paths.py` resolves each extension
through `importlib.util.find_spec` (falling back to `.so`/`.pyd`/`.dylib`
files in `interpreter/_src/lib/`) and creates the per-process cache directory.
The root `Makefile` is a separate legacy path that builds `.so` shared
libraries `libreg.so`, `libmmu.so`, `liboperations.so`, and `libscl.so` plus
pure C test binaries. See [C engine](c_engine.md) and
[Testing guide](testing_guide.md).
