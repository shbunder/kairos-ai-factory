"""The board: every ticket with the one reason nobody works on it, and what is told of reasons."""

import json
from typing import Any

from kairos import tickets
from kairos.floor.machines import machines
from kairos.floor.place import _placed
from kairos.floor.rules import why_not
from kairos.floor.scene import Reason, Scene, Wish
from kairos.floor.sessions import _offer
from kairos.floor.shared import apart
from kairos.floor.words import _role_for, _worker
from kairos.store import Row, Store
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
    if state in here.column and state != here.last and not _worker(here.settings, ticket):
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
