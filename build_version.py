"""The version of Kairos, read when it is built: 0.2 and how many commits there are up to this one.

So a newer main has a higher number, and the hub can tell that a runner is older than itself.
"""

import subprocess
from pathlib import Path


def version() -> str:
    count = ['git', 'rev-list', '--count', 'HEAD']
    try:
        done = subprocess.run(count, cwd=Path(__file__).parent, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):  # not from git: older than anything that is
        return '0.2.0'
    return f'0.2.{done.stdout.strip()}'
