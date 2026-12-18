"""The address of the repository a folder belongs to, as it may leave this machine."""

import re
import subprocess


def git(folder: str, *words: str) -> str:
    try:
        done = subprocess.run(['git', '-C', folder, *words], capture_output=True, text=True, timeout=3)
        return done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def origin(folder: str) -> str:
    """Without a name, password or token: those stand before the @, or after a question mark."""
    address = re.split(r'[?#]', git(folder, 'remote', 'get-url', 'origin'))[0]
    return re.sub(r'^([a-z][a-z0-9+.-]*://)?[^/]*@', r'\1', address, flags=re.IGNORECASE)
