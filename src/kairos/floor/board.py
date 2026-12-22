"""The board: every ticket with the one reason nobody works on it, and what is told of reasons."""

import json
from typing import Any

from kairos import tickets
from kairos.floor.machines import machines
from kairos.floor.place import _placed
from kairos.floor.rules import NOBODY, nobody_text, why_not
from kairos.floor.scene import Reason, Scene, Wish
from kairos.floor.sessions import _offer
from kairos.floor.shared import apart
from kairos.floor.words import _role_for, _worker
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who


def board(store: Store, who: Who, project: str) -> list[Row]:
    """Every ticket, and why nobody works on it when somebody should."""
    rows, here = tickets.board(store, who, project), Scene(store, project)
    return [{**row, 'why': _why(here, who, row)} for row in rows]


def ticket(store: Store, who: Who, project: str, key: str) -> Row:
    """One ticket whole, with the same reason as on the board."""
    row = tickets.full(store, who, project, key)
    every = machines(store)
    return {
        **row,
        'why': _why(Scene(store, project), who, row),
        'sessions': [_offer(_placed(store, one, every)) for one in row['sessions']],
    }


def _why(here: Scene, who: Who, ticket: Row) -> Row | None:
    """For a ticket that is ready, or that an agent is next on. None when somebody works on it."""
    why = _why_nobody(here, ticket)
    return why.shown(who) if why else None


def _why_nobody(here: Scene, ticket: Row) -> Reason | None:
    state = ticket['state']
    if ticket['session'] or here.column.get(state) == 'closed':
        return None
    # A ticket in a state in progress that nobody has goes on to the rules, which say that no agent works
    # there. One that a person has is theirs, and says nothing.
    open_work = here.column.get(state) == 'active' and not ticket['assignee']
    if state in here.column and state != here.last and not _worker(here.settings, ticket) and not open_work:
        return None
    return why_not(here, Wish(ticket, KAIROS, _role_for(here.settings, ticket)))


def tell_reasons(store: Store, told: dict[str, list[Any]]) -> None:
    """One round: an open board is read again when a reason on it changed. What changes one may be something
    its reader hears nothing of: time, a machine, work on another project. So the reasons themselves are
    compared, whatever they are made of. `told`: those of the round before, by project."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            here = Scene(store, project)
            rows = store.all(
                'SELECT * FROM tickets WHERE project = ? AND session IS NULL'
                ' AND state NOT IN (SELECT value FROM json_each(?)) ORDER BY key',
                project,
                json.dumps([id for id, column in here.column.items() if column == 'closed']),
            )
            said = [(one['key'], why) for one in rows if (why := _why(here, OWNER, one))]
            if said != told.get(project):
                told[project] = said
                store.tell(project, 'tickets')


NOBODY_MARK = 'nobody:'  # one mark per state: the orchestrator was told that nobody works in it


def tell_nobody(store: Store) -> None:
    """One round: a state in progress that no agent works in, with a ticket nobody has, is news for the
    orchestrator once, told as news on the board so that it wakes it as news does. The mark goes when no such
    ticket stands there any more, so the state is told again if it gets one again."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            here = Scene(store, project)
            stuck = _stuck(store, here)
            for name in [m['name'] for m in store.all('SELECT name FROM marks WHERE project = ?', project)]:
                if name.startswith(NOBODY_MARK) and name.removeprefix(NOBODY_MARK) not in stuck:
                    store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, name)
            for state, title in stuck.items():
                name = NOBODY_MARK + state
                if store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', project, name):
                    continue
                with store.change():
                    store.put('marks', ('project', 'name'), project=project, name=name, value=now())
                    tickets.note(store, project, None, 'nobody', nobody_text(title), KAIROS, state=title)


def _stuck(store: Store, here: Scene) -> dict[str, str]:
    """The states in progress where a ticket that nobody has stands and no agent is next: id and title."""
    stuck: dict[str, str] = {}
    for ticket in store.all('SELECT * FROM tickets WHERE project = ? AND session IS NULL', here.id):
        if here.column.get(ticket['state']) != 'active' or ticket['state'] in stuck:
            continue
        if (why := _why_nobody(here, ticket)) and why.rule == NOBODY:
            stuck[ticket['state']] = here.title[ticket['state']]
    return stuck
