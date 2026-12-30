"""Screens of a project: the links, which every project has, and those it brings itself.

One it brings is panels of the kairos-sdk (see `sdk`), which Kairos draws. The agents of the project look
after them: who brings one says which agent keeps it, and when it changes.
"""

import re
from typing import Any

from kairos import crew, projects, sdk, tickets
from kairos.errors import Refused, missing
from kairos.store import Row, Store, new_id, now
from kairos.who import Who

PANELS = 'panels'  # the kind of every screen a project brings
LINKS: Row = {
    'id': 'links',
    'title': 'Links',
    'kind': 'links',
    'settings': {'about': 'Pages kept elsewhere that belong to this project, such as Claude artifacts'},
    'updated': 0,
    'standard': True,
}


ORDER = 'SELECT id, position FROM screens WHERE project = ? ORDER BY position, id'


def every(store: Store, who: Who, project: str) -> list[Row]:
    """In the order the owner gave them; a new one comes last. `updated`: when the page last changed, or what
    was added to it. `ticket`: the ticket it was made for, or '' when it is there to stay. `finished`: that
    ticket is done or dropped and the owner did not put the page back, so it stands under *Of finished
    tickets*. That follows from the ticket each time, so a ticket that opens again brings its page back."""
    who.may_use(project)
    projects.get(store, project)
    brought = store.all(
        'SELECT s.id, s.title, s.kind, s.settings, s.ticket, s.stays,'
        ' MAX(s.updated, COALESCE((SELECT MAX(at) FROM screen_entries e'
        ' WHERE e.project = s.project AND e.screen = s.id), 0)) AS updated,'
        " (s.stays = 0 AND COALESCE(t.state IN ('done', 'dropped'), 0)) AS finished"
        ' FROM screens s LEFT JOIN tickets t ON t.project = s.project AND t.key = s.ticket'
        ' WHERE s.project = ? AND s.id != ? AND s.removed = 0 ORDER BY s.position, s.id',
        project,
        LINKS['id'],
    )
    return [
        LINKS,
        *({**one, 'stays': bool(one['stays']), 'finished': bool(one['finished'])} for one in brought),
    ]


def move(store: Store, who: Who, project: str, id: str, before: str = '') -> None:
    """Puts one page in front of another, or last with no `before`. Only that page moves, so two people who
    move pages at the same moment both keep what they did, and a page added meanwhile stays where it is."""
    who.may_change(project)
    with store.change():
        get(store, who, project, id)
        if before == id:
            return
        if before:
            get(store, who, project, before)
        place = _between(store, project, id, before)
        if place is None:  # no number lies between them any more: number them all again, in their order
            ids = [one['id'] for one in store.all(ORDER, project)]
            for n, one in enumerate(ids):
                store.set('screens', {'project': project, 'id': one}, position=n + 1)
            place = _between(store, project, id, before)
        store.set('screens', {'project': project, 'id': id}, position=place)
    store.tell(project, 'screens')


def _between(store: Store, project: str, id: str, before: str) -> float | None:
    others = [one for one in store.all(ORDER, project) if one['id'] != id]
    if not before:
        return (others[-1]['position'] if others else 0) + 1
    at = next(n for n, one in enumerate(others) if one['id'] == before)
    after = others[at]['position']
    ahead = others[at - 1]['position'] if at else after - 2
    place = (ahead + after) / 2
    return place if ahead < place < after else None


def keep(store: Store, who: Who, project: str, id: str, stays: bool) -> None:
    """The owner puts a page of a finished ticket back in the bar, or lets it step back again."""
    who.may_change(project)
    with store.change():
        get(store, who, project, id)
        store.set('screens', {'project': project, 'id': id}, stays=int(stays))
    store.tell(project, 'screens')


def find(store: Store, who: Who, words: str, project: str = '') -> list[Row]:
    """The pages that projects made whose name has all these words, as `docs.search` gives what it finds."""
    if project:
        who.may_use(project)
    terms = words.casefold().split()
    rows = store.all(
        "SELECT project, 'page' AS kind, id AS ref, title, '' AS state, '' AS part FROM screens"
        ' WHERE removed = 0 AND id != ? ORDER BY project, position',
        LINKS['id'],
    )
    return [
        row for row in rows
        if terms and (not project or row['project'] == project) and who.sees(row['project'])
        and all(term in row['title'].casefold() for term in terms)
    ]  # fmt: skip


def get(store: Store, who: Who, project: str, id: str) -> Row:
    who.may_use(project)
    if id == LINKS['id']:
        projects.get(store, project)
        row = {**LINKS, 'content': ''}
    else:
        row = store.one('SELECT * FROM screens WHERE project = ? AND id = ? AND removed = 0', project, id)
    if row is None:
        raise missing(f'The screen {id}')
    entries = store.all(
        'SELECT id, data, at FROM screen_entries WHERE project = ? AND screen = ? ORDER BY at DESC LIMIT 500',
        project,
        id,
    )
    return {**row, 'entries': entries}


def save(
    store: Store,
    who: Who,
    project: str,
    id: str,
    title: str,
    content: str | Row,
    settings: Row | None = None,
    ticket: str | None = None,
) -> Row:
    """Without `settings` it keeps those it has. One that was removed is back, with what was on it.
    `ticket`: the key of the ticket it is made for, '' for one that is there to stay; without it, it keeps
    what it had."""
    who.may_change(project)
    project_settings = projects.get(store, project)['settings']
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,39}', id):
        raise Refused('A screen id is small letters, digits and dashes.')
    if id == LINKS['id']:
        raise Refused('Every project has the screen links already. Add an entry to it.')
    last = store.one('SELECT MAX(position) AS p FROM screens WHERE project = ?', project)
    before = store.one(
        'SELECT position, settings, ticket FROM screens WHERE project = ? AND id = ?', project, id
    )
    settings = (before['settings'] if before else {}) if settings is None else settings
    ticket = (before['ticket'] if before else '') if ticket is None else ticket.strip()
    if ticket and not store.one('SELECT key FROM tickets WHERE project = ? AND key = ?', project, ticket):
        raise missing(f'The ticket {ticket}')
    _check_keeper(project_settings, settings)
    content = sdk.read(content)
    for file in sdk.files(content):
        _check_file(store, project, file)
    store.put(
        'screens',
        ('project', 'id'),
        project=project,
        id=id,
        title=title,
        kind=PANELS,
        settings=settings,
        content=content,
        ticket=ticket,
        position=before['position'] if before else ((last or {})['p'] or 0) + 1,
        updated=now(),
        removed=0,
    )
    store.tell(project, 'screens')
    return get(store, who, project, id)


def _check_keeper(settings: Row, its: Row) -> None:
    """`kept_by`: the agent that keeps this page true. `changes`: when it does, in one line."""
    keeper, changes = its.get('kept_by', ''), its.get('changes', '')
    if keeper and all(one['id'] != keeper for one in crew.agents(settings)):
        able = ', '.join(one['id'] for one in crew.agents(settings))
        raise Refused(f'Whoever keeps a screen, in `kept_by`, is an agent of this project: {able}.')
    if not isinstance(changes, str) or len(changes) > 200 or not changes.isprintable():
        raise Refused('When a screen changes, in `changes`, is one line of at most 200 characters.')


def kept_by(store: Store, project: str, agent: str) -> list[str]:
    rows = store.all('SELECT id, settings FROM screens WHERE project = ? AND removed = 0', project)
    return [row['id'] for row in rows if row['settings'].get('kept_by') == agent]


def _may_tidy(store: Store, who: Who, project: str, screen: Row) -> None:
    """Taking something away is for those who look after the pages: the orchestrator, the agent that keeps
    this one, and the owner, also with a session opened by hand."""
    who.may_change(project)
    if who.owner or who.by_hand:
        return
    one = store.one('SELECT role, lead_of FROM sessions WHERE id = ?', who.session) if who.session else None
    if (
        one is None
        or who.bound
        or not (one['lead_of'] is not None or one['role'] == screen['settings'].get('kept_by'))
    ):
        raise Refused(
            'Only the orchestrator, the agent that keeps this screen and the owner remove it, or what is on'
            ' it.',
            403,
        )


def remove(store: Store, who: Who, project: str, id: str, why: str = '') -> None:
    """It can be brought back, with all that was on it."""
    screen = get(store, who, project, id)
    who.may_change(project)
    if id == LINKS['id']:
        raise Refused('Every project keeps the screen links. Remove a link on it instead.')
    _may_tidy(store, who, project, screen)
    with store.change():
        store.set('screens', {'project': project, 'id': id}, removed=now())
        because = f': {" ".join(why.split())}' if why.strip() else ''
        tickets.note(store, project, None, 'page', f'Removed the page {screen["title"]}{because}', who)
    store.tell(project, 'screens')


def removed(store: Store, who: Who, project: str) -> list[Row]:
    who.may_use(project)
    return store.all(
        'SELECT id, title, removed FROM screens WHERE project = ? AND removed > 0 ORDER BY removed DESC',
        project,
    )


def bring_back(store: Store, who: Who, project: str, id: str) -> Row:
    who.may_change(project)
    with store.change():
        if all(one['id'] != id for one in removed(store, who, project)):
            raise missing(f'The removed screen {id}')
        store.set('screens', {'project': project, 'id': id}, removed=0)
        back = get(store, who, project, id)
        tickets.note(store, project, None, 'page', f'Brought back the page {back["title"]}', who)
    store.tell(project, 'screens')
    return back


def put_entry(store: Store, who: Who, project: str, screen: str, data: Row, id: str = '') -> str:
    """The same id again replaces the entry."""
    who.may_change(project)
    get(store, who, project, screen)
    if screen == LINKS['id']:
        _check_link(data)
    id = id or new_id()
    store.put(
        'screen_entries',
        ('project', 'screen', 'id'),
        project=project,
        screen=screen,
        id=id,
        data=data,
        at=now(),
    )
    store.tell(project, 'screens')
    return id


def remove_entry(store: Store, who: Who, project: str, screen: str, id: str) -> None:
    _may_tidy(store, who, project, get(store, who, project, screen))
    key = project, screen, id
    if not store.one('SELECT id FROM screen_entries WHERE project = ? AND screen = ? AND id = ?', *key):
        raise missing('That entry')
    store.run('DELETE FROM screen_entries WHERE project = ? AND screen = ? AND id = ?', *key)
    store.tell(project, 'screens')


def _check_link(data: dict[str, Any]) -> None:
    if not re.fullmatch(r'https?://\S+', str(data.get('link') or '')):
        raise Refused('A link needs its address in `link`, starting with https:// or http://.')
    if not all(isinstance(data.get(k, ''), str) for k in ('title', 'text')):
        raise Refused('The title and the text of a link are text.')


def _check_file(store: Store, project: str, file: str) -> None:
    if not store.one('SELECT id FROM files WHERE id = ? AND project = ?', file, project):
        raise missing(f'The file {file}')
