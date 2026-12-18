"""Screens a project brings. Kairos draws the data kinds; a `page` is the project's own HTML, sealed off."""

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


def every(store: Store, who: Who, project: str) -> list[Row]:
    who.may_use(project)
    projects.get(store, project)
    return store.all(
        'SELECT id, title, kind, settings, updated FROM screens WHERE project = ? ORDER BY position', project
    )


def get(store: Store, who: Who, project: str, id: str) -> Row:
    who.may_use(project)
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


def remove(store: Store, who: Who, project: str, id: str) -> None:
    who.only_owner('remove a screen')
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


def _check(store: Store, project: str, kind: str, data: dict[str, Any]) -> None:
    if kind == 'scores':
        numbers = data.get('passed'), data.get('total')
        if (
            not all(isinstance(n, int | float) for n in numbers)
            or not data['total']
            or data['passed'] > data['total']
        ):
            raise Refused('A score needs passed and total, as numbers.')
    if (
        kind == 'gallery'
        and (file := data.get('file'))
        and not store.one('SELECT id FROM files WHERE id = ? AND project = ?', file, project)
    ):
        raise missing(f'The file {file}')
