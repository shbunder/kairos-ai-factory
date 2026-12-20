"""Run by Claude Code before each read, search or glob of a challenger: it may look only in its own folder.

Claude Code gives this program the tool's name and input, and the folder the session works in (`cwd`). It
allows a call only when it understands every part of it: a path, or the fixed beginning of a pattern, that
resolves to a place inside the folder, with `..` and links followed. Anything else is refused, such as a `~`
or a variable (neither is expanded here), a pattern that climbs out, an empty or missing path where the tool
would then look elsewhere, a tool or a field this does not know, and input it cannot read. When this program
itself fails, the answer is no too.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

REFUSED = 'A challenger reads only in its own folder.'
# The tools it may use, and every field of their input that this understands.
KNOWN = {
    'Read': {'file_path', 'offset', 'limit', 'pages'},
    'Glob': {'pattern', 'path'},
    'Grep': {
        'pattern',
        'path',
        'glob',
        'type',
        'output_mode',
        '-A',
        '-B',
        '-C',
        'context',
        '-n',
        '-i',
        'head_limit',
        'offset',
        'multiline',
    },
}
WILDCARDS = '*?[{'


def inside(folder: Path, place: str) -> bool:
    """Is what the path names, once resolved, inside the folder? Links are followed, and so is `..`."""
    root = os.path.realpath(folder)
    target = os.path.realpath(place)
    return target == root or target.startswith(root + os.sep)


def understood(text: object) -> bool:
    """A path or pattern this can resolve itself: text, not empty, with no `~` at its start or after a `/`,
    and no variable."""
    return isinstance(text, str) and text != '' and not re.search(r'(^|/)~|[$%]', text)


def _cwd(folder: Path, told: dict[str, Any]) -> str | None:
    """The folder the session works in, as Claude Code tells it: an absolute path, inside the folder."""
    cwd = told.get('cwd')
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) and inside(folder, cwd) else None


def _in(folder: Path, start: str, text: object) -> bool:
    """Whether a path, given from `start`, is understood and resolves inside the folder."""
    return understood(text) and inside(folder, os.path.join(start, str(text)))


def _pattern(folder: Path, start: str, pattern: object) -> bool:
    """Whether a glob, from `start`, may match only inside the folder: the part before its first wildcard, its
    directory, must be inside. A pattern that climbs (`..`) or is absolute is refused."""
    if not understood(pattern) or '..' in str(pattern).split('/') or str(pattern).startswith('/'):
        return False
    text = str(pattern)
    cut = min([at for char in WILDCARDS if (at := text.find(char)) >= 0], default=len(text))
    fixed = text[:cut] if cut == len(text) else text[: text.rfind('/', 0, cut) + 1]
    return inside(folder, start) if not fixed else _in(folder, start, fixed)


def _globs(folder: Path, start: str, text: object) -> bool:
    """A file filter of Grep: one or more patterns, separated by commas or spaces."""
    if not isinstance(text, str):
        return False
    pieces = [piece for piece in re.split(r'[\s,]+', text) if piece]
    return bool(pieces) and all(_pattern(folder, start, piece) for piece in pieces)


def _decide(folder: Path, told: Any) -> bool:
    if not isinstance(told, dict) or not isinstance(told.get('tool_input'), dict):
        return False
    name, given = told.get('tool_name'), told['tool_input']
    if name not in KNOWN or set(given) - KNOWN[name]:
        return False
    cwd = _cwd(folder, told)
    if cwd is None:
        return False
    if name == 'Read':
        return _in(folder, cwd, given.get('file_path'))
    start = (
        cwd  # where the search starts: its `path`, given from the working folder, or else the folder itself
    )
    if 'path' in given:
        if not _in(folder, cwd, given['path']):
            return False
        start = os.path.join(cwd, str(given['path']))
    if name == 'Glob':
        return _pattern(folder, start, given.get('pattern'))
    # Grep: its pattern is a regular expression, and names no place; its file filter does.
    if not isinstance(given.get('pattern', ''), str):
        return False
    return 'glob' not in given or _globs(folder, start, given['glob'])


def allowed(folder: Path, told: Any) -> bool:
    """Whether the call may go ahead. Never raises: whatever goes wrong here is a refusal."""
    try:
        return _decide(folder, told)
    except Exception:
        return False


def main() -> None:
    try:
        ok = allowed(Path(sys.argv[1]), json.load(sys.stdin))
    except Exception:
        ok = False  # no folder given, or input that is not JSON: refused
    if ok:
        return
    try:
        decision = {'permissionDecision': 'deny', 'permissionDecisionReason': REFUSED}
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', **decision}}), flush=True)
    except Exception:
        # Not even the refusal could be written: Claude Code then stops the call, which exit code 2 does.
        print(REFUSED, file=sys.stderr)
        sys.exit(2)


if __name__ == '__main__':
    main()
