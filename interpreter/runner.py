#!/usr/bin/env python3

import json
import os
import sys

from interpreter._src.clis.debug import DebugCLI
from interpreter._src.helpers.storage import Storage
from interpreter._src.parsing.control_unit import Control_Unit
from interpreter._src.parsing.debugger import Debugger
from interpreter._src.parsing.segment_mapper import Segment_Mapper
from interpreter.exit_codes import ExitCode

HELP_TEXT = """\
Usage: python main.py <path-to-assembly-file> [flags] [-- program-args...]

Flags:
  -d                    Force debugging mode ON (skips the interactive prompt).
  -s                    Strict mode: force debugging OFF and skip prompting
                        for the program's argv if none were supplied via --.
  -r, --num-rep <base>  Numeric base for the final-state printout: 2, 8, 10
                        (default), or 16. Same bases get_state()/to_json()
                        support in the Python API.
  -o, --output <path>   Export the final state as JSON to <path> (its parent
                        directory must already exist). Only written if the
                        interpreter didn't end on an irrecoverable error.
  -q, --quiet           Suppress the "CPU State Code" / "Final State" printout.
  -h, --help            Show this message and exit.
  --                    End of interpreter flags. Everything after the first --
                        is forwarded verbatim as argv to the simulated program.

Combined short boolean flags (such as -ds, -sq, -dq) and --option=value forms
(--num-rep=<base>, --output=<path>) are also supported.

Examples:
  python main.py program.asm
  python main.py program.asm -d -- arg1 arg2
  python main.py program.asm -s -- -d --help -- arg-after-dd
  python main.py program.asm -s -r 16 -o state.json
  python main.py program.asm -q -o state.json
"""

SHORT_BOOL_FLAGS = frozenset({"d", "s", "q"})
KNOWN_FLAGS = frozenset(
    {
        "-d",
        "-s",
        "-q",
        "--quiet",
        "-r",
        "--num-rep",
        "-o",
        "--output",
        "-h",
        "--help",
        "--",
    }
)


def _is_known_flag(token: str) -> bool:
    """Return True if token matches a recognized interpreter flag."""
    return (
        token in KNOWN_FLAGS
        or token.startswith(("--num-rep=", "--output="))
        or (
            token.startswith("-")
            and not token.startswith("--")
            and len(token) > 2
            and set(token[1:]).issubset(SHORT_BOOL_FLAGS)
        )
    )


def _has_asm_extension(file_path: str) -> bool:
    """Return True if file_path has a .asm extension, ignoring case."""
    return file_path.lower().endswith(".asm")


def main() -> None:
    """
    Main function to initialize and run the assembly interpreter.

    Requires an assembly file path as the first command-line argument (or prompts
    interactively only if the argument is omitted).

    CLI Usage:
        python main.py <path-to-assembly-file> [flags] [-- program-args...]

    Supported interpreter flags:
        -d, -s, -q/--quiet, -r/--num-rep <base>, -o/--output <path>, -h/--help
        -- ends interpreter flag parsing and forwards all remaining tokens
        verbatim to the simulated program.

    Author: João Carrilho Louro

    :return: None
    :rtype: None
    :requires: segment_mapper.py, control_unit.py, storage.py
    :example: python main.py /path/to/assembly_file.asm -s -- arg1 arg2
    :note: Ensure the assembly file exists at the specified path.
    """
    cli_tokens = sys.argv[1:]
    pre_dd = cli_tokens[: cli_tokens.index("--")] if "--" in cli_tokens else cli_tokens
    if "-h" in pre_dd or "--help" in pre_dd:
        print(HELP_TEXT)
        return

    file: str
    if len(sys.argv) < 2:
        file = get_file()
    else:
        first_arg = sys.argv[1]
        if first_arg == "--":
            print(
                "Error: expected <path-to-assembly-file> before '--'.",
                file=sys.stderr,
            )
            sys.exit(2)
        if first_arg.startswith("-") and not os.path.isfile(first_arg):
            print(
                f"Error: expected <path-to-assembly-file> before flags "
                f"(got '{first_arg}').",
                file=sys.stderr,
            )
            sys.exit(2)
        if not os.path.isfile(first_arg):
            print(
                f"Error: assembly file not found: '{first_arg}'.",
                file=sys.stderr,
            )
            sys.exit(2)
        file = first_arg
        if not _has_asm_extension(file):
            print(
                f"Error: file '{file}' does not have a .asm extension.",
                file=sys.stderr,
            )
            sys.exit(2)

    try:
        # flags is [debugging, strict_mode]
        flags, argv, num_rep, output_path, quiet = parse_args(sys.argv[2:])
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(2)

    argvcount: int = len(argv) if argv is not None else 0

    Storage.clean_cache()  # Clean cache before loading the program

    loader: Segment_Mapper = Segment_Mapper(file, argvcount, argv)
    if loader.exit_status != ExitCode.SUCCESS:
        code = (
            loader.exit_status.value if isinstance(loader.exit_status.value, int) else 1
        )
        sys.exit(code)

    # -d forces debugging ON directly. -s (without -d) forces it OFF
    # without prompting. If neither flag is present, fall back to the
    # interactive prompt.
    if flags[0]:
        debugging = True
    elif flags[1]:
        debugging = False
    else:
        debugging = is_debugging()

    cpu: Control_Unit = Control_Unit(loader)

    if debugging:
        debugger: Debugger = Debugger(cpu)
        try:
            with open(file, encoding="utf-8") as source_file:
                debugger.attach_source(source_file.read())
        except OSError:
            pass  # debugger falls back to the parsed lines
        debug_cli: DebugCLI = DebugCLI(debugger)
        debug_cli.run()
    else:
        exit_code: ExitCode = cpu.run()
        state: dict[str, int | str] = cpu.get_state("all", num_rep)
        if not quiet:
            print(f"CPU State Code: \n {exit_code}")
            print(f"Final State: \n {state}")

        if output_path is not None:
            export_state(output_path, state, exit_code)

        # Surface the interpreter's runtime exit status to the host process.
        # Without this, failures (bad instruction, divide by zero, guest exit
        # status, ...) are only printed and the CLI still exits 0.
        sys.exit(int(exit_code))


def get_file() -> str:
    """
    Prompt the user until a path to an existing .asm file is provided.

    :return: The validated file path
    :rtype: str
    """
    while True:
        file_path = input("Enter the full path to the assembly file: ").strip()
        if file_path and valid_file(file_path):
            return file_path


def valid_file(file_path: str) -> bool:
    """
    Check if the provided file path points to an existing .asm file.

    :param file_path: Path to the file to be checked
    :type file_path: str
    :return: True if the file exists and has a .asm extension, False otherwise
    :rtype: bool
    """
    if not os.path.isfile(file_path):
        print("File not found. Please try again.\n")
        return False
    if not _has_asm_extension(file_path):
        print(f"File '{file_path}' does not have a .asm extension. Please try again.\n")
        return False
    return True


def get_args() -> list[str] | None:
    """
    Get command line arguments from user input.

    :return: List of command line arguments or None
    :rtype: list[str] | None
    """
    user_input: str = input(
        "Enter command-line arguments separated by spaces (or press Enter for none): "
    )
    args: list[str] = user_input.split() if user_input.strip() else []
    return args if args else None


def parse_args(
    args_list: list[str],
) -> tuple[list[bool], list[str] | None, int, str | None, bool]:
    """
    Parse command line flags for the runner and collect program arguments after '--'.

    '--' follows POSIX end-of-flags semantics: every token after the first '--'
    is forwarded verbatim to the simulated program without flag parsing.

    :param args_list: List of command line tokens following the assembly file path
    :type args_list: list[str]
    :return: A tuple of (seen_flags [debugging, strict_mode], the simulated
        program's argv or None, the numeric base to print/export state in,
        the output JSON path or None, and whether -q/--quiet was given)
    :rtype: (list[bool], list[str] | None, int, str | None, bool)
    :raises ValueError: If an unknown option or unexpected positional argument
        appears before '--'.
    """
    seen_args: list[bool] = [False, False]  # [debugging, strict_mode]
    parsed_args: list[str] = []
    saw_double_dash = False
    num_rep: int = 10
    output_path: str | None = None
    quiet: bool = False

    i = 0
    while i < len(args_list):
        arg = args_list[i]

        if arg == "--":
            saw_double_dash = True
            parsed_args = args_list[i + 1 :]
            break

        if arg == "-d":
            seen_args[0] = True
        elif arg == "-s":
            seen_args[1] = True
        elif arg in ("-q", "--quiet"):
            quiet = True
        elif (
            arg.startswith("-")
            and not arg.startswith("--")
            and len(arg) > 2
            and set(arg[1:]).issubset(SHORT_BOOL_FLAGS)
        ):
            for flag in arg[1:]:
                if flag == "d":
                    seen_args[0] = True
                elif flag == "s":
                    seen_args[1] = True
                elif flag == "q":
                    quiet = True
        elif arg in ("-r", "--num-rep") or arg.startswith("--num-rep="):
            if arg.startswith("--num-rep="):
                raw = arg.split("=", 1)[1]
                if not raw:
                    print(
                        "--num-rep requires a value (2, 8, 10, or 16). "
                        "Defaulting to 10."
                    )
                    i += 1
                    continue
            elif i + 1 >= len(args_list) or _is_known_flag(args_list[i + 1]):
                print(f"{arg} requires a value (2, 8, 10, or 16). Defaulting to 10.")
                i += 1
                continue
            else:
                i += 1
                raw = args_list[i]

            try:
                candidate = int(raw)
                if candidate in (2, 8, 10, 16):
                    num_rep = candidate
                else:
                    print(
                        f"{candidate} is not a supported numeric base "
                        "(2, 8, 10, 16). Defaulting to 10."
                    )
            except ValueError:
                print(f"'{raw}' is not a valid integer for {arg}. Defaulting to 10.")
        elif arg in ("-o", "--output") or arg.startswith("--output="):
            if arg.startswith("--output="):
                val = arg.split("=", 1)[1]
                if val:
                    output_path = val
                else:
                    print(f"{arg} requires a destination path. Output export skipped.")
            elif i + 1 >= len(args_list) or _is_known_flag(args_list[i + 1]):
                print(f"{arg} requires a destination path. Output export skipped.")
                i += 1
                continue
            else:
                i += 1
                output_path = args_list[i]
        else:
            raise ValueError(
                f"Unknown option or unexpected argument: '{arg}'. "
                "Put program arguments after '--'."
            )
        i += 1

    # Prompt interactively only when neither '--', program args, nor -s was given.
    if not saw_double_dash and not parsed_args and not seen_args[1]:
        final_args: list[str] | None = get_args()
    else:
        final_args = parsed_args if parsed_args else None

    return seen_args, final_args, num_rep, output_path, quiet


def is_debugging() -> bool:
    """
    Verifies if the program should be run in debugging mode.

    :return: True if debug is wanted, False otherwise
    :rtype: bool
    """
    while True:
        answer: str = input("Run debugging mode? (yes/no): ").strip().lower()
        match answer:
            case "yes":
                return True
            case "no":
                return False
            case _:
                continue


def export_state(path: str, state: dict[str, int | str], exit_code: ExitCode) -> None:
    """
    Exports the final state to a JSON file at the given path, mirroring
    Interpreter_x86.to_json()'s behavior: only writes if the parent
    directory already exists, and skips (with a message) if the
    interpreter's exit code indicates an irrecoverable error.

    :param path: Full destination file path for the exported JSON
    :type path: str
    :param state: The state dict to export (as returned by Control_Unit.get_state)
    :type state: dict[str, int | str]
    :param exit_code: The ExitCode returned by cpu.run()
    """
    if exit_code == ExitCode.IRRECOVERABLE_ERROR:
        print("Interpreter ended on an irrecoverable error! Export skipped.")
        return

    parent_dir = os.path.dirname(path)
    if parent_dir and not os.path.isdir(parent_dir):
        print(f"Invalid output path! Parent directory does not exist: {parent_dir}")
        return

    try:
        with open(path, "w", encoding="utf-8") as file:
            json.dump(state, file, indent=4)
    except OSError as exc:
        print(f"Failed to export state to {path}: {exc}", file=sys.stderr)
        return
    print(f"State exported to {path}")


if __name__ == "__main__":
    main()
