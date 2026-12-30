"""A made-up factory for At work (KAI-393): a full day as in design/mock-up/at-work-drawn, with work of this
project and another on two machines, a third machine that is off, a ticket that waits for you, a landing that
runs, tickets that came back and nine that were finished; and a quiet day, on which nothing is at work. Times
are counted back from now, so the hub that runs draws them as they are set."""

import time
from datetime import datetime, timedelta
from typing import Any

from kairos import PROTOCOL, projects, schedule, tickets_write
from kairos.floor import sessions as floor_sessions
from kairos.store import Store
from kairos.who import OWNER

HOUR, MIN = 3600.0, 60.0
NAME = 'Bakery'


def machine(store: Store, id: str, name: str, kind: str, room: int, off_since: float = 0) -> None:
    report = {'name': name, 'kind': kind, 'agents': ['claude-code'], 'room': room, 'protocol': PROTOCOL}
    floor_sessions.hello(store, id, report)
    store.set('machines', {'id': id}, seen=off_since or time.time() + 86400)  # on: seen again much later


def ticket(store: Store, project: str, key: str, title: str, state: str = 'building') -> None:
    tickets_write.add(store, OWNER, project, title, key=key)
    store.set('tickets', {'project': project, 'key': key}, state=state)


Spans = list[tuple[str, float, float | None]]


def session(
    store: Store, project: str, id: str, key: str | None, where: str, spans: Spans, **more: Any
) -> None:
    """A session with its spans of time, in hours back from now: `None` as the end, it still runs."""
    now = time.time()
    first = min(start for _, start, _ in spans) if spans else 0.5
    state = more.pop('state', 'working' if any(end is None for _, _, end in spans) else 'ended')
    fields = {
        'id': id, 'project': project, 'ticket': key, 'machine': where, 'role': 'builder', 'state': state,
        'ours': 1, 'started': now - first * HOUR, 'updated': now, 'at_work': now, 'name': f'builder {key}',
        **more,
    }  # fmt: skip
    store.run(
        f'INSERT INTO sessions ({", ".join(fields)}) VALUES ({", ".join("?" * len(fields))})',  # noqa: S608
        *fields.values(),
    )
    store.run('DELETE FROM clock WHERE session = ?', id)
    for kind, start, end in spans:
        store.add('clock', session=id, project=project, ticket=key, kind=kind, start=now - start * HOUR,
                  end=None if end is None else now - end * HOUR)  # fmt: skip


def move(store: Store, project: str, key: str, state: str, hours: float) -> None:
    store.add('activity', project=project, ticket=key, kind='move', text=state, by='Kairos',
              at=time.time() - hours * HOUR, names={'state': state})  # fmt: skip


def base(store: Store, project: str) -> None:
    projects.update(store, OWNER, project, name=NAME)
    projects.create(store, OWNER, 'orchard', 'Orchard', 'Apples by the crate.', 'https://github.com/me/o.git',
                    {'prefix': 'ORC'})  # fmt: skip
    machine(store, 'mac', 'MacBook', 'laptop', 5)
    machine(store, 'srv', 'Server', 'server', 5)
    store.add('machine_off', machine='mac', start=time.time() - 11 * HOUR, end=time.time() - 10.6 * HOUR)
    store.run('DELETE FROM activity')
    done = [
        'The receipt says who baked it', 'A picture opens full size', 'Tests no longer use the clock',
        'The order form remembers the last order', 'A gift card is a page of its own',
        'The oven shows on the map',
        'Pairing the till takes one paste', 'The button of the card says Send',
        'What is said on one phone shows on the other',
    ]  # fmt: skip
    for n, (title, hours) in enumerate(
        zip(done, (10.4, 9.2, 9.07, 6.2, 2.45, 2.32, 2.0, 1.28, 0.43), strict=True)
    ):
        ticket(store, project, f'T-{n + 1}', title, 'done')
        move(store, project, f'T-{n + 1}', 'Done', hours)
    soon = [(datetime.now() + timedelta(hours=h)).strftime('%H:%M') for h in (1, 2)]  # whatever the hour
    for name, at in zip(('Flaky tests', 'Planted bugs'), soon, strict=True):
        schedule.add(store, OWNER, project, {'name': name, 'role': 'builder', 'every': 'day', 'at': at,
                                             'zone': _zone()})  # fmt: skip
    session(store, project, 'lead', None, 'srv', [('work', 11.0, 10.9)], lead_of=project, role='orchestrator')


def _zone() -> str:
    """The time zone of this machine, so that the schedule says the hours its clock says."""
    offset = datetime.now().astimezone().utcoffset() or timedelta(0)
    hours = int(offset.total_seconds() // 3600)
    return 'UTC' if hours == 0 else f'Etc/GMT{-hours:+d}'


def full(store: Store, project: str) -> dict[str, str]:
    """The full day. Gives the sessions to look at, by what they are."""
    base(store, project)
    machine(store, 'lap', 'Laptop', 'laptop', 3, off_since=time.time() - 5 * HOUR)
    titles = {
        'T-20': 'The baker answers in the conversation with a card',
        'T-21': 'The phone keeps a copy of the orders',
        'T-22': 'A customer adds a photo, a file or a scan',
        'T-23': 'The till keeps its link to the server',
        'T-24': 'Two phones that answer at once',
        'T-25': 'Release the next kit version',
    }
    for key, title in titles.items():
        ticket(store, project, key, title)
    session(store, project, 'w1', 'T-20', 'mac', [('work', 11.8, 10.9)], state='ended')
    session(store, project, 'w2', 'T-20', 'mac', [('work', 10.6, 10.2)], role='reviewer', state='ended')
    move(store, project, 'T-20', 'Built', 10.6)
    move(store, project, 'T-20', 'Building', 10.2)
    session(store, project, 'w3', 'T-20', 'mac', [('work', 5.8, 1.3), ('person', 1.3, None)], state='waiting',
            waiting='May the card ask with two buttons?')  # fmt: skip
    session(store, project, 'a1', 'T-21', 'mac', [('work', 12.5, 9.5)], state='ended')
    session(store, project, 'a2', 'T-21', 'mac', [('work', 8.83, 8.5)], role='reviewer', state='ended')
    move(store, project, 'T-21', 'Built', 8.83)
    move(store, project, 'T-21', 'Building', 8.5)
    session(store, project, 'a3', 'T-21', 'mac', [('work', 7.0, 5.83)], state='ended')
    session(store, project, 'a4', 'T-21', 'mac', [('work', 1.64, 1.22)], role='reviewer', state='ended')
    payload = {'project': project, 'ticket': 'T-21', 'command': 'make land', 'state': 'landing'}
    store.add('jobs', id='land-1', machine='mac', kind='command', payload=payload, state='taken',
              created=time.time() - 4 * MIN, taken=time.time() - 3 * MIN)  # fmt: skip
    session(
        store,
        project,
        'b1',
        'T-22',
        'mac',
        [('work', 10.66, 9.0), ('person', 9.0, 3.22), ('work', 1.0, None)],
    )
    session(store, project, 'c1', 'T-23', 'mac', [('work', 6.82, 4.98)], state='ended')
    session(store, project, 'c2', 'T-23', 'mac', [('work', 4.81, 4.56)], role='reviewer', state='ended')
    move(store, project, 'T-23', 'Built', 4.81)
    move(store, project, 'T-23', 'Building', 4.56)
    session(store, project, 'c3', 'T-23', 'mac', [('work', 0.67, None)])
    session(store, project, 'd1', 'T-24', 'srv', [('work', 9.83, 7.91)], state='ended')
    session(store, project, 'd2', 'T-24', 'srv', [('work', 7.65, 7.32)], role='reviewer', state='ended')
    move(store, project, 'T-24', 'Built', 7.65)
    move(store, project, 'T-24', 'Building', 7.32)
    session(store, project, 'd3', 'T-24', 'srv', [('work', 3.81, 2.64)], state='ended')
    session(store, project, 'd4', 'T-24', 'srv', [('work', 1.0, None)], role='reviewer')
    session(store, project, 'e1', 'T-25', 'srv', [('work', 0.15, None)])
    ticket(store, 'orchard', 'ORC-1', 'Harvest report per field', 'building')
    ticket(store, 'orchard', 'ORC-2', 'Crates by weight', 'building')
    ticket(store, 'orchard', 'ORC-3', 'Every page has one bar', 'building')
    session(store, 'orchard', 'o1', 'ORC-1', 'mac', [('work', 1.9, None)])
    session(store, 'orchard', 'o2', 'ORC-2', 'mac', [('work', 1.2, 0.8), ('work', 0.5, None)])
    session(store, 'orchard', 'o3', 'ORC-3', 'srv', [('work', 8.07, None)])
    said(store, 'e1')
    return {'at work': 'e1', 'waits': 'w3'}


def said(store: Store, id: str) -> None:
    """What the session of the release said and did, as a runner of Claude Code tells it."""
    at = time.time() - 9 * MIN
    lines: list[tuple[str, str, str]] = [
        ('said', '', 'I read the ticket and how the last version went out. The calendars need a new field in '
                     'the kit, '
                     'so this is version 0.5.0.'),
        *[('tool', 'read', f'Read {name}') for name in (
            'CHANGES.md', 'pyproject.toml', 'kit/__init__.py', 'kit/calendar.py', 'kit/fields.py',
            'docs/release.md', 'templates/app.toml', 'templates/README.md', 'tests/test_fields.py')],
        ('said', '', 'The template still names 0.4.0 in two places. I change both and run its tests.'),
        ('tool', 'change', 'Edit templates/app.toml'),
        ('tool', 'change', 'Edit templates/README.md'),
        ('tool', 'test', 'Bash uv run pytest -q'),
        ('tool', 'passed', '212 passed'),
        ('said', '', 'Now the text of the release.'),
    ]  # fmt: skip
    for n, (kind, step, text) in enumerate(lines):
        store.add('session_log', session=id, kind=kind, step=step, text=text, at=at + n * 20)


def quiet(store: Store, project: str) -> None:
    """The quiet day: some was finished, and nothing is at work now."""
    base(store, project)
    ticket(store, project, 'T-30', 'Bread can be ordered for a set day', 'ready')
    session(store, project, 'q1', 'T-9', 'srv', [('work', 3.0, 0.43)], state='ended')
