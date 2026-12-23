"""What becomes of a job, and of the words on their way in it: the one place where that is written down.

A job has one state, and only `happens` changes it, by the tables below. Whatever may happen to a session,
its machine or its program is one of the events there. The state alone says whether a machine is offered the
job, and whether a next session is told the words in it. What a table does not name leaves the state as it is.

Words travel in a job of the kind `start` or `say`; `kept` is one for a session that can hear nothing more,
so it is for the next. These are its states:

`waiting`  In the hub, for the session it was said to. Nobody can have heard it.
`taken`    A machine has it in hand.
`given`    The machine says that its program has it. Whether the agent read it is not known yet.
`again`    As `waiting`, but the runner began anew while it had this in hand: somebody may have heard it.
`retaken`  As `taken`, for the second time.
`heard`    Its session surely read it: the agent said that it did, and then did or said something.
`missed`   It is over with that session, and nobody heard it. The next one is told it, as new.
`maybe`    The same, but that session may have heard it. The next one is told it, marked as such.
`passed`   It went along in the job of a next session. What becomes of it is what becomes of that job.

A runner that is over and does not start a job it took says so (`leave`): the job is then `waiting` again, and
nobody is told that it may have been heard. A runner that says nothing leaves it `taken`, as before.

An answer or an overturned decision for which no session can start yet is in no job: there `told` is 0.

An answer to a permission question is words only when its program is gone before the hub hands it over. Then
`floor.hello` makes it a `say` job, and that job marks it told (`asks.told`). Once the hub hands it over,
it is no longer words.
"""

from collections.abc import Iterable
from typing import Any

from kairos.store import Row, Store

WAITING, TAKEN, GIVEN, AGAIN, RETAKEN = 'waiting', 'taken', 'given', 'again', 'retaken'
HEARD, MISSED, MAYBE, PASSED = 'heard', 'missed', 'maybe', 'passed'
STATES = (WAITING, TAKEN, GIVEN, AGAIN, RETAKEN, HEARD, MISSED, MAYBE, PASSED)
OFFERED = (WAITING, AGAIN)  # for its machine to take
IN_HAND = (TAKEN, RETAKEN)  # its machine has it, and did not say yet what came of it
DONE, FAILED = 'done', 'failed'  # of a job without words

WORDS = {
    # Its machine takes the job.
    'take': {WAITING: TAKEN, AGAIN: RETAKEN},
    # The machine says that it did the job.
    'done': {TAKEN: GIVEN, RETAKEN: GIVEN},
    # The machine says that it could not: a fault before its program had the words.
    'fail': {TAKEN: MISSED, RETAKEN: MAYBE},
    # The agent read it, and then did or said something.
    'sign': dict.fromkeys((TAKEN, GIVEN, AGAIN, RETAKEN, MISSED, MAYBE), HEARD),
    # The runner began anew, and its session goes on. What was in hand is offered again. What was given goes
    # along with the next thing that session is told, which is that the machine restarted.
    'restart': {TAKEN: AGAIN, RETAKEN: AGAIN, GIVEN: MAYBE},
    # The runner is over before a program of the job would start, and says so: nobody was given the words, so
    # the job is offered again as it was. What was offered again before may have been heard, so it stays so.
    'leave': {TAKEN: WAITING, RETAKEN: AGAIN},
    # It is over with its session: it ended, its program died, its machine left, a fresh one took its place.
    'over': {WAITING: MISSED, TAKEN: MAYBE, GIVEN: MAYBE, AGAIN: MAYBE, RETAKEN: MAYBE},
    # A next session, or the same one, is told it.
    'pass': {MISSED: PASSED, MAYBE: PASSED},
}
# Any other job, such as a stop: nobody has to hear it, so it may be done twice.
OTHER = {
    'take': {WAITING: TAKEN},
    'done': {TAKEN: DONE},
    'fail': {TAKEN: FAILED},
    'restart': {TAKEN: WAITING},
    'leave': {TAKEN: WAITING},
}
KINDS = ('start', 'say', 'kept')


def happens(store: Store, event: str, jobs: Iterable[Row], **more: Any) -> None:
    """`more`: what else is kept of the jobs."""
    for job in jobs:
        table = WORDS if job['kind'] in KINDS else OTHER
        state = table.get(event, {}).get(job['state'], job['state'])
        if state != job['state'] or more:
            store.set('jobs', {'id': job['id']}, state=state, **more)
            job['state'] = state


def marks(states: Iterable[str]) -> str:
    """As a list in a question to the database."""
    return '(' + ', '.join(f"'{state}'" for state in states) + ')'


def of_session(
    store: Store, id: str, states: Iterable[str] = STATES, kinds: Iterable[str] = KINDS
) -> list[Row]:
    """The jobs that bring words to this session, the oldest first."""
    which = f'session = ? AND kind IN {marks(kinds)} AND state IN {marks(states)}'
    return store.all(f'SELECT * FROM jobs WHERE {which} ORDER BY rowid', id)  # noqa: S608 - our own words


def waits(store: Store, id: str, *kinds: str) -> bool:
    """Whether something is still to go to this session."""
    return bool(of_session(store, id, OFFERED, kinds or KINDS))


def offered(store: Store, machine: str, since: float, held: Iterable[str] | None = None) -> list[Row]:
    """What this machine is to take. Once more what it took before `since` and said nothing about: the answer
    to it may have got lost on the way. A command is taken again only when the machine says it does not hold
    it: `held` is what the runner says it has (its folders of commands, runner/command.py). None, when the
    runner says nothing of it, means no command is taken again. A held command may be running, and a second
    run would repeat it (floor/commands.py)."""
    which = f'state IN {marks(OFFERED)} OR (state IN {marks(IN_HAND)} AND taken < ?)'
    rows = store.all(f'SELECT * FROM jobs WHERE machine = ? AND ({which}) ORDER BY rowid', machine, since)  # noqa: S608 - our own words
    if held is None:
        return [row for row in rows if not (row['kind'] == 'command' and row['state'] in IN_HAND)]
    have = set(held)
    return [
        row
        for row in rows
        if not (row['kind'] == 'command' and row['state'] in IN_HAND and row['id'] in have)
    ]


def over(store: Store, id: str) -> None:
    """Nothing more reaches this session, so all it did not surely hear is for the next one."""
    happens(store, 'over', of_session(store, id))


def restart(store: Store, machine: str) -> None:
    """Nothing of the runner before this one runs there any more. What follows work elsewhere does: so of
    that it is not known that it got lost, and only what was in hand is offered again."""
    states = marks((*IN_HAND, GIVEN))
    which = (
        f'JOIN sessions s ON s.id = j.session WHERE j.machine = ? AND j.state IN {states}'
        " AND j.kind != 'command' ORDER BY j.rowid"  # a command that runs goes on: its runner finds it again
    )
    here = store.all(f'SELECT j.*, s.away FROM jobs j LEFT {which}', machine)  # noqa: S608 - our own words
    happens(store, 'restart', [job for job in here if job['state'] != GIVEN or not job['away']])


def said(words: list[Any], here: bool = False) -> list[Row]:
    """As a job keeps what somebody said in it. `maybe`: an earlier session may have heard it. `before`: it
    went along, from an earlier job. `here`: it is for this session only, so no next one is told it."""
    return [{'words': one, 'maybe': False, 'before': False, 'here': here} for one in words]


def gather(store: Store, one: Row, job: Row) -> None:
    """What was said before and no session surely heard goes along in this job, the oldest first. It was meant
    for whoever has this ticket; for the orchestrator, which has none, for the next orchestrator."""
    which = 's.project = ? AND s.ticket IS ? AND (s.ticket IS NOT NULL OR s.role = ?) AND s.lead_of IS ?'
    missed = store.all(
        'SELECT j.* FROM jobs j JOIN sessions s ON s.id = j.session'  # noqa: S608 - our own words
        f" WHERE j.state IN ('missed', 'maybe') AND {which} ORDER BY j.rowid",
        one['project'],
        one['ticket'],
        one['role'],
        one['lead_of'],
    )
    before = []
    for old in missed:
        maybe = old['state'] == MAYBE
        items = [item for item in old['entries'] if not item['here']]
        before += [{**item, 'maybe': item['maybe'] or maybe, 'before': True} for item in items]
        store.run('UPDATE messages SET job = ? WHERE job = ?', job['id'], old['id'])
        store.run('UPDATE asks SET job = ? WHERE job = ?', job['id'], old['id'])  # an answer goes along too
    happens(store, 'pass', missed)
    if before:
        job['entries'] = [*before, *job['entries']]
        store.set('jobs', {'id': job['id']}, entries=job['entries'])
