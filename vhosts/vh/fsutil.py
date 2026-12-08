"""Creating folders and files without overwriting anything."""
import shutil
from pathlib import Path

from vh.ui import abort, info, ok, query_continue, show_file

MAX_LISTED_ENTRIES = 30


def _set_owner_mode(path: Path, owner: str | None, mode: int) -> None:
    """chown owner:owner (if owner given) and chmod."""
    if owner is not None:
        shutil.chown(path, user=owner, group=owner)
    path.chmod(mode)


def describe(path: Path) -> str:
    """owner:group and permissions of a path, e.g. 'www-data:www-data 750'."""
    st = path.stat()
    return f"{path.owner()}:{path.group()} {st.st_mode & 0o7777:o}"


def ensure_dir(path: Path, owner: str, mode: int) -> bool:
    """Create a directory. If it exists, show it and ask. True if created."""
    if path.exists() or path.is_symlink():
        if not path.is_dir():
            abort(f"{path} exists but is not a directory.")
        info(f"Directory {path} already exists ({describe(path)}). Entries:")
        entries = sorted(path.iterdir())
        for entry in entries[:MAX_LISTED_ENTRIES]:
            print(f"    {entry.name}{'/' if entry.is_dir() else ''}")
        if len(entries) > MAX_LISTED_ENTRIES:
            print(f"    ... and {len(entries) - MAX_LISTED_ENTRIES} more")
        if not entries:
            print("    (empty)")
        query_continue("Use the existing directory unchanged?")
        return False
    path.mkdir(parents=True)
    _set_owner_mode(path, owner, mode)
    ok(f"Created directory {path} ({describe(path)})")
    return True


def _keep_existing(path: Path) -> None:
    info(f"File {path} already exists ({describe(path)}) and will not be overwritten.")
    show_file(path)
    query_continue("Keep the existing file and continue?")


def write_new_file(path: Path, content: str | bytes, owner: str | None, mode: int) -> bool:
    """Create a file only if it does not exist yet. True if created.

    If the file exists, its content is shown and the user is asked.
    """
    if path.exists() or path.is_symlink():
        _keep_existing(path)
        return False
    data = content.encode("utf-8") if isinstance(content, str) else content
    with path.open("xb") as handle:  # "x" guarantees nothing is overwritten
        handle.write(data)
    _set_owner_mode(path, owner, mode)
    ok(f"Created file {path} ({describe(path)})")
    return True


def copy_new_file(src: Path, dst: Path, owner: str | None, mode: int) -> bool:
    """Copy src to dst only if dst does not exist. True if copied."""
    return write_new_file(dst, src.read_bytes(), owner, mode)


def replace_own_file(path: Path, own_content: str, new_content: str, mode: int) -> bool:
    """Replace a file only if it still holds the content this program wrote.

    Any other content is shown and kept. True if the new content was written.
    """
    if not path.exists():
        return write_new_file(path, new_content, None, mode)
    if path.is_file() and path.read_text(encoding="utf-8", errors="replace") == own_content:
        path.write_text(new_content, encoding="utf-8")
        path.chmod(mode)
        ok(f"Replaced {path} (it held the HTTP version created by this program).")
        return True
    info(f"{path} was not created by this program run.")
    _keep_existing(path)
    return False
