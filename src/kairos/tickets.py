"""Tickets: what must be done, where it stands, and who has it."""

import re
from typing import Any

from kairos import projects
from kairos.errors import Refused, missing
from kairos.store import Row, Store, now
from kairos.who import Who

TYPES = ('story', 'bug', 'finding', 'task')
EDITABLE = ('title', 'body', 'done_when', 'type', 'milestone', 'area', 'priority', 'blocked_by', 'branch')
_KEY = re.compile(r'[A-Za-z][A-Za-z0-9]*(-[A-Za-z0-9]+)+')


def note(store: Store, project: str, ticket: str | None, kind: str, text: str, by: str) -> None:
    store.add('activity', project=project, ticket=ticket, kind=kind, text=text, by=by, at=now())
    store.tell(project, 'activity')


def get(store: Store, project: str, key: str) -> Row:
    row = store.one('SELECT * FROM tickets WHERE project = ? AND key = ?', project, key)
    if row is None:
        raise missing(f'The ticket {key}')
    return row


def full(store: Store, who: Who, project: str, key: str) -> Row:
    who.may_use(project)
    ticket = get(store, project, key)
    ticket['activity'] = store.all(
        'SELECT * FROM activity WHERE project = ? AND ticket = ? ORDER BY id DESC LIMIT 100', project, key
    )
    ticket['sessions'] = store.all(
        'SELECT * FROM sessions WHERE project = ? AND ticket = ? ORDER BY started DESC', project, key
    )
    ticket['waits_for'] = open_blockers(store, project, ticket)
    return ticket


def board(store: Store, who: Who, project: str) -> list[Row]:
    """Every ticket, without its long text."""
    who.may_use(project)
    projects.get(store, project)
    rows = store.all(
        'SELECT project, key, title, type, state, milestone, area, priority, blocked_by, session, branch,'
        ' position, version, updated FROM tickets WHERE project = ? ORDER BY position, key',
        project,
    )
    closed = closed_keys(store, project)
    return [{**row, 'waits_for': [k for k in row['blocked_by'] if k not in closed]} for row in rows]


def closed_keys(store: Store, project: str) -> set[str]:
    done = [s['id'] for s in projects.get(store, project)['settings']['states'] if s['column'] == 'closed']
    rows = store.all('SELECT key, state FROM tickets WHERE project = ?', project)
    return {row['key'] for row in rows if row['state'] in done}


def open_blockers(store: Store, project: str, ticket: Row) -> list[str]:
    closed = closed_keys(store, project)
    return [key for key in ticket['blocked_by'] if key not in closed]


def ready(store: Store, who: Who, project: str) -> list[Row]:
    """What can be picked up now: in the last backlog state, nobody on it, nothing blocking it."""
    states = [s['id'] for s in projects.get(store, project)['settings']['states'] if s['column'] == 'backlog']
    rows = board(store, who, project)
    return sorted(
        (r for r in rows if r['state'] == states[-1] and not r['session'] and not r['waits_for']),
        key=lambda r: (r['priority'], r['position']),
    )


def _clean(store: Store, project: str, fields: Row, key: str | None = None) -> Row:
    if 'title' in fields and not str(fields['title']).strip():
        raise Refused('A ticket needs a title.')
    if fields.get('type', 'story') not in TYPES:
        raise Refused(f'A ticket is one of: {", ".join(TYPES)}.')
    if not 1 <= int(fields.get('priority', 3)) <= 5:
        raise Refused('Priority goes from 1 (first) to 5 (last).')
    for blocker in fields.get('blocked_by') or []:
        if blocker == key:
            raise Refused('A ticket cannot wait for itself.')
        get(store, project, blocker)
    return fields


def _next_key(store: Store, project: str, prefix: str) -> str:
    rows = store.all('SELECT key FROM tickets WHERE project = ?', project)
    numbers = [int(m[1]) for r in rows if (m := re.fullmatch(rf'{re.escape(prefix)}-(\d+)', r['key']))]
    return f'{prefix}-{max(numbers, default=0) + 1}'


def add(
    store: Store,
    who: Who,
    project: str,
    title: str,
    key: str = '',
    state: str = '',
    quiet: bool = False,
    history: bool = False,
    **fields: Any,
) -> Row:
    """`history`: it comes from an earlier board, so it may already stand where only the owner moves one."""
    who.may_use(project)
    settings = projects.get(store, project)['settings']
    states = [s['id'] for s in settings['states']]
    state = state or states[0]
    if state not in states:
        raise Refused(f'{state} is not a state here. Choose from: {", ".join(states)}.')
    if not history and any(s['id'] == state and s.get('owner') for s in settings['states']):
        who.only_owner(f'add a ticket in {state}')
    chosen = {k: v for k, v in fields.items() if k in EDITABLE and v is not None}
    with store.change():
        key = key or _next_key(store, project, settings['prefix'] or 'T')
        if not _KEY.fullmatch(key):
            raise Refused('A ticket key looks like ABC-12.')
        if store.one('SELECT key FROM tickets WHERE project = ? AND key = ?', project, key):
            raise Refused(f'There already is a ticket {key}.', 409)
        chosen = _clean(store, project, {**chosen, 'title': title}, key)
        last = store.one('SELECT MAX(position) AS p FROM tickets WHERE project = ?', project)
        store.add(
            'tickets',
            project=project,
            key=key,
            state=state,
            position=((last or {})['p'] or 0) + 1,
            created=now(),
            updated=now(),
            **chosen,
        )
        store.index(project, 'ticket', key, f'{key} {title}', _text(chosen))
        if not quiet:
            note(store, project, key, 'new', f'New {chosen.get("type", "story")}: {title}', who.name)
    store.tell(project, 'tickets')
    return get(store, project, key)


def _text(ticket: Row) -> str:
    return f'{ticket.get("body", "")}\n{ticket.get("done_when", "")}'


def edit(
    store: Store,
    who: Who,
    project: str,
    key: str,
    version: int | None = None,
    quiet: bool = False,
    **fields: Any,
) -> Row:
    """`version`: the one the change was made on. Somebody else's change in between is never overwritten."""
    who.may_use(project)
    _own_ticket_only(store, who, project, key)
    with store.change():
        ticket = get(store, project, key)
        if version is not None and version != ticket['version']:
            raise Refused(f'{key} changed while you were editing it. Read it again first.', 409)
        chosen = {k: v for k, v in fields.items() if k in EDITABLE and v is not None and v != ticket[k]}
        if chosen:
            _clean(store, project, chosen, key)
            if 'branch' in chosen and _works_on_one(store, who):
                raise Refused('A session stays on the branch it was given.', 403)
            store.set(
                'tickets',
                {'project': project, 'key': key},
                **chosen,
                version=ticket['version'] + 1,
                updated=now(),
            )
            after = get(store, project, key)
            store.index(project, 'ticket', key, f'{key} {after["title"]}', _text(after))
            if not quiet:
                note(store, project, key, 'edit', f'Changed {", ".join(chosen).replace("_", " ")}', who.name)
            store.tell(project, 'tickets')
    return get(store, project, key)


def _works_on_one(store: Store, who: Who) -> Row | None:
    """The session asking, when it has a ticket of its own rather than the whole project."""
    if who.session is None:
        return None
    return store.one("SELECT ticket, role FROM sessions WHERE id = ? AND role != 'orchestrator'", who.session)


def _own_ticket_only(store: Store, who: Who, project: str, key: str) -> None:
    """A builder moves its own ticket. Only the orchestrator and people move others."""
    session = _works_on_one(store, who)
    if session and session['ticket'] not in (None, key):
        raise Refused(
            f'This session works on {session["ticket"]}. Report what you found as a new ticket.', 403
        )


def _room(store: Store, project: str, settings: Row, state: str, key: str) -> None:
    most = settings['at_most'].get(state)
    if most is None:
        return
    here = store.all(
        'SELECT key FROM tickets WHERE project = ? AND state = ? AND key != ?', project, state, key
    )
    if len(here) >= most:
        raise Refused(f'{state} is full: at most {most}, now {", ".join(r["key"] for r in here)}.', 409)


def move(store: Store, who: Who, project: str, key: str, state: str, why: str = '') -> Row:
    who.may_use(project)
    _own_ticket_only(store, who, project, key)
    with store.change():
        ticket = get(store, project, key)
        settings = projects.get(store, project)['settings']
        target = next((s for s in settings['states'] if s['id'] == state), None)
        if target is None:
            raise Refused(
                f'{state} is not a state here. Choose from: {", ".join(s["id"] for s in settings["states"])}.'
            )
        if ticket['state'] == state:
            return ticket
        if target.get('owner'):
            who.only_owner(f'move a ticket to {target["title"]}')
        if target['column'] == 'active':
            if waits := open_blockers(store, project, ticket):
                raise Refused(f'{key} waits for {", ".join(waits)}.', 409)
            _room(store, project, settings, state, key)
        session = ticket['session'] if target['column'] == 'active' else None
        store.set(
            'tickets',
            {'project': project, 'key': key},
            state=state,
            session=session,
            version=ticket['version'] + 1,
            updated=now(),
        )
        note(store, project, key, 'move', f'{target["title"]}{": " + why if why else ""}', who.name)
    store.tell(project, 'tickets')
    return get(store, project, key)


def claim(store: Store, who: Who, project: str, key: str, session: str) -> Row:
    """One step, so two sessions never get the same ticket."""
    who.may_use(project)
    _own_ticket_only(store, who, project, key)
    with store.change():
        ticket = get(store, project, key)
        if ticket['session'] not in (None, session):
            raise Refused(f'{key} is taken by the session {ticket["session"][:8]}.', 409)
        settings = projects.get(store, project)['settings']
        theirs = store.one('SELECT project, ours FROM sessions WHERE id = ?', session)
        # One opened by hand may work on another project than its folder's, with a key that reaches both.
        fixed = theirs and (theirs['ours'] or who.project is not None)
        if fixed and theirs['project'] not in (None, project):
            raise Refused('That session works on another project.', 403)
        column = {s['id']: s['column'] for s in settings['states']}
        if column[ticket['state']] == 'closed':
            raise Refused(f'{key} is closed.', 409)
        if column[ticket['state']] == 'backlog':
            first = next(s['id'] for s in settings['states'] if s['column'] == 'active')
            move(store, who, project, key, first)
        store.set('tickets', {'project': project, 'key': key}, session=session, updated=now())
        store.run('UPDATE sessions SET ticket = ?, project = ? WHERE id = ?', key, project, session)
    store.tell(project, 'tickets')
    store.tell(project, 'sessions')
    return get(store, project, key)


def release(store: Store, project: str, key: str, session: str) -> None:
    """The session is over. The ticket keeps its state; somebody else can take it."""
    if store.run(
        'UPDATE tickets SET session = NULL WHERE project = ? AND key = ? AND session = ?',
        project,
        key,
        session,
    ):
        store.tell(project, 'tickets')


def place(store: Store, who: Who, project: str, key: str, before: str | None) -> None:
    """Puts a ticket just above another, or last."""
    who.may_use(project)
    get(store, project, key)
    if before:
        here = get(store, project, before)['position']
        above = store.one(
            'SELECT MAX(position) AS p FROM tickets WHERE project = ? AND position < ? AND key != ?',
            project,
            here,
            key,
        )
        spot = (here + ((above or {})['p'] or here - 1)) / 2
    else:
        last = store.one('SELECT MAX(position) AS p FROM tickets WHERE project = ?', project)
        spot = ((last or {})['p'] or 0) + 1
    store.set('tickets', {'project': project, 'key': key}, position=spot)
    store.tell(project, 'tickets')


def comment(store: Store, who: Who, project: str, key: str, text: str) -> None:
    who.may_use(project)
    get(store, project, key)
    if not text.strip():
        raise Refused('A comment needs words.')
    note(store, project, key, 'comment', text.strip(), who.name)
    store.tell(project, 'tickets')
