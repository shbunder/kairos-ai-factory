"""Projects: what the factory works on. The codebase itself holds nothing about the factory."""

import re
from typing import Any

from kairos.errors import Refused, missing
from kairos.store import Row, Store, now
from kairos.who import Who

COLUMNS = ('backlog', 'active', 'closed')

DEFAULTS: Row = {
    'prefix': '',
    'states': [
        {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
        {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
        {'id': 'building', 'title': 'Building', 'column': 'active'},
        {'id': 'built', 'title': 'Built', 'column': 'active'},
        {'id': 'landed', 'title': 'On main', 'column': 'active'},
        {'id': 'done', 'title': 'Done', 'column': 'closed'},
        {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
    ],
    'at_most': {'building': 4},
    'branch': 'main',
    'setup': '',
    'check': '',
    'land': '',
    'machine': '',
    # Which coding agent does the work. Each machine says which ones it has.
    'agent': 'claude-code',
    'areas': {},
    'permission_mode': 'auto',
    'models': {},
    # Which role works on a ticket that stands here, and whether sessions start by themselves.
    'workers': {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'},
    'auto': False,
}


def repo_key(url: str) -> str:
    """One spelling for a repository's address: git@github.com:a/b.git and https://github.com/a/b are one."""
    short = re.sub(r'^(https?://|ssh://|git://)?([^@/]+@)?', '', url.strip()).replace(':', '/', 1)
    return re.sub(r'(\.git)?/*$', '', short).lower()


def check_states(states: Any) -> None:
    if not isinstance(states, list) or not all(
        isinstance(s, dict) and s.get('id') and s.get('title') and s.get('column') in COLUMNS for s in states
    ):
        raise Refused('Each state needs an id, a title and a column: backlog, active or closed.')
    if len({s['id'] for s in states}) != len(states):
        raise Refused('Two states have the same id.')
    if {s['column'] for s in states} != set(COLUMNS):
        raise Refused('A project needs at least one state in each column: backlog, active and closed.')


def _settings(given: Row, before: Row) -> Row:
    unknown = set(given) - set(DEFAULTS)
    if unknown:
        raise Refused(f'Unknown settings: {", ".join(sorted(unknown))}. Known: {", ".join(DEFAULTS)}.')
    merged = {**before, **given}
    check_states(merged['states'])
    if merged['permission_mode'] not in ('auto', 'acceptEdits', 'manual', 'plan', 'dontAsk'):
        raise Refused(
            'permission_mode is auto, acceptEdits, manual, plan or dontAsk. Kairos never skips them all.'
        )
    return merged


def create(
    store: Store, who: Who, id: str, name: str, about: str = '', repo: str = '', settings: Row | None = None
) -> Row:
    if who.kind == 'machine' or who.project is not None:
        raise Refused('This key cannot add projects.', 403)
    if not re.fullmatch(r'[a-z][a-z0-9-]{1,39}', id):
        raise Refused('A project id is 2 to 40 small letters, digits and dashes, and starts with a letter.')
    if store.one('SELECT id FROM projects WHERE id = ?', id):
        raise Refused(f'There already is a project {id}.', 409)
    if repo and (other := by_repo(store, repo)):
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    prefix = re.sub(r'[^A-Z]', '', name.upper())[:4] or id[:3].upper()
    chosen = _settings(settings or {}, {**DEFAULTS, 'prefix': prefix})
    with store.change():
        store.add('projects', id=id, name=name, about=about, repo=repo, settings=chosen, created=now())
        store.add(
            'activity', project=id, kind='project', text=f'{name} joined the factory', by=who.name, at=now()
        )
    store.tell('', 'projects')
    return get(store, id)


def update(store: Store, who: Who, id: str, **changes: Any) -> Row:
    who.may_use(id)
    if who.session is not None:
        raise Refused('A session does not change the rules it works under. The owner does.', 403)
    project = get(store, id)
    fields = {
        k: v for k, v in changes.items() if k in ('name', 'about', 'repo', 'archived') and v is not None
    }
    if changes.get('settings'):
        fields['settings'] = _settings(changes['settings'], project['settings'])
        _states_in_use(store, id, fields['settings']['states'])
    if 'archived' in fields:
        who.only_owner('archive a project')
    if fields.get('repo') and (other := by_repo(store, fields['repo'])) and other['id'] != id:
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    if fields:
        store.set('projects', {'id': id}, **fields)
        store.tell('', 'projects')
    return get(store, id)


def _states_in_use(store: Store, id: str, states: list[Row]) -> None:
    used = {row['state'] for row in store.all('SELECT DISTINCT state FROM tickets WHERE project = ?', id)}
    if lost := used - {s['id'] for s in states}:
        raise Refused(f'Tickets still stand in: {", ".join(sorted(lost))}. Move them first.', 409)


def get(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM projects WHERE id = ?', id)
    if row is None:
        raise missing(f'The project {id}')
    return {**row, 'settings': {**DEFAULTS, **row['settings']}}


def by_repo(store: Store, url: str) -> Row | None:
    wanted = repo_key(url)
    rows = store.all("SELECT id, repo FROM projects WHERE repo != ''") if wanted else []
    found = next((row['id'] for row in rows if repo_key(row['repo']) == wanted), None)
    return get(store, found) if found else None


def overview(store: Store, who: Who) -> list[Row]:
    """Every project this key may see, with how many tickets stand where and how many questions wait."""
    out = []
    for row in store.all('SELECT * FROM projects WHERE archived = 0 ORDER BY name'):
        if who.project not in (None, row['id']):
            continue
        project = get(store, row['id'])
        column = {s['id']: s['column'] for s in project['settings']['states']}
        counts = dict.fromkeys(COLUMNS, 0)
        for line in store.all(
            'SELECT state, COUNT(*) AS n FROM tickets WHERE project = ? GROUP BY state', row['id']
        ):
            counts[column.get(line['state'], 'backlog')] += line['n']
        waiting = store.one(
            'SELECT COUNT(*) AS n FROM asks WHERE project = ? AND answered IS NULL', row['id']
        )
        busy = store.one(
            "SELECT COUNT(*) AS n FROM sessions WHERE project = ? AND state IN ('working', 'waiting')",
            row['id'],
        )
        out.append({**project, 'counts': counts, 'asks': (waiting or {})['n'], 'busy': (busy or {})['n']})
    return out
