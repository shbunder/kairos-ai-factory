"""At work: the last twelve hours on one time line (KAI-393). The hub makes the bars, the gaps, the time
that waited for you and the places in use from what it keeps; these tests hold them for sessions that began
before the twelve hours, that still run, that follow each other, and for a machine that was off."""

from typing import Any

import pytest
from conftest import Hub

from kairos import clock, projects, schedule, tickets_write, timeline
from kairos.floor import sessions as floor_sessions
from kairos.store import Row, Store
from kairos.who import OWNER

HOUR = 3600.0
NOW = 2_000_000_000.0  # the hub's clock in these tests
SINCE = NOW - 12 * HOUR


@pytest.fixture(autouse=True)
def at(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, 'now', lambda: NOW)


def machine(store: Store, id: str = 'box', room: int = 4, seen: float = NOW) -> None:
    floor_sessions.hello(
        store, id, {'name': id.capitalize(), 'kind': 'server', 'room': room, 'agents': ['claude-code']}
    )
    store.set('machines', {'id': id}, seen=seen)


def ticket(store: Store, key: str, title: str = '', project: str = 'thing') -> None:
    tickets_write.add(store, OWNER, project, title or f'Work {key}', key=key)
    store.set('tickets', {'project': project, 'key': key}, state='building')


def session(store: Store, id: str, key: str | None, state: str = 'working', **more: Any) -> None:
    """A session as the hub keeps it, without the spans of its time: `span` writes those."""
    fields = {
        'id': id, 'project': 'thing', 'ticket': key, 'machine': 'box', 'role': 'builder', 'state': state,
        'ours': 1, 'started': NOW - 13 * HOUR, 'updated': NOW, **more,
    }  # fmt: skip
    with store.change():  # the clock leaves alone what is written by hand here
        store.run(
            f'INSERT INTO sessions ({", ".join(fields)}) VALUES ({", ".join("?" * len(fields))})',  # noqa: S608
            *fields.values(),
        )


def span(store: Store, id: str, kind: str, start: float, end: float | None) -> None:
    store.add('clock', session=id, project='thing', ticket=None, kind=kind, start=start, end=end)


def seen(store: Store) -> Row:
    return timeline.at_work(store, OWNER, 'thing')


def bars(row: Row) -> list[tuple[float, float, str]]:
    return [(b['start'], b['end'], b['kind']) for b in row['bars']]


def row_of(told: Row, key: str) -> Row:
    rows = [*told['waits'], *(r for m in told['machines'] for r in m['rows'])]
    return next(r for r in rows if r['ticket'] == key)


@pytest.fixture
def box(store: Store, project: str) -> Store:
    store.run('DELETE FROM clock')
    machine(store)
    return store


def test_a_session_that_began_before_the_twelve_hours_is_cut_at_their_start(box: Store) -> None:
    ticket(box, 'T-1')
    session(box, 's1', 'T-1')
    span(box, 's1', 'work', NOW - 14 * HOUR, NOW - 10 * HOUR)
    span(box, 's1', 'work', NOW - 2 * HOUR, None)  # and it still runs
    one = row_of(seen(box), 'T-1')
    assert bars(one) == [(SINCE, NOW - 10 * HOUR, 'full'), (NOW - 2 * HOUR, NOW, 'full')]  # a gap between
    assert one['now'] and one['who'] == 'Builder' and one['since'] == NOW - 13 * HOUR


def test_sessions_that_follow_each_other_are_bars_of_their_kind_and_touching_ones_are_one(box: Store) -> None:
    ticket(box, 'T-1')
    session(box, 'b1', 'T-1', state='ended')
    span(box, 'b1', 'work', NOW - 6 * HOUR, NOW - 5 * HOUR)
    span(box, 'b1', 'work', NOW - 5 * HOUR, NOW - 4 * HOUR)  # a new span of the same work
    session(box, 'r1', 'T-1', role='reviewer', started=NOW - 3 * HOUR)
    span(box, 'r1', 'work', NOW - 3 * HOUR, None)
    one = row_of(seen(box), 'T-1')
    assert bars(one) == [(NOW - 6 * HOUR, NOW - 4 * HOUR, 'full'), (NOW - 3 * HOUR, NOW, 'edge')]
    assert one['who'] == 'Reviewer' and one['since'] == NOW - 3 * HOUR and one['session'] == 'r1'


def test_the_time_it_waited_for_you_is_bronze_and_it_stands_first(box: Store) -> None:
    ticket(box, 'T-1', 'Asks you')
    ticket(box, 'T-2', 'Works')
    session(box, 's1', 'T-1', state='waiting')
    span(box, 's1', 'work', NOW - 3 * HOUR, NOW - HOUR)
    span(box, 's1', 'person', NOW - HOUR, None)
    session(box, 's2', 'T-2')
    span(box, 's2', 'work', NOW - HOUR, None)
    told = seen(box)
    assert [r['ticket'] for r in told['waits']] == ['T-1']
    assert [r['ticket'] for r in told['machines'][0]['rows']] == ['T-2']  # not twice
    one = told['waits'][0]
    assert bars(one) == [(NOW - 3 * HOUR, NOW - HOUR, 'full'), (NOW - HOUR, NOW, 'you')]
    assert not one['now']  # waiting for you is no wave
    # A session that waits for you takes no place.
    assert told['places']['ours'] == 1 and told['places']['line'][-1]['ours'] == 1


def test_places_in_use_follow_the_work_of_this_project_and_the_others(box: Store) -> None:
    projects.create(box, OWNER, 'other', 'Other', 'Else.', 'https://github.com/me/other.git', {'prefix': 'O'})
    ticket(box, 'T-1')
    session(box, 's1', 'T-1')
    span(box, 's1', 'work', NOW - 4 * HOUR, None)
    session(box, 'o1', None, project='other', state='working')
    span(box, 'o1', 'work', NOW - 2 * HOUR, NOW - HOUR)
    session(box, 'o2', None, project='other', state='working')
    span(box, 'o2', 'work', NOW - HOUR, None)
    told = seen(box)
    line = [(p['at'], p['ours'], p['others'], p['all']) for p in told['places']['line']]
    assert line == [
        (SINCE, 0, 0, 4),
        (NOW - 4 * HOUR, 1, 0, 4),
        (NOW - 2 * HOUR, 1, 1, 4),  # o2 follows o1 at once: one place all along
    ]
    assert (told['places']['all'], told['places']['ours'], told['places']['others']) == (4, 1, 2)
    temple = told['machines'][0]
    assert temple['columns'] == ['ours', 'other', 'other', 'free']
    others = temple['others_row']
    assert others['title'] == 'Other: work without a ticket' and others['who'] == 'Builders'
    assert [(b['start'], b['end']) for b in others['bars']] == [(NOW - 2 * HOUR, NOW)]


def test_a_machine_that_was_off_worked_on_nothing_and_had_no_places(box: Store) -> None:
    machine(box, 'lap', room=2, seen=NOW - 3 * HOUR)  # off since then
    box.add('machine_off', machine='box', start=NOW - 8 * HOUR, end=NOW - 7 * HOUR)
    ticket(box, 'T-1')
    session(box, 's1', 'T-1')
    span(box, 's1', 'work', NOW - 9 * HOUR, None)  # its state said working all along
    told = seen(box)
    assert bars(row_of(told, 'T-1')) == [
        (NOW - 9 * HOUR, NOW - 8 * HOUR, 'full'),
        (NOW - 7 * HOUR, NOW, 'full'),
    ]
    line = [(p['at'], p['ours'], p['all']) for p in told['places']['line']]
    assert line == [
        (SINCE, 0, 6),
        (NOW - 9 * HOUR, 1, 6),
        (NOW - 8 * HOUR, 0, 2),
        (NOW - 7 * HOUR, 1, 6),
        (NOW - 3 * HOUR, 1, 4),
    ]
    assert told['places']['all'] == 4


def test_the_hub_keeps_when_a_machine_was_off(box: Store) -> None:
    from kairos.floor import machines

    box.set('machines', {'id': 'box'}, seen=NOW - 2 * HOUR)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(machines, 'now', lambda: NOW)
        machines.seen_again(box, 'box')
    assert box.all('SELECT machine, start, end FROM machine_off') == [
        {'machine': 'box', 'start': NOW - 2 * HOUR, 'end': NOW}
    ]


def test_a_command_of_the_flow_counts_as_at_work(box: Store) -> None:
    ticket(box, 'T-1')
    session(box, 'b1', 'T-1', state='ended')
    span(box, 'b1', 'work', NOW - 2 * HOUR, NOW - HOUR)
    payload = {'project': 'thing', 'ticket': 'T-1', 'command': 'make land\nmore', 'state': 'building'}
    box.add('jobs', id='j1', machine='box', kind='command', payload=payload, state='taken',
            created=NOW - HOUR, taken=NOW - HOUR + 60)  # fmt: skip
    told = seen(box)
    one = row_of(told, 'T-1')
    assert bars(one) == [(NOW - 2 * HOUR, NOW - HOUR, 'full'), (NOW - HOUR + 60, NOW, 'full')]
    assert one['now'] and one['who'] == 'make land' and one['since'] == NOW - HOUR + 60
    assert told['places']['ours'] == 1 and told['places']['line'][-1]['ours'] == 1


def test_where_it_came_back_and_what_was_finished(box: Store) -> None:
    ticket(box, 'T-1')
    ticket(box, 'T-2', 'Finished one')
    session(box, 's1', 'T-1')
    span(box, 's1', 'work', NOW - HOUR, None)
    for key, state, at in (
        ('T-1', 'Built', NOW - 20 * HOUR),
        ('T-1', 'Building', NOW - 15 * HOUR),  # before the twelve hours
        ('T-1', 'Built', NOW - 3 * HOUR),
        ('T-1', 'Building', NOW - 2 * HOUR),
        ('T-2', 'Done', NOW - 5 * HOUR),
    ):
        box.add(
            'activity',
            project='thing',
            ticket=key,
            kind='move',
            text=state,
            by='x',
            at=at,
            names={'state': state},
        )
    told = seen(box)
    assert row_of(told, 'T-1')['back'] == [NOW - 2 * HOUR]
    assert [(f['key'], f['title'], f['at']) for f in told['finished']] == [
        ('T-2', 'Finished one', NOW - 5 * HOUR)
    ]


def test_what_comes_tonight_is_the_schedule_of_the_next_twelve_hours(box: Store) -> None:
    for name, at in (('Flaky tests', '06:00'), ('Far away', '20:00')):  # it is 03:33 there now
        schedule.add(
            box, OWNER, 'thing', {'name': name, 'role': 'builder', 'every': 'day', 'at': at, 'zone': 'UTC'}
        )
    came = seen(box)['tonight']
    assert all(NOW < one['at'] <= NOW + 12 * HOUR for one in came)
    assert [one['name'] for one in came] == ['Flaky tests']


def test_when_nothing_is_at_work_it_says_why_in_one_sentence(box: Store) -> None:
    told = seen(box)
    assert told['machines'] == [] and told['waits'] == []
    assert told['quiet'] == 'Nothing is at work: no ticket waits to be built.'
    ticket(box, 'T-1')
    assert seen(box)['quiet'] == 'Nothing is at work now, though 1 ticket waits.'
    box.set('machines', {'id': 'box'}, seen=NOW - 2 * HOUR)
    assert seen(box)['quiet'] == 'Nothing is at work: no machine is on.'


def test_the_hub_answers_the_page(hub: Hub, project: str) -> None:
    got = hub.web.get('/api/projects/thing/at-work')
    assert got.status_code == 200
    assert set(got.json()) >= {
        'now',
        'since',
        'places',
        'waits',
        'machines',
        'finished',
        'tonight',
        'log',
        'quiet',
    }
