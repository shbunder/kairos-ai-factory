"""The version of Kairos, read when it is built: 0.2, how many commits there are up to this one, and the
commit itself. `.dirty` when a file git tracks has changes that are not committed. Files git does not track
do not count: uv leaves one in its own checkout of a git install, and that is not a change to Kairos.

So a newer main has a higher number, and the hub can tell that a runner is older than itself. The commit
is what tells two builds with the same number apart, for example one made from a branch.

The commit has a `g` in front, as `git describe` writes it. uv reads a local version of digits alone as a
number and drops its leading zeros: a commit such as 0528704 would become 528704, and the version would no
longer name its commit (KAI-256). With a letter in front, uv keeps it as it is.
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
        dirty = _git('status', '--porcelain', '--untracked-files=no')
    except (OSError, subprocess.CalledProcessError):  # not from git: older than anything that is
        return '0.2.0'
    return f'0.2.{count}+g{commit}{".dirty" if dirty else ""}'
