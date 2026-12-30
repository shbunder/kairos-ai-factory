"""A made-up factory, as full as a real one, for the tests of the frame and for its pictures: two projects,
one with pages of its own, two machines of which one is off, work, questions, documents and branches."""

import time
from typing import Any

from kairos import PROTOCOL, asks, crew, decisions, docs, projects, screens, tickets_write
from kairos.floor import sessions
from kairos.store import Store
from kairos.who import OWNER, Who

HOUR, DAY = 3600.0, 86400.0
BUILDER = Who('agent', 'builder')
OWN = [
    'Before and after', 'Wireframes', 'Oven plan', 'Spoken orders', 'The shop asks first', 'The app as built',
    'The app as designed', "The app's look",
]  # fmt: skip
PLAN = [
    {'title': 'Current session', 'percent': 34, 'resets': '14:00'},
    {'title': 'Current week (all models)', 'percent': 61, 'resets': 'Friday 09:00'},
]
DOCS = {
    'how-we-work': 'How we work',
    'design/the-oven': 'The oven',
    'design/cards': 'Cards',
    'research/bread': 'What people order',
}
TITLES = {
    'idea': ['A loaf can be ordered by voice', 'The receipt says who baked it', 'Show the oven on the map'],
    'ready': ['The order form remembers the last order', 'A gift card is a page of its own'],
    'building': ['A question is a card with pictures', 'The phone keeps a copy of the orders'],
    'built': ['Pairing the till takes one paste'],
    'done': [
        'The button of the card says Send',
        'A picture opens full size',
        'Tests no longer use the clock',
    ],
}


def pages(store: Store, project: str, names: list[str], at: float = 0) -> list[str]:
    """Own pages with these names, in this order: each changed a day before the one in front of it."""
    at = at or time.time()
    ids = []
    for n, name in enumerate(names):
        ids.append(id := f'page-{n + 1}')
        said = {'part': 'text', 'text': f'What stands on **{name}**.'}
        facts = {'part': 'facts', 'items': [{'label': 'Passed', 'value': 41}]}
        now, last = (
            {'title': 'Open now', 'parts': [said, {'part': 'tickets'}]},
            {'title': 'Last run', 'parts': [facts]},
        )
        parts = {'tabs': [last, {'title': 'The run before', 'parts': [facts]}]}
        columns = [[now], [last]] if n > 1 else [[now], [parts]]  # the first has a panel with parts
        if n == 1:  # and the second is one panel with parts: a page with subpages
            columns = [[{'tabs': [now, last]}]]
        content = {'columns': [{'panels': panels} for panels in columns]}
        screens.save(store, OWNER, project, id, name, content, {'about': name})
        store.set('screens', {'project': project, 'id': id}, updated=at - 2 * HOUR - n * DAY)
    return ids


def machine(store: Store, id: str, name: str, kind: str, on: bool, **more: Any) -> None:
    """A machine as the hub has it: one that is on is seen again in a long time, so it stays on."""
    report = {
        'name': name,
        'kind': kind,
        'agents': ['claude-code'],
        'room': 4,
        'system': 'Linux',
        'protocol': PROTOCOL,
        **more,
    }
    sessions.hello(store, id, report)
    store.set('machines', {'id': id}, seen=time.time() + DAY if on else time.time() - 3 * HOUR)


def session(store: Store, project: str, id: str, key: str | None, machine: str, **more: Any) -> None:
    at = time.time()
    store.add('sessions', **{
        'id': id, 'project': project, 'ticket': key, 'machine': machine, 'role': 'builder',
        'name': f'builder {key}', 'state': 'working', 'ours': 1, 'started': at - 50 * 60,
        'updated': at - 60, 'cost': 1.2, **more})  # fmt: skip
    if key and more.get('state') != 'ended':
        store.set('tickets', {'project': project, 'key': key}, session=id)


def fill(store: Store, project: str, own: list[str] | None = None) -> dict[str, str]:
    """Fills `project` and makes a second one. Gives the addresses to look at, each by its name."""
    at = time.time()
    projects.update(store, OWNER, project, about='Bread to order, from three shops.')
    projects.create(store, OWNER, 'orchard', 'Orchard', 'Apples by the crate.', 'https://github.com/me/o.git',
                    {'prefix': 'ORC'})  # fmt: skip
    machine(store, 'box', 'Box', 'server', on=True, plan=PLAN)
    machine(store, 'lap', 'Laptop', 'laptop', on=False)
    keys: dict[str, list[str]] = {}
    n = 0
    for state, titles in TITLES.items():
        for title in titles:
            n += 1
            more = {'done_when': 'Seen in a browser.', 'area': 'shop', 'type': 'bug' if n == 5 else 'story'}
            tickets_write.add(
                store, OWNER, project, title, key=f'T-{n}', body=f'{title}, in every shop.', **more
            )
            store.set(
                'tickets',
                {'project': project, 'key': f'T-{n}'},
                state=state,
                branch=f'story/T-{n}' if n > 5 else '',
            )
            keys.setdefault(state, []).append(f'T-{n}')
    one, two = keys['building']
    session(store, project, 's-1', one, 'box', branch=f'story/{one}', folder='/work/one')
    session(store, project, 's-2', two, 'lap', branch=f'story/{two}', folder='/work/two')
    session(store, project, 's-3', keys['done'][0], 'box', state='ended')
    for text in (
        'I look at the card first, and at where its pictures come from.',
        'The card draws them now.',
    ):
        store.add('session_log', session='s-1', kind='said', text=text, at=at - 300)
        store.add('session_log', session='s-1', kind='tool', text='Read src/card.js', at=at - 290)
    asks.ask(store, OWNER, project, 'May the card with which Thing asks for your yes look like this?',
             'The first: it is the smaller change.', ['Yes', 'Not yet'], one, 's-1')  # fmt: skip
    asks.ask(
        store, OWNER, 'orchard', 'May people sign in with a passkey only?', 'Yes, it is safer.', ['Yes', 'No']
    )
    decisions.record(
        store, OWNER, project, 'The button says Send', 'It is the word people know.', ['Go'], one
    )
    for path, title in DOCS.items():
        docs.save(
            store,
            OWNER,
            project,
            path,
            f'# {title}\n\nA text to read.\n\n## Next\n\n- One\n- `Two`\n\n[Out](https://example.com)',
        )
    screens.put_entry(
        store,
        OWNER,
        project,
        'links',
        {'title': 'The till', 'link': 'https://example.com/t', 'text': 'Its manual'},
    )
    ids = pages(store, project, OWN if own is None else own, at)
    for key, name, ahead in ((one, f'story/{one}', 3), ('', 'try/another-oven', 2), ('', 'old/first-try', 0)):
        subject = f'{key} A change of the oven'.strip()
        data = {'name': name, 'at': at - HOUR, 'ahead': ahead, 'behind': 1, 'subject': subject,
                'files': ['src/card.js'], 'folder': f'/work/{ahead}', 'dirty': ahead == 2,
                'remote': ahead != 2}  # fmt: skip
        store.add('branches', project=project, machine='box', name=name, data=data, seen=at)
    store.add('removed_branches', project=project, name='story/old', commit_sha='c' * 40,
              subject='The oven has a door', made=at - DAY, at=at - HOUR)  # fmt: skip
    crew.invite(store, OWNER, 'ada@example.com', 'Ada')
    base = f'/p/{project}'
    return {
        'home': '/', 'settings': '/settings', 'board': f'{base}/board', 'ticket': f'{base}/board/{one}',
        'at-work': f'{base}/sessions', 'session': f'{base}/sessions/s-1', 'documents': f'{base}/docs',
        'document': f'{base}/docs/design/cards', 'links': f'{base}/screens/links',
        'history': f'{base}/history', 'decisions': f'{base}/history/decisions',
        **({'own-page': f'{base}/screens/{ids[0]}'} if ids else {}),
        **({'own-page-of-parts': f'{base}/screens/{ids[1]}'} if len(ids) > 1 else {}),
        **({'own-page-of-menu': f'{base}/screens/{ids[-1]}'} if len(ids) > 3 else {}),
        'project-settings': f'{base}/settings',
        **{f'project-{part}': f'{base}/settings/{part}' for part in ('agents', 'flow', 'jobs')},
        'people': '/settings/people', 'claude-code': '/settings/claude-code',
    }  # fmt: skip
