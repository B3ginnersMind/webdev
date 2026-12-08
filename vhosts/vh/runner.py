"""Running external commands."""
import shlex
import subprocess

from vh.ui import abort


def run_cmd(cmd: list[str], capture: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a command without a shell; print it first.

    capture=False lets the command talk to the terminal directly
    (needed for interactive tools like certbot).
    """
    print(f"$ {shlex.join(cmd)}")
    try:
        return subprocess.run(cmd, capture_output=capture, text=True, check=False)
    except FileNotFoundError:
        abort(f"Command not found: {cmd[0]}")


def print_output(result: subprocess.CompletedProcess[str]) -> None:
    """Print captured stdout and stderr of a finished command."""
    for stream in (result.stdout, result.stderr):
        if stream and stream.strip():
            print(stream.rstrip("\n"))
