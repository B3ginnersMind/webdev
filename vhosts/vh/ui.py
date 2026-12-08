"""Console output and user interaction."""
import sys
from pathlib import Path
from typing import NoReturn

LINE = "-" * 73


def header(title: str) -> None:
    """Print a section header."""
    print(f"\n{LINE}\n{title}\n{LINE}")


def info(msg: str) -> None:
    print(f"(i) {msg}")


def ok(msg: str) -> None:
    print(f"(ok) {msg}")


def warn(msg: str) -> None:
    print(f"(!) {msg}")


def abort(msg: str) -> NoReturn:
    """Print an error message and terminate the program."""
    print(f"(X) {msg}", file=sys.stderr)
    print("(X) Aborted.", file=sys.stderr)
    sys.exit(1)


def query_continue(prompt: str = "Continue?") -> None:
    """Ask the user: 'q' aborts the program, <Return> continues."""
    while True:
        try:
            answer = input(f"{prompt} [<Return> = continue, q = quit]: ")
        except (EOFError, KeyboardInterrupt):
            print()
            abort("No input received.")
        answer = answer.strip().lower()
        if answer == "q":
            abort("Cancelled by user.")
        if answer == "":
            return
        print("Please press <Return> to continue or enter q to quit.")


def show_file(path: Path) -> None:
    """Print the content of a text file."""
    print(f"----- content of {path} -----")
    try:
        print(path.read_text(encoding="utf-8", errors="replace").rstrip("\n"))
    except OSError as exc:
        warn(f"Cannot read {path}: {exc}")
    print(f"----- end of {path} -----")
