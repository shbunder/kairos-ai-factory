"""Run by Claude Code before each read, search or glob of a challenger: it may look only in its own folder.

Claude Code asks this program with the tool's name and input on its input. A path is resolved the way the
system resolves it (`..` and links followed) before it is compared with the folder, so neither a `..` nor a
link to a file outside the folder gets through. Anything this cannot read is refused: it fails closed.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

REFUSED = 'A challenger reads only in its own folder.'
# The tool, and the input that names where it looks.
WHERE = {'Read': ('file_path',), 'Glob': ('path',), 'Grep': ('path',)}


def within(folder: Path, given: str) -> bool:
    """Is what the path names, once resolved, inside the folder? Relative paths start in the folder."""
    root = os.path.realpath(folder)
    target = os.path.realpath(folder / given if not os.path.isabs(given) else given)
    return target == root or target.startswith(root + os.sep)


def allowed(folder: Path, told: dict[str, Any]) -> bool:
    name = told.get('tool_name')
    if name not in WHERE:
        return False
    given = told.get('tool_input') or {}
    if name == 'Glob' and (
        '..' in Path(str(given.get('pattern', ''))).parts or os.path.isabs(str(given.get('pattern', '')))
    ):
        return False  # a pattern is joined to its folder: it may not climb out of it
    places = [given[key] for key in WHERE[name] if given.get(key)]
    if name == 'Read' and not places:
        return False
    return all(within(folder, str(place)) for place in places) if places else True


def main() -> None:
    folder = Path(sys.argv[1])
    try:
        ok = allowed(folder, json.load(sys.stdin))
    except Exception:
        ok = False
    if not ok:
        decision = {'permissionDecision': 'deny', 'permissionDecisionReason': REFUSED}
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', **decision}}))


if __name__ == '__main__':
    main()
