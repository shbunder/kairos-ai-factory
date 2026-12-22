"""Handing out: the round that starts the work Kairos hands out by itself."""

from kairos import projects, tickets
from kairos.errors import Refused
from kairos.floor.board import _why_nobody
from kairos.floor.rules import FREE
from kairos.floor.scene import Scene
from kairos.floor.sessions import _start
from kairos.floor.shared import AT_WORK, apart
from kairos.store import Store
from kairos.who import KAIROS, OWNER


def hand_out(store: Store) -> list[str]:
    """One round: where the owner switched it on, a free place goes to the ticket nearest to done. The state
    furthest on comes first, so a review goes before a new build; then the priority, then the place on the
    board. One ticket of each project in a round, and the project with the fewest sessions at work first, so
    no project takes every place. Every rule on starting holds as for anybody: `why_not` is asked, and only
    a ticket that is free starts. Says what it started, as project/key."""
    marks = ', '.join('?' * len(AT_WORK))
    busy = store.all(  # the orchestrator takes no place, so it does not count
        'SELECT project, COUNT(*) AS n FROM sessions WHERE ours = 1 AND lead_of IS NULL'  # noqa: S608 - only marks
        f' AND state IN ({marks}) GROUP BY project',
        *AT_WORK,
    )
    at_work = {row['project']: row['n'] for row in busy}
    every = [row['id'] for row in store.all('SELECT id FROM projects WHERE archived = 0')]
    started = []
    for project in sorted(every, key=lambda id: (at_work.get(id, 0), id)):
        with apart(project):
            if projects.get(store, project)['settings']['coordinator'] and (key := _hand_one(store, project)):
                started.append(f'{project}/{key}')
    return started


def _hand_one(store: Store, project: str) -> str:
    """Starts the first ticket of the project that is free, and says which; '' when none is."""
    here = Scene(store, project)
    far = {state: n for n, state in enumerate(here.column)}
    rows = sorted(
        tickets.board(store, OWNER, project),
        key=lambda one: (-far.get(one['state'], -1), one['priority'], one['position']),
    )
    for ticket in rows:
        why = _why_nobody(here, ticket)
        if why and why.rule == FREE:
            try:  # looked at just now, and started under the lock: a press may have taken it since
                _start(store, KAIROS, project, ticket['key'], '', '', '')
            except Refused:
                continue
            return str(ticket['key'])
    return ''
