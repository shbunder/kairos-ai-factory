"""A made-up project with every setting in use, for the tests of the settings and for their pictures."""

import time
from typing import Any

from frame_data import DAY, HOUR, PLAN, fill, machine
from test_schedule import found

from kairos import crew, projects, schedule, tickets_move
from kairos.floor import machines
from kairos.floor import sessions as floor_sessions
from kairos.store import Store
from kairos.who import OWNER

PLACE = "Claude's cloud"
OFFERS = {
    'claude-code': {
        'models': [{'id': 'opus', 'name': 'Opus'}, {'id': 'sonnet', 'name': 'Sonnet'}],
        'efforts': ['low', 'medium', 'high'],
    },
    'claude-cloud': {'models': [{'id': 'opus', 'name': 'Opus'}], 'efforts': []},
}
WHERE = {'claude-code': {'far': False, 'place': ''}, 'claude-cloud': {'far': True, 'place': PLACE}}
MAKE = {'kind': 'command', 'minutes': 60, 'where': 'ticket', 'branch': '', 'to': '', 'one_at_a_time': False}
SETTINGS: dict[str, Any] = {
    'states': [
        {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
        {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
        {'id': 'building', 'title': 'Building', 'column': 'active'},
        {'id': 'built', 'title': 'Built', 'column': 'active'},
        {'id': 'landing', 'title': 'Landing', 'column': 'active'},
        {'id': 'ondev', 'title': 'On dev', 'column': 'active'},
        {'id': 'done', 'title': 'Done', 'column': 'closed'},
        {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
    ],
    'workers': {'ready': 'builder', 'building': 'builder', 'built': 'reviewer', 'landing': '', 'ondev': ''},
    'phases': {
        'building': {'steps': [{'kind': 'agent'}, {**MAKE, 'command': 'make check'}], 'back': 'building'},
        'built': {'steps': [{'kind': 'agent'}], 'back': 'building'},
        'landing': {
            'steps': [
                {
                    **MAKE,
                    'command': 'make land',
                    'minutes': 180,
                    'where': 'fresh',
                    'branch': 'main',
                    'to': 'main',
                    'one_at_a_time': True,
                    'together': 5,
                }
            ],
            'back': 'building',
        },
        'ondev': {'steps': [{**MAKE, 'command': 'make deploy-dev', 'minutes': 45}], 'back': 'building'},
    },
    'agents': [
        {'id': 'orchestrator', 'name': 'Orchestrator', 'at_once': 0, 'model': 'opus', 'effort': 'high'},
        {'id': 'builder', 'name': 'Builder', 'at_once': 3, 'model': 'opus', 'effort': 'high', 'cloud': True},
        {'id': 'reviewer', 'name': 'Reviewer', 'at_once': 0, 'model': 'opus', 'effort': 'high'},
        {'id': 'sweeper', 'name': 'Sweeper', 'at_once': 1, 'cloud': True},
    ],
    'coordinator': True,
    'setup': 'uv sync',
    'check': 'make check',
    'land': 'A reviewer looks first. Landing merges onto the newest main, checks it and pushes.',
    'reserve': 10,
    'schedule_lines': 25,
    'schedule_dollars': 15,
}
JOBS = ['planted-bugs', 'flaky-tests', 'tidy-board', 'check-speed', 'hollow-tests', 'missing-tests',
        'dead-code', 'stale-documents', 'tangled-logic', 'security', 'layers', 'wordy-text']  # fmt: skip


def settings(store: Store, project: str, jobs: list[str] | None = None) -> dict[str, str]:
    """Fills `project` with one of everything there is to set. Gives the addresses, as `fill` does."""
    looks = fill(store, project)
    more = {
        'agents': list(OFFERS),
        'where': WHERE,
        'offers': OFFERS,
        'has': ['chromium'],
        'repos': ['github.com/*'],
        'plan': PLAN,
        'model': 'opus',
    }
    machine(store, 'box', 'Box', 'server', on=True, **more)
    machines.ask_words(store, 'box')
    projects.update(store, OWNER, project, settings=SETTINGS)
    ada = store.all('SELECT id FROM people')[0]['id']
    crew.let_into(store, OWNER, ada, project, 'member')
    for n, job in enumerate(JOBS if jobs is None else jobs):
        id = schedule.add(store, OWNER, project, {'job': job, 'zone': 'Europe/Brussels'})['id']
        if n < 5:  # they ran: the first found something, the others nothing
            store.add('sessions', id=f'job-{n}', project=project, machine='box', role='sweeper', name=job,
                      state='working', ours=1, schedule=id, most={'minutes': 60, 'cost': 0},
                      started=time.time() - HOUR / 3, updated=time.time(), cost=1.0)  # fmt: skip
            if n == 0:
                taken, *_ = found(store, {'id': 'job-0'}, 'A loaf of no weight', 'An oven that is off')
                tickets_move.move(store, OWNER, project, taken, 'ready')
            floor_sessions.end(store, f'job-{n}', 'ended')
    if jobs is None:
        schedule.add(store, OWNER, project, {
            'name': 'Prove the shop', 'commands': 'make prove', 'every': 'day', 'starts': 'new',
            'moves': 'live', 'minutes': 40, 'zone': 'Europe/Brussels'})  # fmt: skip
    store.set('machines', {'id': 'box'}, seen=time.time() + DAY)
    return looks
