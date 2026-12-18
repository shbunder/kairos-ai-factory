"""Why nobody works on a ticket: the board says the one reason, and starting a session goes by it too."""

import json
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import Hub, People, listening, until

from kairos import floor, projects, tickets
from kairos.errors import Refused
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Row, Store, new_id, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
AGENT = Who('agent', 'a laptop')


def settings(store: Store, **changes: object) -> None:
    projects.update(store, OWNER, 'thing', settings=changes)


def ready(store: Store, *keys: str, box: Row | None = None, **changes: object) -> None:
    """Tickets that can start, in a project that starts them by itself."""
    floor.hello(store, 'box', box or BOX)
    for key in keys or ('T-1',):
        tickets.add(store, OWNER, 'thing', 'Work', key=key, state='ready')
    settings(store, **{'auto': True, **changes})


def had(store: Store, number: int, key: str | None = 'T-1', role: str = 'tester', **more: object) -> None:
    for _ in range(number):
        fields = {'project': 'thing', 'machine': 'box', 'state': 'ended', 'started': now(), **more}
        store.add('sessions', id=new_id(), ours=1, ticket=key, role=role, updated=now(), **fields)


def board(store: Store, who: Who = OWNER) -> dict[str, Row]:
    return {t['key']: t for t in floor.board(store, who, 'thing')}


def why(store: Store, key: str = 'T-1', who: Who = OWNER) -> Row:
    """As the board says it. The ticket itself never says something else."""
    said = board(store, who)[key]['why']
    assert floor.ticket(store, who, 'thing', key)['why'] == said
    return said


def holds(store: Store, rule: str, *words: str, key: str = 'T-1') -> None:
    """Nobody can start it, by itself or by hand, and whoever tries hears what the board says."""
    said = why(store, key)
    assert (said['rule'], said['starts']) == (rule, False), said
    assert all(word in said['text'] for word in words), said['text']
    assert key not in floor.dispatch(store)
    with pytest.raises(Refused) as no:
        floor.start(store, boss(store), 'thing', key)
    assert no.value.said == said['text']
    assert tickets.get(store, 'thing', key)['session'] is None


def left_alone(store: Store, rule: str, *words: str, key: str = 'T-1') -> None:
    """It does not start by itself, and whoever may hand out work can start it."""
    said = why(store, key)
    assert (said['rule'], said['starts']) == (rule, True), said
    assert all(word in said['text'] for word in words), said['text']
    assert key not in floor.dispatch(store)
    assert floor.start(store, boss(store), 'thing', key)['state'] == 'queued'
    assert board(store)[key]['why'] is None  # now somebody works on it


def boss(store: Store) -> Who:
    if not store.one("SELECT 1 FROM sessions WHERE id = 'boss'"):
        store.add(
            'sessions', id='boss', project='thing', machine='box', role='orchestrator', state='working',
            ours=1, lead_of='', started=now() - 2 * floor.DAY, updated=now(),
        )  # fmt: skip
    return Who('agent', 'orchestrator', 'thing', 'boss')


def test_a_free_ticket_says_that_it_starts_and_does(store: Store, project: str) -> None:
    ready(store)
    assert (why(store)['rule'], why(store)['starts']) == ('soon', True)
    assert floor.dispatch(store) == ['T-1']
    assert why(store) is None


def test_it_waits_for_another_ticket(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    tickets.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    holds(store, 'waits', 'T-1 waits for T-2 to be done')
    settings(store, free_when='landed')
    assert 'T-1 waits for T-2 to be on the main branch' in why(store)['text']
    tickets.edit(store, OWNER, project, 'T-1', needs_test=True)
    assert 'T-1 waits for T-2 to be done' in why(store)['text']


def test_a_gate_waits_for_what_is_under_it(store: Store, project: str) -> None:
    """Also one that is to move on when a session takes it: then what is under it must be as far as that."""
    ready(store, 'T-2', gate_workers={'ready': 'lander', 'landed': 'tester'})
    tickets.add(store, OWNER, project, 'Under it', key='T-1')
    tickets.add(store, OWNER, project, 'Both', key='G-1', type='gate', state='ready', covers=['T-1'])
    holds(store, 'waits', 'G-1 waits for T-1 to come as far as Building', key='G-1')


def test_it_is_for_a_person(store: Store, project: str) -> None:
    ready(store)
    tickets.edit(store, OWNER, project, 'T-1', assignee='@owner')
    holds(store, 'person', 'T-1 is for The owner')
    assert floor.start(store, OWNER, project, 'T-1')['role'] == 'builder'  # a person may hand it on


def only_the_owner_in_building(store: Store) -> None:
    states = projects.get(store, 'thing')['settings']['states']
    settings(store, states=[{**s, 'owner': True} if s['id'] == 'building' else s for s in states])


def test_only_the_owner_moves_tickets_to_the_state_it_goes_to(store: Store, project: str) -> None:
    ready(store)
    only_the_owner_in_building(store)
    holds(store, 'owner', 'Only the owner can move a ticket to Building', 'the owner starts it')
    assert tickets.get(store, project, 'T-1')['state'] == 'ready'
    assert floor.start(store, OWNER, project, 'T-1')['state'] == 'queued'
    assert tickets.get(store, project, 'T-1')['state'] == 'building'


def test_what_the_owner_moved_there_starts_by_itself(store: Store, project: str) -> None:
    ready(store)
    only_the_owner_in_building(store)
    tickets.move(store, OWNER, project, 'T-1', 'building')
    assert why(store)['rule'] == 'soon' and floor.dispatch(store) == ['T-1']


def test_waking_one_up_does_not_move_its_ticket_past_the_owner_either(store: Store, project: str) -> None:
    ready(store, auto=False)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    floor.end(store, id, 'ended')
    tickets.move(store, OWNER, project, 'T-1', 'ready')
    only_the_owner_in_building(store)
    with pytest.raises(Refused, match='Only the owner can move a ticket to Building'):
        floor.say(store, boss(store), id, 'Go on')
    assert floor.session(store, id)['state'] == 'ended'
    assert tickets.get(store, project, 'T-1')['state'] == 'ready'
    floor.say(store, OWNER, id, 'Go on')
    assert tickets.get(store, project, 'T-1')['state'] == 'building'


def test_it_had_as_many_sessions_as_a_ticket_gets(store: Store, project: str) -> None:
    ready(store, sessions_per_ticket=2)
    had(store, 2)
    holds(store, 'ticket_full', 'T-1 had 2 sessions', 'raise the number')


def test_the_state_it_goes_to_is_full(store: Store, project: str) -> None:
    ready(store, at_most={'building': 1})
    tickets.add(store, OWNER, project, 'Other', key='T-2', state='building')
    holds(store, 'state_full', 'Building is full: at most 1, now T-2')


def test_its_agent_does_as_many_as_it_does_at_once(store: Store, project: str) -> None:
    team = [{**one, 'at_once': 1} for one in projects.DEFAULTS['agents']]
    ready(store, 'T-1', 'T-2', agents=team)
    floor.start(store, OWNER, project, 'T-2')
    holds(store, 'agent_full', 'Builder is at work on 1, and does at most 1 at once')


def test_the_day_is_full(store: Store, project: str) -> None:
    ready(store, sessions_per_day=3)
    had(store, 3, None)
    holds(store, 'day_full', '3 sessions in the last 24 hours', 'raise the number')


def test_no_machine_is_on(store: Store, project: str) -> None:
    ready(store)
    store.run('UPDATE machines SET seen = seen - 120')
    holds(store, 'machine', 'No machine with claude-code is on')
    settings(store, machine='box')
    holds(store, 'machine', 'Box is off')


def test_the_machine_does_not_take_this_project(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'repos': ['github.com/other/*']})
    holds(store, 'machine', 'Box does not take this project')
    floor.hello(store, 'two', {**BOX, 'name': 'Two', 'repos': []})
    holds(store, 'machine', 'No machine that is on takes this project')
    floor.hello(store, 'two', {**BOX, 'name': 'Two', 'repos': ['github.com/Someone/*']})
    settings(store, machine='')
    assert floor.start(store, OWNER, project, 'T-1')['machine'] == 'two'


def test_the_machine_is_full(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2', box={**BOX, 'room': 1})
    floor.start(store, OWNER, project, 'T-2')
    holds(store, 'room', 'Box is full', '1 at work')
    floor.hello(store, 'two', {**BOX, 'name': 'Two', 'room': 1})
    assert why(store)['rule'] == 'soon'  # there is room on another one
    assert floor.dispatch(store) == ['T-1']
    tickets.add(store, OWNER, project, 'More', key='T-3', state='ready')
    holds(store, 'room', 'Every machine', 'is full', key='T-3')


def test_a_session_held_for_a_place_goes_first(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'room': 1})
    had(store, 1, None, state='held')
    holds(store, 'room', 'Box is full', '1 held')


def test_it_was_tried_too_often(store: Store, project: str) -> None:
    ready(store)
    had(store, floor.TRIES, role='builder')
    left_alone(store, 'tried', 'Builder', f'{floor.TRIES} times')


def test_the_plan_is_too_full(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'plan': [{'title': 'Current week', 'percent': 93, 'resets': 'Dec 20, 9am'}]})
    left_alone(store, 'plan', '93%', 'Box', 'Current week', 'Dec 20, 9am')


def test_the_project_does_not_start_work_by_itself(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2', auto=False)
    left_alone(store, 'by_hand', 'does not start work by itself')
    settings(store, coordinator=True)
    left_alone(store, 'by_hand', 'orchestrator', key='T-2')


def test_no_agent_works_where_it_stands(store: Store, project: str) -> None:
    ready(store, workers={})
    left_alone(store, 'nobody', 'No agent', 'Ready')


def test_what_nobody_can_lift_by_hand_goes_first(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'room': 1, 'plan': [{'title': 'Week', 'percent': 99}]}, auto=False)
    had(store, 1, None, state='working')
    assert why(store)['rule'] == 'room'
    tickets.edit(store, OWNER, project, 'T-1', assignee='@owner')
    assert why(store)['rule'] == 'person'
    tickets.add(store, OWNER, project, 'First', key='T-2')
    tickets.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    assert why(store)['rule'] == 'waits'


def test_only_what_waits_for_an_agent_says_why(store: Store, project: str) -> None:
    ready(store, auto=False)
    for state in ('idea', 'building', 'built', 'landed', 'done'):
        tickets.add(store, OWNER, project, 'Work', key=f'T-{state}', state=state)
    says = {key for key, row in board(store).items() if row['why']}
    assert says == {'T-1', 'T-building', 'T-built'}  # an idea is not to start, and nobody is next on landed


def test_every_ready_ticket_has_somebody_or_a_reason_and_it_is_true(store: Store, project: str) -> None:
    """A mixed board. What the board calls free is what starts, in that order, until something is full."""
    ready(store, *(f'T-{n}' for n in range(1, 9)), at_most={'building': 3}, auto=True)
    tickets.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    tickets.edit(store, OWNER, project, 'T-3', assignee='@owner')
    had(store, 6, 'T-4')
    had(store, 3, 'T-5', 'builder')
    soon = [key for key, row in board(store).items() if row['why']['rule'] == 'soon']
    assert soon == ['T-2', 'T-6', 'T-7', 'T-8']
    assert floor.dispatch(store) == ['T-2', 'T-6', 'T-7']
    after = board(store)
    assert all(row['session'] or row['why'] for row in after.values())
    assert after['T-8']['why']['rule'] == 'state_full'


def test_others_read_nothing_of_another_project(people: People, project: str) -> None:
    store = people.store
    bob = people.invite('bob', thing='member')
    ready(store, box={**BOX, 'room': 1})
    projects.create(store, OWNER, 'secret', 'Secret', '', 'https://github.com/someone/secret')
    had(store, 1, None, project='secret', state='working', name='builder SECRET-1')
    assert '1 at work' in why(store)['text']
    (row,) = bob.get('/api/projects/thing/tickets').raise_for_status().json()
    assert row['why']['text'] == 'Box is full: the ticket can start when a place there is free.'
    one = bob.get('/api/projects/thing/tickets/T-1').raise_for_status().json()
    assert one['why'] == row['why']


def test_a_new_project_or_repository_starts_at_once(store: Store, project: str) -> None:
    """A runner names a repository in `setup` only after it heard of it and fetched it. Until then nothing
    says that the machine does not take it. An older runner does not tell what it allows."""
    for allowed in ({'repos': ['github.com/someone/*']}, {}):
        floor.hello(store, 'box', {**BOX, 'setup': {'other': {'fetch': '', 'push': ''}}, **allowed})
        key = tickets.add(store, OWNER, project, 'Work', state='ready')['key']
        assert why(store, key)['rule'] == 'by_hand'
        assert floor.start(store, OWNER, project, key)['machine'] == 'box'
    projects.update(store, OWNER, project, repos=[{'name': 'kit', 'address': 'https://example.com/kit'}])
    floor.hello(store, 'box', {**BOX, 'repos': ['github.com/someone/*']})
    tickets.add(store, OWNER, project, 'Work', key='K-1', state='ready', repo='kit')
    holds(store, 'machine', 'Box does not take the repository kit', key='K-1')


def test_a_real_runner_says_what_it_takes_with_its_first_words(
    store: Store, go: Callable[..., Any], repo: Path
) -> None:
    go(repos=('github.com/someone/*',))
    said = floor.machines(store)[0]['report']['repos']
    assert said == ['github.com/someone/*']
    tickets.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    assert why(store)['rule'] == 'machine'  # the project of this test is a folder
    projects.create(store, OWNER, 'new', 'New', '', 'https://github.com/someone/new')
    tickets.add(store, OWNER, 'new', 'Work', key='N-1', state='ready')
    assert floor.ticket(store, OWNER, 'new', 'N-1')['why']['rule'] == 'by_hand'


def test_its_repository_is_gone(store: Store, project: str) -> None:
    """The owner may take a repository out of a project while tickets still name it."""
    projects.update(store, OWNER, project, repos=[{'name': 'more', 'address': 'https://example.com/more'}])
    ready(store, 'T-2')
    tickets.add(store, OWNER, project, 'Work', key='T-1', state='ready', repo='more')
    projects.update(store, OWNER, project, repos=[])
    holds_still(store, 'repo', 'no repository called more')
    assert floor.dispatch(store) == ['T-2']


def test_its_state_is_gone(store: Store, project: str) -> None:
    ready(store)
    ticket_is(state='limbo')(store)
    holds(store, 'strange', 'This project has no state limbo')


def test_the_project_has_no_address_yet(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'repos': ['github.com/other/*']})
    projects.update(store, OWNER, project, repo='')
    holds(store, 'repo', 'no repository yet')


def test_nothing_starts_by_itself_in_an_archived_project(store: Store, project: str) -> None:
    ready(store)
    projects.update(store, OWNER, project, archived=True)
    left_alone(store, 'archived', 'archived')


def holds_still(store: Store, rule: str, *words: str, key: str = 'T-1') -> None:
    """As `holds`, without a round of starting."""
    said = why(store, key)
    assert (said['rule'], said['starts']) == (rule, False), said
    assert all(word in said['text'] for word in words), said['text']
    with pytest.raises(Refused) as no:
        floor.start(store, OWNER, 'thing', key)
    assert no.value.said == said['text']


# What can be gone, empty or strange, written past every check, as an older version or a fault may have
# left it. Each with the one ticket T-1; T-2 has nothing to do with it.
def ticket_is(**fields: object) -> Callable[[Store], None]:
    return lambda store: store.set('tickets', {'project': 'thing', 'key': 'T-1'}, **fields)


def setting_is(**fields: object) -> Callable[[Store], None]:
    def put(store: Store) -> None:
        now_is = projects.get(store, 'thing')['settings']
        store.set('projects', {'id': 'thing'}, settings={**now_is, **fields})

    return put


def another(**told: object) -> Callable[[Store], None]:
    """One more machine, that comes first. What it says is kept as it is, past the check of what it says."""
    return lambda store: store.put('machines', ('id',), id='a-box', seen=now(), report=told)


AGENTS = projects.DEFAULTS['agents']
STRANGE: dict[str, Callable[[Store], None]] = {
    'a repository that is gone': ticket_is(repo='more'),
    'a state that is gone': ticket_is(state='limbo'),
    'no state': ticket_is(state=''),
    'an agent that is gone': ticket_is(assignee='painter'),
    'an agent with a strange id': ticket_is(assignee='../x y'),
    'a lead': ticket_is(assignee='product'),
    'a person who is gone': ticket_is(assignee='@nobody'),
    'nobody in particular': ticket_is(assignee='@'),
    'waits for one that is gone': ticket_is(blocked_by=['T-99']),
    'waits for itself': ticket_is(blocked_by=['T-1']),
    'a gate over one that is gone': ticket_is(type='gate', covers=['T-99']),
    'a gate over itself': ticket_is(type='gate', covers=['T-1']),
    'a gate in a state that is gone': ticket_is(type='gate', covers=['T-2'], state='limbo'),
    'a type that is gone': ticket_is(type='riddle'),
    'an area that is gone': ticket_is(area='cellar'),
    'a session that is gone': ticket_is(session='nowhere'),
    'a branch that cannot be': ticket_is(branch='..'),
    'an area on a machine that is gone': setting_is(areas={'cellar': 'gone'}),
    'an agent on a machine that is gone': setting_is(
        agents=[*AGENTS, {'id': 'painter', 'name': 'Painter', 'machine': 'gone'}]
    ),
    'an agent with no name': setting_is(agents=[*AGENTS, {'id': 'painter'}]),
    'workers in a state that is gone': setting_is(workers={'limbo': 'painter', 'ready': 'builder'}),
    'an empty worker': setting_is(workers={'building': '', 'ready': 'builder'}),
    'limits on a state that is gone': setting_is(at_most={'limbo': 0}),
    'free when landed, with no such state': setting_is(
        free_when='landed', states=[s for s in projects.DEFAULTS['states'] if s['id'] != 'landed']
    ),
    'a machine that says nothing': another(),
    'a machine that says all of it wrong': another(
        name=3, agents='claude-code', room='many', plan=[None], setup=[], repos='all', runner=1
    ),
    'a machine with strange words in it': another(
        name='', agents=[''], room=-4, plan=[{}, {'title': None}], setup={}, repos=['', '[', '*/../*'],
        runner='x',
    ),
}  # fmt: skip


def stands_up(store: Store) -> None:
    """The whole board is shown, every ticket has somebody or a reason, starting hears the same reason, and
    T-2, which has nothing to do with it, starts."""
    rows = board(store)
    assert {'T-1', 'T-2'} <= set(rows)
    for key, row in rows.items():
        assert row['session'] or row['why'], key
        assert floor.ticket(store, OWNER, 'thing', key)['why'] == row['why']
    assert rows['T-2']['why']['rule'] == 'soon', rows['T-2']['why']
    floor.tell_reasons(store, {})
    one = rows['T-1']
    started = floor.dispatch(store)
    assert 'T-2' in started
    if not one['session'] and not one['why']['starts']:
        assert 'T-1' not in started
        now_says = board(store)['T-1']['why']['text']
        with pytest.raises(Refused) as no:
            floor.start(store, boss(store), 'thing', 'T-1')
        assert no.value.said == now_says


@pytest.mark.parametrize('what', STRANGE)
def test_one_strange_thing_takes_down_no_board(store: Store, project: str, what: str) -> None:
    ready(store, 'T-1', 'T-2')
    if 'area' in what or 'agent on' in what:
        ticket_is(area='cellar', assignee='painter' if 'agent on' in what else '')(store)
    STRANGE[what](store)
    stands_up(store)


def test_many_strange_things_together_take_down_no_board(store: Store, project: str) -> None:
    """Boards with several strange tickets, beside strange settings and machines."""
    ready(store, 'T-1', 'T-2')
    clean = store.one("SELECT * FROM tickets WHERE key = 'T-1'") or {}
    was = projects.get(store, project)['settings']
    for seed in range(60):
        chance = random.Random(seed)  # noqa: S311 - to try many, the same each time
        store.run('DELETE FROM sessions')
        store.run("DELETE FROM machines WHERE id = 'a-box'")
        store.run("UPDATE tickets SET session = NULL, state = 'ready'")
        store.set('tickets', {'project': project, 'key': 'T-1'}, **clean)
        store.set('projects', {'id': project}, settings=was)
        for what in chance.sample(list(STRANGE), 5):
            STRANGE[what](store)
        stands_up(store)


def test_a_fault_in_a_rule_is_the_reason_of_that_ticket_alone(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also one that nobody thought of."""

    def breaks(here: floor.Scene, wish: floor.Wish) -> None:
        if wish.ticket['key'] == 'T-1':
            raise KeyError('what')

    ready(store, 'T-1', 'T-2')
    monkeypatch.setattr(floor, 'STOPS', (breaks, *floor.STOPS))
    holds_still(store, 'strange', 'cannot tell whether T-1 can start')
    assert floor.dispatch(store) == ['T-2']


def test_a_start_that_breaks_stops_no_other(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tickets.claim

    def breaks(*given: Any, **more: Any) -> Row:
        if given[3] == 'T-1':
            raise KeyError('what')
        return real(*given, **more)

    ready(store, 'T-1', 'T-2')
    monkeypatch.setattr(tickets, 'claim', breaks)
    assert floor.dispatch(store) == ['T-2']


def test_an_open_page_hears_of_every_reason_that_changed(store: Store, project: str) -> None:
    """Also of what nothing else tells: time that passes, a machine, its plan, work on another project."""
    ready(store, box={**BOX, 'room': 1}, sessions_per_day=2)
    told: dict[str, list[Any]] = {}
    floor.tell_reasons(store, told)
    seen = why(store)['text']
    plan = {'title': 'Week', 'percent': 91}

    def says(**more: object) -> Callable[[], None]:
        return lambda: store.set('machines', {'id': 'box'}, seen=now(), report={**BOX, 'room': 1, **more})

    changes: list[tuple[str, Callable[[], object]]] = [
        ('takes it no more', says(repos=[])),
        ('takes it again', says()),
        ('has no such agent', says(agents=[])),
        ('its plan is full', says(plan=[plan])),
        ('its plan is fuller', says(plan=[{**plan, 'percent': 97}])),
        ('is full', lambda: had(store, 1, None, project='secret', state='working')),
        ('has a place again', lambda: store.run('DELETE FROM sessions')),
        ('is off', lambda: store.run('UPDATE machines SET seen = seen - 120')),
        ('is on again', says()),
        ('the day is full', lambda: had(store, 2, None, role='product')),
        ('the day is over', lambda: store.run('UPDATE sessions SET started = started - ?', floor.DAY)),
    ]
    for what, change in changes:
        change()
        assert why(store)['text'] != seen, what
        seen = why(store)['text']
        before = store.count
        floor.tell_reasons(store, told)
        assert store.news(before, 0)[1] == [(project, 'tickets')], what
        before = store.count
        floor.tell_reasons(store, told)
        assert store.count == before, f'{what}: told twice'


def test_the_clock_of_the_hub_tells_it(store: Store, project: str, tmp_path: Path) -> None:
    ready(store, box={**BOX, 'room': 1}, auto=False)
    with listening(make_hub(Settings(data=tmp_path / 'data'), store, ticks=0.05)):
        until(lambda: store.news(0, 0)[1])
        time.sleep(0.3)
        before = store.count
        had(store, 1, None, project='secret', state='working')
        until(lambda: (project, 'tickets') in store.news(before, 0)[1])


def test_the_tool_board_says_why_and_what_can_start(hub: Hub, project: str) -> None:
    store = hub.store
    ready(store, 'T-1', 'T-2', 'T-3', auto=False)
    tickets.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    tickets.add(store, OWNER, project, 'An idea', key='T-4')
    told = tool(hub, 'board')
    assert told['can_start'] == ['T-2', 'T-3']
    said = {t['key']: t.get('why') for t in told['tickets']}
    assert said == {**{key: row['why'] and row['why']['text'] for key, row in board(store).items()}}
    assert 'T-1 waits for T-2' in said['T-1'] and said['T-4'] is None


def tool(hub: Hub, name: str, **given: object) -> Row:
    call = {'name': name, 'arguments': {'project': 'thing', **given}}
    told = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': call}
    accept = {'Accept': 'application/json, text/event-stream'}
    answer = hub.web.post('/mcp/', json=told, headers={**hub.key('agent'), **accept})
    return json.loads(answer.text[answer.text.index('{') :])['result']['structuredContent']


def test_reading_a_long_board_stays_quick(store: Store, project: str) -> None:
    """It grows with the number of tickets, not with its square: four times as many take not much more than
    four times as long. Before, it was ten times and more."""

    def more(first: int, last: int) -> float:
        with store.change():
            for n in range(first, last):
                after = [f'A-{n - 1}'] if n > first else []
                tickets.add(store, OWNER, project, 'Work', key=f'A-{n}', state='ready', blocked_by=after)
        tries = []
        for _ in range(5):
            began = time.process_time()
            assert len(floor.board(store, OWNER, project)) >= last
            tries.append(time.process_time() - began)
        return min(tries)

    ready(store)
    few = more(0, 100)
    assert more(100, 400) < few * 9
