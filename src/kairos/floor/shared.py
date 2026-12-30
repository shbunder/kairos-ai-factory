"""What the parts of the floor share: the constants, the session and the lock on a project."""

import json
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from kairos import hearing, spoken, tickets
from kairos.errors import missing
from kairos.store import Row, Store, new_id, now

ON = tickets.LATELY  # a machine seen this many seconds ago is on, and has reported lately


# At work, or about to be: it has a place on its machine. One that is `waiting` for a person gave its place
# up. When it hears from that person it is `held` until there is a place again.
AT_WORK = ('queued', 'starting', 'working')


OVER = ('ended', 'failed')


UNHEARD = 'Said about this ticket before, and no session heard it yet:'


MAYBE_HEARD = (
    'Said about this ticket before. An earlier session may have heard this, and done it. See whether it was'
    ' done before you do it:'
)


TOLD_AGAIN = (
    'You may have been told this before, and have done it: the machine restarted meanwhile. See where you'
    ' were before you do it.'
)


AWAY = (
    'What it does goes on outside its machine, or may go on, and Kairos cannot see that now. So it keeps its'
    ' ticket. Look at {where}. When you see there that it is over, press Stop.'
)


RESTARTED = 'The machine restarted while you worked. See where you were, and go on.'


LAGS = 2.0  # an agent's own list of sessions may be this many seconds behind


DAY = 86400.0  # the ceiling on sessions per day counts this many seconds back


MOST = 700  # signs of what others said or chose, in one line of news


LAST = 40  # lines of news of each side: members, guests, and all others


# Limits on what a machine says and what the hub keeps of it. A word that is read is cut, and the cut says so.
# A name, a folder or a list that is too large, or of the wrong type, is left out, or the report is refused.
LOG = 20000  # signs of one line of a session's conversation, and of what a session said last


FINDINGS = 60000  # signs of what a challenger found in all: they reach the orchestrator whole, up to this


NAME = 200  # signs of a name, a version, a kind, a branch, an id or a state a machine gives


FOLDER = 1000  # signs of a folder or a repository address a machine gives


MANY = 100  # names a machine may list: its agents and its repositories


SEEN = 200  # sessions a machine may list in one report: more and the report is refused


# The documents of what each kind of session is told: beside the package, in kairos/roles.
ROLES = Path(__file__).parent.parent / 'roles'


# Why a session failed, as its runner says it. Only a reason that passes may be tried again. The owner's
# Try again does that for any of them; Kairos does it by itself only for a session that could not run (see
# `could_not_run` in floor/rules.py). The others say what to do instead.
# `program`: its machine lacks a program that it told the hub it has.
FAILED_FOR = ('sign_in', 'plan', 'setting', 'program', 'machine', 'restart', 'crash', 'other')


# The causes that can pass by themselves: the machine went away, its runner restarted, or the program crashed.
# A used-up plan, a missing sign-in and a wrong setting do not pass by themselves.
RETRY_PASSES = ('machine', 'restart', 'crash')


# A session that could not run for one of RETRY_PASSES is started again by Kairos, on the same ticket and with
# the same role, after a pause that grows: RETRIES times at most, in one phase of the ticket (see rules.py).
# One that ended without a result and without such a cause is followed by one more only.
RETRIES = 3
PAUSES = (60.0, 300.0, 900.0)  # seconds to wait before the 1st, 2nd and 3rd try again
HELD_FOR = 1800.0  # seconds the orchestrator may be held back from a ticket before the owner is asked
CHOOSE_FOR = 1800.0  # seconds the orchestrator has to choose after a third failure, then the owner is asked

MISSING = 'missing'  # why a session ends that says its machine lacks a program: it ended, it did not fail


def _fits(value: Any, limit: int) -> bool:
    return type(value) is str and len(value) <= limit


def _named(value: Any, limit: int) -> str:
    """A word a machine gives, kept as it is when it is text no longer than `limit`. Any other value is left
    out: it is '' here, and the page does not show it."""
    return value if _fits(value, limit) else ''


def _sized(fits: Callable[[Any], bool], limit: int) -> Callable[[Any], bool]:
    """A list or a dict has no length of its own: what it holds, as JSON, is no longer than `limit`."""
    return lambda value: fits(value) and len(json.dumps(value)) <= limit


def session(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM sessions WHERE id = ?', id)
    if row is None:
        raise missing('That session')
    return row


RAISE = 'The owner can raise the number in the project settings.'


GO_ON, STOP = 'Go on', 'Stop'  # the two answers to a ticket at its most


TICKET_ANSWERS = [GO_ON, STOP]


def is_lead(one: Row) -> bool:
    """A session of the orchestrator. It works for the whole project, and there is one at a time."""
    return one['lead_of'] is not None


def leaving(store: Store, id: str) -> bool:
    """The last thing it was sent is that it stops. So it hears nothing more."""
    last = store.one(
        "SELECT kind, state FROM jobs WHERE session = ? AND kind IN ('start', 'say', 'stop')"
        ' ORDER BY rowid DESC LIMIT 1',
        id,
    )
    return last is not None and last['kind'] == 'stop' and last['state'] != 'failed'


def stop_failed(store: Store, id: str) -> bool:
    """The last thing it was sent is a stop the machine could not give: it is not known to have stopped."""
    last = store.one(
        "SELECT kind, state FROM jobs WHERE session = ? AND kind IN ('start', 'say', 'stop')"
        ' ORDER BY rowid DESC LIMIT 1',
        id,
    )
    return last is not None and last['kind'] == 'stop' and last['state'] == 'failed'


WHY = 4000  # signs of why a session is over: the page gets it with every session of the list


END = 1200  # of those, from the end: what to do about it is often said last


CUT = ' … (the middle is left out: it was too long to keep) … '


LEFT_OUT = ' … (the rest is left out: it was too long to keep)'


def _short(why: str) -> str:
    """The start and the end of a reason that is too long to keep whole."""
    return why if len(why) <= WHY else why[: WHY - END - len(CUT)] + CUT + why[-END:]


def _words(value: Any) -> str:
    """Words a machine gives that the page reads: cut where they are too long, '' where they are no text."""
    return _short(value) if type(value) is str else ''


def _cut_to(text: str, limit: int) -> str:
    """The start of a text that is too long to keep whole, and a word that says the rest is left out."""
    return text if len(text) <= limit else text[: limit - len(LEFT_OUT)] + LEFT_OUT


def _log(store: Store, id: str, kind: str, text: str, by: str = '', mark: str = '', step: str = '') -> None:
    store.add(
        'session_log', session=id, kind=kind, text=_cut_to(text, LOG), at=now(), by=by, mark=mark, step=step
    )


def _job(
    store: Store,
    place: str,
    kind: str,
    id: str,
    payload: Row,
    entries: list[Row] | None = None,
    state: str = hearing.WAITING,
) -> str:
    """`entries`: what somebody said in it. Answers its id."""
    text = payload.get('prompt', payload.get('text'))
    if text and not isinstance(text, spoken.Told) and is_lead(session(store, id)):
        # Whoever adds a way to the orchestrator goes through there too.
        raise TypeError('What the orchestrator is told is built by spoken.build.')
    job = new_id()
    store.add(
        'jobs', id=job, machine=place, kind=kind, session=id, payload=payload, entries=entries or [],
        state=state, created=now(),
    )  # fmt: skip
    store.tell('', 'jobs')
    return job


def _keep(
    store: Store, project: str, by: str, text: str, entries: list[Row] | None = None, job: str = ''
) -> None:
    """`by`: `you`, Kairos, the orchestrator itself, or the name of a session that asked it something."""
    store.add('messages', project=project, who=by, text=text, at=now(), entries=entries or [], job=job)
    store.tell(project, 'thread')


@contextmanager
def apart(project: str) -> Generator[None]:
    """Around what a round of the clock does for one project: its fault is not the others'."""
    try:
        yield
    except Exception as problem:
        print(f'kairos: a round of the clock failed for {project}: {problem!r}', flush=True)
