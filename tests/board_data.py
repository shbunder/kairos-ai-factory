"""A board as full as a real one, for the tests of the board and its pictures (KAI-391): a hundred open
tickets with long titles, in a flow with five steps, some at work, some sent back, some held by a
question; and what was finished on the days of the last week."""

import time

from frame_data import machine, session

from kairos import asks, projects, tickets_move, tickets_write
from kairos.store import Store
from kairos.who import OWNER, Who

DAY = 86400.0
AGENT = {'kind': 'agent'}


def command(text: str, where: str = 'ticket') -> dict:
    branch = 'main' if where == 'fresh' else ''
    return {
        'kind': 'command', 'command': text, 'minutes': 30, 'where': where, 'branch': branch, 'to': '',
        'one_at_a_time': False,
    }  # fmt: skip


STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'landing', 'title': 'Landing', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
# Builder, make check, Reviewer, the owner's yes, make land: five steps.
PHASES = {
    'building': {'steps': [AGENT, command('make check')], 'back': 'building'},
    'built': {'steps': [AGENT, {'kind': 'person', 'who': '@owner', 'look': False}], 'back': 'building'},
    'landing': {'steps': [command('make land', 'fresh')], 'back': 'building'},
}
WORKERS = {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'}
WORDS = [
    'The phone keeps its own copy of the conversation, and shows it when the network is away for a while',
    'Two phones of one member that answer the same question at once',
    'A member adds a photo, a file or a scan to a message with the plus',
    'The link of the app to the server holds up when it is refused',
    'Yes, No and Stop are tested on every kind of phone we support',
    'Settings screen for a connection, with its name and when it was last used',
    'Search in what was said, also in conversations of a year ago',
    'The kit says its version, and the app says when a newer one is there',
]


def title(n: int) -> str:
    return f'{WORDS[n % len(WORDS)]} ({n})'


def flow(store: Store, project: str, states: list[dict] | None = None, phases: dict | None = None) -> None:
    settings = {'states': states or STATES, 'phases': phases or PHASES, 'workers': WORKERS, 'at_most': {}}
    projects.update(store, OWNER, project, settings={**settings, 'lands': False, 'coordinator': True})


def add(store: Store, project: str, key: str, state: str, **more: object) -> None:
    tickets_write.add(store, OWNER, project, title(int(key.split('-')[1])), key=key)
    store.set('tickets', {'project': project, 'key': key}, state=state, **more)


def fill(store: Store, project: str) -> dict[str, list[str]]:
    """A hundred open tickets and what was finished in the last week. Gives the keys of each kind."""
    flow(store, project)
    machine(store, 'box', 'Box', 'server', on=True)
    keys: dict[str, list[str]] = {}
    n = 0

    def one(kind: str, state: str, **more: object) -> str:
        nonlocal n
        n += 1
        key = f'T-{n}'
        add(store, project, key, state, **more)
        keys.setdefault(kind, []).append(key)
        return key

    for _ in range(40):
        one('idea', 'idea')
    for _ in range(21):
        one('free', 'ready')
    first = one('building', 'building', branch='story/one', phase_steps={'state': 'building', 'at': 0})
    for _ in range(14):
        one('after', 'ready', blocked_by=[first])
    for _ in range(6):
        key = one('question', 'ready')
        asks.add(
            store, Who('agent', 'builder', project, 'over'), project, f'Which colour for {key}?', ticket=key
        )
    both = one('both', 'ready', blocked_by=[first])  # two reasons: another ticket, and a question
    asks.add(store, Who('agent', 'builder', project, 'over'), project, 'And this one?', ticket=both)
    for _ in range(
        6
    ):  # its last builder ended without handing it on: only the owner or the orchestrator starts it
        session(store, project, f'e-{n + 1}', one('still', 'ready'), 'box', state='ended')
    for state, at in (
        ('building', 1),
        ('building', 0),
        ('built', 0),
        ('built', 1),
        ('built', 1),
        ('landing', 0),
    ):
        one('way', state, branch=f'story/{n + 1}', phase_steps={'state': state, 'at': at})
    for state, at in (('building', 0), ('building', 1), ('built', 0), ('building', 0), ('landing', 0)):
        one('way', state, branch=f'story/{n + 1}', phase_steps={'state': state, 'at': at})
    there = (50, 9, 40, 70, 125, 260, 300, 330, 45, 190, 75, 3)  # minutes each is where it is
    for key, minutes in zip([first, *keys['way']], there, strict=True):
        store.set('tickets', {'project': project, 'key': key}, updated=time.time() - minutes * 60)
    session(store, project, 's-1', first, 'box', branch='story/one')
    session(store, project, 's-2', keys['way'][1], 'box')
    session(store, project, 's-3', keys['way'][2], 'box', role='reviewer')
    sent_back = keys['way'][7]
    review = {'project': project, 'ticket': sent_back, 'role': 'reviewer', 'state': 'built', 'report': ''}
    store.add('results', session='r-1', outcome='failed', summary='No.', at=time.time() - DAY, **review)
    finished(store, project, [3, 8, 0, 5, 12, 2, 4])
    return keys


def finished(store: Store, project: str, per_day: list[int], today: float | None = None) -> None:
    """So many tickets finished on each of the last days, today last. `today`: a moment of that day, for a
    test that sets the clock of the hub."""
    n = 1000
    today = time.time() if today is None else today
    for back, count in enumerate(reversed(per_day)):
        for _ in range(count):
            n += 1
            key = f'T-{n}'
            add(store, project, key, 'ready')
            tickets_move.move(store, OWNER, project, key, 'done')
            store.run(
                "UPDATE activity SET at = ? WHERE project = ? AND ticket = ? AND kind = 'move'",
                today - back * DAY - n,
                project,
                key,
            )
    for m in range(30):  # and some long before
        key = f'T-{2000 + m}'
        add(store, project, key, 'done')
