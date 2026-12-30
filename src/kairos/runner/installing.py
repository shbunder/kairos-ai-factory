"""The hold of an install on this machine, and what the runner says back to it.

`scripts/install.py` and the runner are two programs of one person on one machine, and they talk through two
small files in the install's folder. No key is read or written here.

- `hold.json`, written by the install: when it began (`since`), and until when it still stands (`lease`). The
  install renews the lease every few seconds while it runs. Nothing new starts on this machine while the lease
  is in time, so a killed install stops holding by itself when its lease runs out.
- `status.json`, written by the runner while a hold stands: the sessions in a turn here, as the factory counts
  them (`busy`), and whether the factory answered (`answered`). The install switches once a status that came
  after its hold has nothing at work.

The runner also passes the hold to the factory in its report, so that the factory gives no new work here
either and says why on the ticket.
"""

import json
import time
from pathlib import Path
from typing import Any

HOLD = 'hold.json'
STATUS = 'status.json'
LIST = 50  # the most names of sessions at work that a status says


def folder() -> Path:
    """The install's folder: where `scripts/install.py` keeps its versions. Read at each call, so a test may
    change the home folder."""
    return Path.home() / '.local' / 'state' / 'kairos' / 'install'


def _number(value: Any) -> bool:
    return type(value) in (int, float)


def is_hold(value: Any) -> bool:
    """A hold as a runner reports it: its start and its lease, nothing else of any size."""
    return (
        type(value) is dict
        and len(value) <= 2
        and _number(value.get('since'))
        and _number(value.get('lease'))
    )


def request(now: float | None = None) -> dict[str, float] | None:
    """The hold that stands now, or None: no file, one that is not read, or one whose lease has run out."""
    now = time.time() if now is None else now
    try:
        told = json.loads((folder() / HOLD).read_text())
    except (OSError, ValueError):
        return None
    if not is_hold(told) or told['lease'] <= now:
        return None
    return {'since': float(told['since']), 'lease': float(told['lease'])}


def say_status(busy: list[str], answered: bool) -> None:
    """Writes what is at work here, as the factory counts it when `answered`, else as this runner sees it."""
    path = folder() / STATUS
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix('.new')
    fresh.write_text(json.dumps({'at': time.time(), 'answered': answered, 'busy': busy[:LIST]}))
    fresh.replace(path)  # one rename: the install never reads half of it
