"""What becomes of words on their way to a session: the one place where that is written down.

Words travel in a job of the kind `start` or `say`. Its column `words` holds one of these states, and only
`happens` changes it, by the table `AFTER`. Whatever may happen to a session, its machine or its program is
one of the events there. What nothing is said of in the table leaves the state as it is.

`waits`   In the hub, for the session it was said to. Nobody can have heard it.
`handed`  A machine has it. Its session may have heard it.
`again`   As `handed`, but the runner there began anew, so it is offered a second time: marked as such.
`heard`   Its session surely took it: the agent did or said something after it got this.
`missed`  It is over with that session, and nobody heard it. The next one is told it, as new.
`maybe`   The same, but that session may have heard it. The next one is told it, marked as such.
`passed`  It went along in the job of a next session. What becomes of it is what becomes of that job.

An answer or an overturned decision for which no session can start yet is in no job: there `told` is 0.
"""

from collections.abc import Iterable
from typing import Any

from kairos.store import Row, Store

WAITS, HANDED, AGAIN, HEARD = 'waits', 'handed', 'again', 'heard'
MISSED, MAYBE, PASSED = 'missed', 'maybe', 'passed'
STATES = (WAITS, HANDED, AGAIN, HEARD, MISSED, MAYBE, PASSED)

AFTER = {
    # Its machine takes the job. Also once more, when the answer to the first time got lost on the way.
    'take': {WAITS: HANDED},
    # The runner saw the agent do or say something after it got this.
    'sign': {HANDED: HEARD, AGAIN: HEARD, MISSED: HEARD, MAYBE: HEARD},
    # The machine says it could not give this to the agent: a fault before its program had it.
    'fail': {WAITS: MISSED, HANDED: MISSED, AGAIN: MAYBE},
    # The runner began anew while it had this job in hand, and its session goes on.
    'restart': {HANDED: AGAIN},
    # It is over with its session for these words: it ended, its program died, its machine left, somebody
    # pressed Stop before a machine had them, or a fresh one took its place.
    'over': {WAITS: MISSED, HANDED: MAYBE, AGAIN: MAYBE},
    # A next session, or the same one once it wakes up, is told them.
    'pass': {MISSED: PASSED, MAYBE: PASSED},
}


def happens(store: Store, event: str, jobs: Iterable[Row]) -> None:
    for job in jobs:
        state = AFTER[event].get(job['words'], job['words'])
        if state != job['words']:
            store.set('jobs', {'id': job['id']}, words=state)
            job['words'] = state


def of_session(store: Store, id: str, *states: str) -> list[Row]:
    """The jobs that bring words to this session and stand in one of these states, as a job."""
    marks = ', '.join('?' * len(states))
    which = f"session = ? AND kind IN ('start', 'say') AND state IN ({marks})"
    return store.all(f'SELECT * FROM jobs WHERE {which} ORDER BY rowid', id, *states)  # noqa: S608 - only marks


def over(store: Store, id: str) -> None:
    """Nothing more reaches this session, so all it did not surely hear is for the next one."""
    happens(store, 'over', of_session(store, id, 'waiting', 'taken', 'done'))
    take_back(store, id)


def take_back(store: Store, id: str) -> None:
    """What no machine has yet goes to this session no more."""
    waiting = of_session(store, id, 'waiting')
    happens(store, 'over', waiting)
    for job in waiting:
        store.set('jobs', {'id': job['id']}, state='dropped')


def said(words: list[Any], here: bool = False) -> list[Row]:
    """As a job keeps what somebody said in it. `maybe`: an earlier session may have heard it. `before`: it
    went along, from an earlier job. `here`: it is for this session only, so no next one is told it."""
    return [{'words': one, 'maybe': False, 'before': False, 'here': here} for one in words]


def gather(store: Store, one: Row, job: Row) -> None:
    """What was said before and no session surely took goes along in this job, the oldest first. It was meant
    for whoever has this ticket; for a lead, who has none, for the lead of this role."""
    missed = store.all(
        'SELECT j.* FROM jobs j JOIN sessions s ON s.id = j.session'
        " WHERE j.words IN ('missed', 'maybe') AND j.entries != '[]' AND s.project = ? AND s.ticket IS ?"
        ' AND (s.ticket IS NOT NULL OR s.role = ?) ORDER BY j.rowid',
        one['project'],
        one['ticket'],
        one['role'],
    )
    before = []
    for old in missed:
        maybe = old['words'] == MAYBE
        items = [item for item in old['entries'] if not item['here']]
        before += [{**item, 'maybe': item['maybe'] or maybe, 'before': True} for item in items]
        store.run('UPDATE messages SET job = ? WHERE job = ?', job['id'], old['id'])
    happens(store, 'pass', missed)
    if before:
        job['entries'] = [*before, *job['entries']]
        store.set('jobs', {'id': job['id']}, entries=job['entries'])
