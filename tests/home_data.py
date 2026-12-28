"""Made-up overviews of the home page, in the shape the hub gives them: for its tests and its pictures."""

import time
from typing import Any

STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
BOX = {
    'id': 'box',
    'name': 'Box',
    'kind': 'server',
    'on': True,
    'seen': 1,
    'report': {'plan': [{'title': 'Current week', 'percent': 11, 'resets': 'Friday'}]},
}


def project(name: str, number: int = 0, n: dict[str, int] | None = None, **more: Any) -> dict[str, Any]:
    """`n`: the tickets of each state by id. `days`: what was finished on each of the last seven days."""
    n = n or {}
    days = more.pop('days', [0] * 7)
    glance = {
        'done': n.get('done', 0),
        'dropped': n.get('dropped', 0),
        'finished_week': sum(days),
        'finished_days': days,
        'backlog_change': more.pop('change', 0),
        'since': more.pop('since', None),
        'states': [{**s, 'n': n.get(s['id'], 0)} for s in STATES],
    }
    counts = {
        column: sum(n.get(s['id'], 0) for s in STATES if s['column'] == column)
        for column in ('backlog', 'active', 'closed')
    }
    return {
        'id': name.lower().replace(' ', '-'),
        'name': name,
        'number': number,
        'about': '',
        'settings': {'states': STATES},
        'counts': counts,
        'active': [],
        'week': {'sent': 0, 'alone': 0},
        'asks': 0,
        'busy': 0,
        'role': 'owner',
        'glance': glance,
        'yesterday': day(),
        'given': [],
        'standstill': None,
        **more,
    }


def day(landed: int = 0, decided: int = 0, failed: int = 0, waits: int = 0) -> dict[str, Any]:
    return {'day': '2026-12-23', 'landed': landed, 'decided': decided, 'failed': failed, 'waits': waits}


def session(project: str | None, about: str, n: int = 1, **more: Any) -> dict[str, Any]:
    return {
        'id': f's-{project}-{n}',
        'project': project,
        'state': 'working',
        'who': {'id': 'builder', 'name': 'Builder', 'kind': 'agent'},
        'ticket': f'T-{n}',
        'about': about,
        'ours': 1,
        'machine': 'box',
        'place': '',
        'started': 1,
        'updated': 1,
        'name': '',
        **more,
    }


def ask(project: str, question: str, n: int = 1, **more: Any) -> dict[str, Any]:
    return {
        'id': f'ask-{project}-{n}',
        'project': project,
        'by': 'Builder',
        'at': time.time() - 100,
        'question': question,
        'advice': 'The first. It is the smaller change.',
        'kind': 'question',
        'number': n,
        'options': ['Yes', 'No'],
        'advised': 'Yes',
        'explains': [],
        'ticket': f'T-{n}',
        'yours': True,
        **more,
    }


def overview(projects: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    """`given`: the share of each project in the order of `projects`; without it they are equal."""
    given = more.pop('given', None) or [100 / max(1, len(projects))] * len(projects)
    return {
        'me': {'owner': True, 'id': 'owner', 'name': 'Owner'},
        'projects': projects,
        'machines': [BOX],
        'sessions': [],
        'asks': [],
        'on_its_way': [],
        'plans': [],
        'shares': [
            {'id': p['id'], 'name': p['name'], 'given': share, 'got': 20.0, 'why': None}
            for p, share in zip(projects, given, strict=True)
        ],
        **more,
    }


LONG = 'The very long name of a project that somebody wrote out in full and never made shorter'
STILL = (
    'Atlas has stood still since 25 December, 05:11. 33 tickets wait for a machine with macos, and Laptop is'
    ' off. 6 tickets wait for ATL-58, which waits for your answer.'
)


def factory(count: int, quiet: bool = False, long: bool = False) -> dict[str, Any]:
    """A factory with so many projects, as full as it gets. `quiet`: nothing waits and nothing went wrong."""
    names = ['Bakery', 'Kairos', 'Atlas', 'Orchard', 'Ledger', 'Harbour', 'Lantern', 'Compass']
    names += ['Meadow', 'Quarry', 'Willow', 'Beacon']
    given = {1: [100], 2: [65, 35], 5: [35, 25, 20, 20, 0], 12: [17, 13, 5, 10, 0, 9, 8, 8, 8, 8, 7, 7]}[
        count
    ]
    tickets = [(48, 45, 3, 2), (6, 8, 3, 1), (20, 13, 1, 0), (9, 6, 2, 1), (4, 0, 0, 0)]
    days = [
        [6, 7, 28, 29, 14, 9, 8],
        [29, 21, 17, 8, 11, 6, 9],
        [5, 4, 2, 0, 0, 0, 0],
        [2, 5, 6, 8, 9, 12, 3],
    ]
    projects = []
    for i in range(count):
        n = dict(zip(('idea', 'ready', 'building', 'built'), tickets[i % 5], strict=True))
        projects.append(
            project(
                f'{LONG} {i + 1}' if long else names[i],
                i,
                {**n, 'done': 90 + i, 'dropped': 7},
                days=days[i % 4],
                change=[4, -6, 0, -9][i % 4],
                about='What it is, in one sentence of its own.',
                week={'sent': 1, 'alone': 4},
                yesterday=day(9, 4, 0 if quiet else i % 2),
                standstill={'since': 1, 'text': STILL} if i == 2 and not quiet else None,
            )
        )
    ids = [p['id'] for p in projects]
    busy = [
        session(ids[i], words, k)
        for i, id in enumerate(ids)
        if i % 5 not in (2, 4)
        for k, words in enumerate(
            ['A question is a card with pictures', 'Pairing takes one paste', 'A harvest report'][: 3 - i % 2]
        )
    ]
    asks = [
        ask(ids[0], 'May the card with which Bakery asks for your yes look like this?', 1),
        ask(ids[0], 'May the drawing wait when you leave the app?', 2),
        *([ask(ids[3], 'May people sign in with a passkey only?', 3)] if count > 3 else []),
    ]
    return overview(projects, given=given, sessions=busy, asks=[] if quiet else asks)
