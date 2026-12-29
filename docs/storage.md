# Storage

`Storage` is a static-method utility class used by the parser and runner for
file I/O and JSON caching. It lives at
`interpreter/_src/helpers/storage.py` and is not re-exported from the top-level
`interpreter` package.

```python
from interpreter._src.helpers.storage import Storage
```

`Storage` does not manage one directory. It deliberately separates two roots
from `interpreter._paths`:

| Root | Value | Used by |
| :--- | :--- | :--- |
| `PROJECT_ROOT` | Directory found by walking up from the package until `pyproject.toml` is found (or the package's parent directory when installed as a wheel/tool) | `load_file`, `convert_to_json` |
| `CACHE_DIR` | A fresh temporary directory created per Python process, outside the package tree, removed at interpreter exit | `save_file`, `save_file_dictionary`, `load_file_lines`, `clean_cache` |

This split means source `.asm` files are read from the project/working project
root, while generated JSON intermediates live in an isolated writable
per-process cache. Installed packages (including read-only installations and
`uv tool` environments) do not need to write inside the package directory.

## Caching behavior

* `CACHE_DIR` is created once per process with a unique temporary directory
  prefixed `assembly-interpreter-cache-`.
* It is registered with `atexit` to be removed on normal process shutdown.
* The cache is per process, so one process's `Storage.clean_cache()` cannot
  delete another process's intermediate files.
* `save_file`, `save_file_dictionary`, and `load_file_lines` ensure the
  cache root exists before opening their target path; they do not create
  nested parent directories for a `file_name` that contains subdirectories.
* Files written by `Storage` are UTF-8 JSON, pretty-printed with `indent=4`.

## Method reference

Every method is a `@staticmethod`; `Storage` is never instantiated.

### `Storage.clean_cache() -> None`

Removes regular files from `CACHE_DIR` except `valid_instructions.json`.

* Missing cache directory: no-op.
* Subdirectories are left alone; only files are removed.
* `OSError` from a removal is caught and printed to stdout, and cleanup
  continues with the remaining entries.

The runner and `Interpreter` call `Storage.clean_cache()` before loading a new
program.

### `Storage.save_file(file_name: str, data) -> None`

Writes `data` as JSON to `CACHE_DIR/file_name`, overwriting an existing file.

* `file_name` must end with `.json`; otherwise a `ValueError` is raised:
  `File '<name>' must have a .json extension.`
* `data` may be any JSON-serializable value (the type hint documents
  `list[str] | list[list[str]]`, and the parser stores tokenized lines as
  nested lists).
* Parent directories are not created for nested names inside `file_name`;
  only the cache root is ensured.

```python
Storage.save_file("lines.json", ["mov eax, 1", "add eax, ebx"])
```

### `Storage.save_file_dictionary(file_name: str, data) -> None`

Writes `data` as JSON to `CACHE_DIR/file_name` only if no file with that name
exists yet.

* `file_name` must end with `.json`; otherwise `ValueError` is raised.
* If the target already exists, the call is a silent no-op and existing
  contents are preserved.
* Creates the cache root if needed.

```python
Storage.save_file_dictionary("settings.json", {"valid start": "_start", "alu": {}})
```

### `Storage.load_file(file_name: str) -> str`

Reads the text contents of `PROJECT_ROOT/file_name` as UTF-8.

* If the file does not exist (`FileNotFoundError`), prints a message to stdout
  and calls `sys.exit(ExitCode.UNOPENABLE_FILE)` (exit code `4`). The resulting
  `SystemExit` propagates to the caller.
* Other `OSError` errors are not caught.

```python
source = Storage.load_file("examples/hello.asm")
```

### `Storage.load_file_lines(file_name: str) -> list[str]`

Reads and decodes `CACHE_DIR/file_name` as JSON and returns the parsed value
(typically a `list[str]` written by `save_file` or `convert_to_json`).

* Ensures the cache root exists, then opens the requested file.
* Missing file: `FileNotFoundError` propagates.
* Invalid JSON: `json.JSONDecodeError` propagates.

```python
lines = Storage.load_file_lines("program.json")
```

### `Storage.convert_to_json(file_name: str) -> str`

Converts a source text file under `PROJECT_ROOT` into a cached JSON array of
cleaned lines and returns the new file's **name** (not its full path).

Steps:

1. Checks that `PROJECT_ROOT/file_name` exists; if not, prints the same error
   message and exits with `ExitCode.UNOPENABLE_FILE` (`4`).
2. Reads the source through `Storage.load_file(file_name)`.
3. Splits with `str.splitlines()`.
4. Strips comments with `Storage.strip_comment()` (trailing `;` comments are
   removed, but semicolons inside single- or double-quoted strings are kept).
5. Strips leading/trailing whitespace from each line.
6. Drops blank/comment-only lines.
7. Derives `<basename-without-extension>.json` using `os.path.splitext` on the
   basename, so `program.asm` becomes `program.json` and `my.program.asm`
   becomes `my.program.json` (all earlier dots are preserved).
8. Writes the resulting list to the cache through `Storage.save_file`.

```python
json_name = Storage.convert_to_json("program.asm")  # -> "program.json"
lines = Storage.load_file_lines(json_name)
```

`Storage.strip_comment(line)` is also available as a helper and only recognizes
simple quote toggling: it does not interpret backslash escapes inside quoted
strings. It returns the text before the first unquoted `;`.

### `Storage.get_raw_file_name(file_name: str) -> str`

Returns `os.path.basename(file_name)`.

## Typical parser flow

`Segment_Mapper.__init__` uses `Storage.convert_to_json` to create a cached
JSON listing of the `.asm` source, then `Storage.load_file_lines` to read it
back. Each cleaned line is tokenized and saved back to the cache with
`Storage.save_file`, giving later stages a tokenized line list while keeping the
original source file untouched.

```python
from interpreter._src.helpers.storage import Storage

json_name = Storage.convert_to_json("program.asm")
program_lines = Storage.load_file_lines(json_name)
```

## Error behavior summary

| Situation | Behavior |
| :--- | :--- |
| Non-`.json` filename passed to `save_file` / `save_file_dictionary` | `ValueError` |
| Missing source in `load_file` / `convert_to_json` | `SystemExit(ExitCode.UNOPENABLE_FILE)` |
| Missing cached JSON in `load_file_lines` | `FileNotFoundError` |
| Malformed JSON in `load_file_lines` | `json.JSONDecodeError` |
| Existing target in `save_file_dictionary` | No-op, existing file kept |
| Existing target in `save_file` | Overwritten |
| Cache cleanup remove error | Printed to stdout, cleanup continues |

## Tests

Storage tests live in `tests/storage_tests/`:

* `test_storage.py` uses `tmp_path` and `monkeypatch` to redirect `CACHE_DIR`
  and `PROJECT_ROOT`, covering normal paths, error paths, comment stripping,
  quoted semicolons, multi-dot filenames, and cleanup.
* `test_cache_location.py` verifies the default cache directory is outside the
  package tree, writable, and unique per process.

Run them with:

```bash
uv run pytest tests/storage_tests/ -v
```
