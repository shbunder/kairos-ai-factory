"""Screens of a project: the links, which every project has, and those it brings itself.

Kairos draws the data kinds; a `page` is the project's own HTML, sealed off.
"""

import re
from typing import Any

from kairos import projects
from kairos.errors import Refused, missing
from kairos.store import Row, Store, new_id, now
from kairos.who import Who

KINDS = {
    'scores': 'A result over time. Entries: label, passed, total, and items (name, passed, text).',
    'table': 'Rows and columns. Settings: columns (a list of names). Entries: one row each, by column name.',
    'gallery': 'Pictures. Entries: title, file (the id of an uploaded picture), link, text.',
    'links': 'Pages kept elsewhere, such as a Claude artifact. Entries: title, link, text.',
    'markdown': 'One page of text. The text is its content.',
    'page': "The project's own HTML in a sealed frame. It can show anything and reach nothing.",
}
LINKS: Row = {
    'id': 'links',
    'title': 'Links',
    'kind': 'links',
    'settings': {'about': 'Pages kept elsewhere that belong to this project, such as Claude artifacts'},
    'updated': 0,
    'standard': True,
}


def every(store: Store, who: Who, project: str) -> list[Row]:
    who.may_use(project)
    projects.get(store, project)
    brought = store.all(
        'SELECT id, title, kind, settings, updated FROM screens WHERE project = ? AND id != ? '
        'ORDER BY position',
        project,
        LINKS['id'],
    )
    return [LINKS, *brought]


def get(store: Store, who: Who, project: str, id: str) -> Row:
    who.may_use(project)
    if id == LINKS['id']:
        projects.get(store, project)
        row = {**LINKS, 'content': ''}
    else:
        row = store.one('SELECT * FROM screens WHERE project = ? AND id = ?', project, id)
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
    kind: str,
    content: str = '',
    settings: Row | None = None,
) -> Row:
    who.may_change(project)
    projects.get(store, project)
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,39}', id):
        raise Refused('A screen id is small letters, digits and dashes.')
    if id == LINKS['id']:
        raise Refused('Every project has the screen links already. Add an entry to it.')
    if kind == LINKS['kind']:
        raise Refused(
            'There is one page of links, and every project has it: the screen links. Add an entry to it.'
        )
    if kind not in KINDS:
        raise Refused(f'A screen is one of: {", ".join(KINDS)}.')
    last = store.one('SELECT MAX(position) AS p FROM screens WHERE project = ?', project)
    before = store.one('SELECT position FROM screens WHERE project = ? AND id = ?', project, id)
    store.put(
        'screens',
        ('project', 'id'),
        project=project,
        id=id,
        title=title,
        kind=kind,
        settings=settings or {},
        content=content,
        position=before['position'] if before else ((last or {})['p'] or 0) + 1,
        updated=now(),
    )
    store.tell(project, 'screens')
    return get(store, who, project, id)


def take_in(store: Store) -> None:
    """Pages of links that projects brought before each had one by itself. Their links go to that one, and
    none is lost. The hub does this when it starts."""
    with store.change():
        for old in store.all('SELECT project, id FROM screens WHERE kind = ?', LINKS['kind']):
            here = old['project'], old['id']
            if old['id'] != LINKS['id']:
                for entry in store.all(
                    'SELECT id FROM screen_entries WHERE project = ? AND screen = ?', *here
                ):
                    key = old['project'], LINKS['id'], entry['id']
                    taken = store.one(
                        'SELECT 1 FROM screen_entries WHERE project = ? AND screen = ? AND id = ?', *key
                    )
                    store.run(
                        'UPDATE screen_entries SET screen = ?, id = ?'
                        ' WHERE project = ? AND screen = ? AND id = ?',
                        LINKS['id'], new_id() if taken else entry['id'], *here, entry['id'],
                    )  # fmt: skip
            store.run('DELETE FROM screens WHERE project = ? AND id = ?', *here)


def remove(store: Store, who: Who, project: str, id: str) -> None:
    who.only_owner('remove a screen')
    if id == LINKS['id']:
        raise Refused('Every project keeps the screen links. Remove a link on it instead.')
    get(store, who, project, id)
    with store.change():
        store.run('DELETE FROM screens WHERE project = ? AND id = ?', project, id)
        store.run('DELETE FROM screen_entries WHERE project = ? AND screen = ?', project, id)
    store.tell(project, 'screens')


def put_entry(store: Store, who: Who, project: str, screen: str, data: Row, id: str = '') -> str:
    """The same id again replaces the entry."""
    who.may_change(project)
    kind = get(store, who, project, screen)['kind']
    if kind in ('markdown', 'page'):
        raise Refused(f'A {kind} screen has content, not entries. Save the screen itself.')
    _check(store, project, kind, data)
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
    who.only_owner('remove what is on a screen')
    get(store, who, project, screen)
    key = project, screen, id
    if not store.one('SELECT id FROM screen_entries WHERE project = ? AND screen = ? AND id = ?', *key):
        raise missing('That entry')
    store.run('DELETE FROM screen_entries WHERE project = ? AND screen = ? AND id = ?', *key)
    store.tell(project, 'screens')


def _check(store: Store, project: str, kind: str, data: dict[str, Any]) -> None:
    if kind == 'scores':
        numbers = data.get('passed'), data.get('total')
        if (
            not all(isinstance(n, int | float) for n in numbers)
            or not data['total']
            or data['passed'] > data['total']
        ):
            raise Refused('A score needs passed and total, as numbers.')
    if kind == 'links' and not re.fullmatch(r'https?://\S+', str(data.get('link') or '')):
        raise Refused('A link needs its address in `link`, starting with https:// or http://.')
    if kind == 'links' and not all(isinstance(data.get(k, ''), str) for k in ('title', 'text')):
        raise Refused('The title and the text of a link are text.')
    if (
        kind == 'gallery'
        and (file := data.get('file'))
        and not store.one('SELECT id FROM files WHERE id = ? AND project = ?', file, project)
    ):
        raise missing(f'The file {file}')
