"""Rendering the vhost templates.

Supported directives in template comments (the directive lines themselves
are removed from the output):

    # Omit following line if ${var} == none
    # if ${var} != none
    ...
    # endif ...

Placeholders ${var} are replaced with the given values; unknown
placeholders such as ${APACHE_LOG_DIR} are left untouched.
"""
import re
from pathlib import Path
from string import Template

from vh.config import is_none

_OMIT_RE = re.compile(r"^\s*#\s*Omit following line if \$\{(\w+)\}\s*==\s*none\b", re.IGNORECASE)
_IF_RE = re.compile(r"^\s*#\s*if \$\{(\w+)\}\s*!=\s*none\b", re.IGNORECASE)
_ENDIF_RE = re.compile(r"^\s*#\s*endif\b", re.IGNORECASE)


def _value(values: dict[str, str], name: str, path: Path, lineno: int) -> str:
    if name not in values:
        raise ValueError(f"{path}:{lineno}: unknown variable ${{{name}}}")
    return values[name]


def render_template(path: Path, values: dict[str, str]) -> str:
    """Evaluate the conditional comments and substitute the placeholders."""
    output: list[str] = []
    active: list[bool] = []  # stack of if-conditions
    skip_next = False
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if match := _IF_RE.match(line):
            active.append(not is_none(_value(values, match[1], path, lineno)))
            continue
        if _ENDIF_RE.match(line):
            if not active:
                raise ValueError(f"{path}:{lineno}: endif without if")
            active.pop()
            continue
        if not all(active):
            continue
        if skip_next:
            skip_next = False
            continue
        if match := _OMIT_RE.match(line):
            skip_next = is_none(_value(values, match[1], path, lineno))
            continue
        output.append(line)
    if active:
        raise ValueError(f"{path}: if without endif")
    return Template("\n".join(output) + "\n").safe_substitute(values)
