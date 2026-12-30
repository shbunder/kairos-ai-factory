"""The address of the repository a folder belongs to, as it may leave this machine."""

import re
import subprocess

# From here to the end of `nameless` is the same as in src/kairos/address.py. A test holds them together.
FOLDER = r'(?:file://)?/(?!/)'  # on the machine itself; an @ in it is only a sign
HOST = r'(?:\w[\w.-]*|\[[0-9a-f:.]+\])'
# The user `git` is no secret, and some servers have an @ in the name of a repository.
GIT = rf'(?:ssh://git@{HOST}(?::\d+)?/|git@{HOST}:(?:[^@/:][^@/]*)?/)'
WAYS = r'(https?|ssh|git|git\+ssh|ssh\+git|ftps?)'


def nameless(address: str) -> str:
    """Without all that can stand for a person or a secret: what is before the last @, and after a ? or #.
    Empty when nobody can tell which part that is."""
    whole = address.strip()
    plain = re.split(r'[?#]', whole)[0]
    if re.match(FOLDER, plain, re.IGNORECASE):
        return plain
    if re.match(GIT, plain, re.IGNORECASE):
        return re.sub('git@', '', plain, count=1, flags=re.IGNORECASE)
    if '@' in whole[len(plain) :]:
        return ''
    before, at, rest = plain.rpartition('@')
    way = re.match(rf'{WAYS}:(?=[/:])', before, re.IGNORECASE)
    return f'{way[1]}://{rest}' if way else rest if at else plain


def git(folder: str, *words: str, wait: float = 3) -> str:
    """What git answers, or nothing when it takes longer than `wait` seconds. A session waits for start.py, so
    the limit is short; a program that holds nobody up gives more."""
    try:
        done = subprocess.run(['git', '-C', folder, *words], capture_output=True, text=True, timeout=wait)
        return done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def origin(folder: str, wait: float = 3) -> str:
    return nameless(git(folder, 'remote', 'get-url', 'origin', wait=wait))
