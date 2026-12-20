"""The version of Kairos, read when it is built: 0.2, how many commits there are up to this one, and the
commit itself. `.dirty` when the folder had changes that are not committed.

So a newer main has a higher number, and the hub can tell that a runner is older than itself. The commit
is what tells two builds with the same number apart, for example one made from a branch.
"""

import subprocess
from pathlib import Path


def _git(*args: str) -> str:
    done = subprocess.run(
        ['git', *args], cwd=Path(__file__).parent, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def version() -> str:
    try:
        count = _git('rev-list', '--count', 'HEAD')
        commit = _git('rev-parse', '--short=7', 'HEAD')
        dirty = _git('status', '--porcelain')
    except (OSError, subprocess.CalledProcessError):  # not from git: older than anything that is
        return '0.2.0'
    return f'0.2.{count}+{commit}{".dirty" if dirty else ""}'
