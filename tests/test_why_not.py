"""Why nobody works on a ticket: the board says the one reason, and starting a session goes by it too."""

import json
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import Hub, People, listening, until

from kairos import projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import board as floor_board
from kairos.floor import machines as floor_machines
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import rules, scene, shared
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Row, Store, new_id, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
AGENT = Who('agent', 'a laptop')


def settings(store: Store, **changes: object) -> None:
    projects.update(store, OWNER, 'thing', settings=changes)


def ready(store: Store, *keys: str, box: Row | None = None, **changes: object) -> None:
    """Tickets that can start."""
    floor_sessions.hello(store, 'box', box or BOX)
    for key in keys or ('T-1',):
        tickets_write.add(store, OWNER, 'thing', 'Work', key=key, state='ready')
    if changes:
        settings(store, **changes)


def had(store: Store, number: int, key: str | None = 'T-1', role: str = 'reviewer', **more: object) -> None:
    for _ in range(number):
        fields = {'project': 'thing', 'machine': 'box', 'state': 'ended', 'started': now(), **more}
        store.add('sessions', id=new_id(), ours=1, ticket=key, role=role, updated=now(), **fields)


def board(store: Store, who: Who = OWNER) -> dict[str, Row]:
    return {t['key']: t for t in floor_board.board(store, who, 'thing')}


def why(store: Store, key: str = 'T-1', who: Who = OWNER) -> Row:
    """As the board says it. The ticket itself never says something else."""
    said = board(store, who)[key]['why']
    assert floor_board.ticket(store, who, 'thing', key)['why'] == said
    return said


def holds(store: Store, rule: str, *words: str, key: str = 'T-1') -> None:
    """Nobody can start it, and whoever tries hears what the board says."""
    said = why(store, key)
    assert (said['rule'], said['starts']) == (rule, False), said
    assert all(word in said['text'] for word in words), said['text']
    with pytest.raises(Refused) as no:
        floor_sessions.start(store, boss(store), 'thing', key)
    assert no.value.said == said['text']
    assert tickets.get(store, 'thing', key)['session'] is None


def left_alone(store: Store, rule: str, *words: str, key: str = 'T-1') -> None:
    """It does not start by itself, and whoever may hand out work can start it."""
    said = why(store, key)
    assert (said['rule'], said['starts']) == (rule, True), said
    assert all(word in said['text'] for word in words), said['text']
    assert floor_sessions.start(store, boss(store), 'thing', key)['state'] == 'queued'
    assert board(store)[key]['why'] is None  # now somebody works on it


def hand_out(store: Store) -> list[str]:
    """The orchestrator tries every ticket nobody has, in the order of the board. Those that started."""
    started = []
    for key, row in board(store).items():
        if not row['session']:
            try:
                floor_sessions.start(store, boss(store), 'thing', key)
                started.append(key)
            except Refused:
                pass
    return started


def boss(store: Store) -> Who:
    if not store.one("SELECT 1 FROM sessions WHERE id = 'boss'"):
        store.add(
            'sessions', id='boss', project='thing', machine='box', role='orchestrator', state='working',
            ours=1, lead_of='', started=now() - 2 * shared.DAY, updated=now(),
        )  # fmt: skip
    return Who('agent', 'orchestrator', 'thing', 'boss')


def test_it_waits_for_another_ticket(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    holds(store, 'waits', 'T-1 waits for T-2 to be done')


def test_it_is_for_a_person(store: Store, project: str) -> None:
    ready(store)
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='@owner')
    holds(store, 'person', 'T-1 is for The owner')
    assert floor_sessions.start(store, OWNER, project, 'T-1')['role'] == 'builder'  # a person may hand it on


def only_the_owner_in_building(store: Store) -> None:
    states = projects.get(store, 'thing')['settings']['states']
    settings(store, states=[{**s, 'owner': True} if s['id'] == 'building' else s for s in states])


def test_only_the_owner_moves_tickets_to_the_state_it_goes_to(store: Store, project: str) -> None:
    ready(store)
    only_the_owner_in_building(store)
    holds(store, 'owner', 'Only the owner can move a ticket to Building', 'the owner starts it')
    assert tickets.get(store, project, 'T-1')['state'] == 'ready'
    assert floor_sessions.start(store, OWNER, project, 'T-1')['state'] == 'queued'
    assert tickets.get(store, project, 'T-1')['state'] == 'building'


def test_what_the_owner_moved_there_can_start(store: Store, project: str) -> None:
    ready(store)
    only_the_owner_in_building(store)
    tickets_move.move(store, OWNER, project, 'T-1', 'building')
    assert why(store)['rule'] == 'by_hand' and hand_out(store) == ['T-1']


def test_waking_one_up_does_not_move_its_ticket_past_the_owner_either(store: Store, project: str) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    floor_sessions.end(store, id, 'ended')
    tickets_move.move(store, OWNER, project, 'T-1', 'ready')
    only_the_owner_in_building(store)
    with pytest.raises(Refused, match='Only the owner can move a ticket to Building'):
        floor_orchestrator.say(store, boss(store), id, 'Go on')
    assert shared.session(store, id)['state'] == 'ended'
    assert tickets.get(store, project, 'T-1')['state'] == 'ready'
    floor_orchestrator.say(store, OWNER, id, 'Go on')
    assert tickets.get(store, project, 'T-1')['state'] == 'building'


def test_it_had_as_many_sessions_as_a_ticket_gets(store: Store, project: str) -> None:
    ready(store, builder_starts_per_ticket=2)
    had(store, 2, role='builder')
    holds(store, 'ticket_full', 'T-1 had 2 builder starts', 'Go on')


def test_the_state_it_goes_to_is_full(store: Store, project: str) -> None:
    ready(store, at_most={'building': 1})
    tickets_write.add(store, OWNER, project, 'Other', key='T-2', state='building')
    holds(store, 'state_full', 'Building is full: at most 1, now T-2')


def test_its_agent_does_as_many_as_it_does_at_once(store: Store, project: str) -> None:
    team = [{**one, 'at_once': 1} for one in projects.DEFAULTS['agents']]
    ready(store, 'T-1', 'T-2', agents=team)
    floor_sessions.start(store, OWNER, project, 'T-2')
    holds(store, 'agent_full', 'Builder is at work on 1, and does at most 1 at once')


def test_the_day_is_full(store: Store, project: str) -> None:
    ready(store, sessions_per_day=3)
    had(store, 3, None)
    holds(store, 'day_full', '3 sessions in the last 24 hours', 'raise the number')


def test_no_machine_is_on(store: Store, project: str) -> None:
    ready(store)
    store.run('UPDATE machines SET seen = seen - 120')
    holds(store, 'machine', 'No machine with claude-code is on')
    with pytest.raises(Refused, match='Box is off'):
        floor_sessions.start(store, OWNER, 'thing', 'T-1', machine='box')


def test_the_machine_does_not_take_this_project(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'repos': ['github.com/other/*']})
    holds(store, 'machine', 'Box does not take this project')
    floor_sessions.hello(store, 'two', {**BOX, 'name': 'Two', 'repos': []})
    holds(store, 'machine', 'No machine that is on takes this project')
    floor_sessions.hello(store, 'two', {**BOX, 'name': 'Two', 'repos': ['github.com/Someone/*']})
    assert floor_sessions.start(store, OWNER, project, 'T-1')['machine'] == 'two'


def test_the_machine_is_full(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2', box={**BOX, 'room': 1})
    floor_sessions.start(store, OWNER, project, 'T-2')
    holds(store, 'room', 'Box is full', '1 at work')
    floor_sessions.hello(store, 'two', {**BOX, 'name': 'Two', 'room': 1})
    assert why(store)['rule'] == 'by_hand'  # there is room on another one
    assert hand_out(store) == ['T-1']
    tickets_write.add(store, OWNER, project, 'More', key='T-3', state='ready')
    holds(store, 'room', 'Every machine', 'is full', key='T-3')


def test_a_session_held_for_a_place_goes_first(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'room': 1})
    had(store, 1, None, state='held')
    holds(store, 'room', 'Box is full', '1 held')


def test_the_plan_is_too_full(store: Store, project: str) -> None:
    plan = [{'title': 'Current week', 'percent': 93, 'resets': 'Dec 20, 9am'}]
    ready(store, box={**BOX, 'plan': plan}, coordinator=True)
    left_alone(store, 'plan', '93%', 'Box', 'Current week', 'Dec 20, 9am')


def test_the_project_does_not_start_work_by_itself(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    left_alone(store, 'by_hand', 'does not start work by itself')
    settings(store, coordinator=True)
    left_alone(store, 'by_hand', 'Kairos starts it when its turn comes', key='T-2')


def test_what_nobody_can_lift_by_hand_goes_first(store: Store, project: str) -> None:
    ready(store, box={**BOX, 'room': 1, 'plan': [{'title': 'Week', 'percent': 99}]})
    had(store, 1, None, state='working')
    assert why(store)['rule'] == 'room'
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='@owner')
    assert why(store)['rule'] == 'person'
    tickets_write.add(store, OWNER, project, 'First', key='T-2')
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    assert why(store)['rule'] == 'waits'


def test_only_what_waits_for_an_agent_says_why(store: Store, project: str) -> None:
    states = projects.get(store, project)['settings']['states']
    checked = {'id': 'checked', 'title': 'Checked', 'column': 'active'}  # a state no agent works in
    ready(store, states=[*states[:4], checked, *states[4:]])
    for state in ('idea', 'building', 'built', 'checked', 'done'):
        tickets_write.add(store, OWNER, project, 'Work', key=f'T-{state}')
        if state != 'idea':
            tickets_move.move(store, OWNER, project, f'T-{state}', state)
    says = {key for key, row in board(store).items() if row['why']}
    # an idea is not to start; nobody is next on checked, which is in progress, so it says so too
    assert says == {'T-1', 'T-building', 'T-built', 'T-checked'}
    assert board(store)['T-checked']['why']['rule'] == 'nobody_next'


NOBODY_SAYS = "No agent works on tickets in Built. Choose one in the project's settings, under Flow."


def built_with_nobody(store: Store, project: str, key: str = 'T-2') -> None:
    settings(store, workers={'ready': 'builder', 'building': 'builder', 'built': ''})
    tickets_write.add(store, OWNER, project, 'Work', key=key, state='built')


def test_a_ticket_in_progress_that_nobody_is_next_on_says_so(store: Store, project: str) -> None:
    ready(store)
    built_with_nobody(store, project)
    holds(store, 'nobody_next', 'No agent works on tickets in Built', 'Flow', key='T-2')
    assert board(store)['T-2']['why']['text'] == NOBODY_SAYS
    assert board(store)['T-1']['why']['rule'] == 'by_hand'  # the ready ticket is not changed by it


def test_the_reason_of_a_state_with_nobody_is_on_the_tool_board(hub: Hub, project: str) -> None:
    ready(hub.store)
    built_with_nobody(hub.store, project)
    said = {t['key']: t.get('why') for t in tool(hub, 'board')['tickets']}
    assert said['T-2'] == NOBODY_SAYS


def test_a_person_has_a_ticket_in_progress_and_no_agent_says_nothing(store: Store, project: str) -> None:
    built_with_nobody(store, project)
    tickets_write.edit(store, OWNER, project, 'T-2', assignee='@owner')
    assert board(store)['T-2']['why'] is None
    assert floor_board.ticket(store, OWNER, project, 'T-2')['why'] is None


def test_an_agent_that_is_next_on_a_ticket_in_progress_is_no_reason_of_nobody(
    store: Store, project: str
) -> None:
    built_with_nobody(store, project)
    tickets_write.edit(store, OWNER, project, 'T-2', assignee='reviewer')
    assert board(store)['T-2']['why']['rule'] != 'nobody_next'


def test_the_orchestrator_is_told_of_a_state_with_nobody_once(store: Store, project: str) -> None:
    built_with_nobody(store, project)
    floor_board.tell_nobody(store)
    floor_board.tell_nobody(store)  # a later round says nothing new
    told = store.all("SELECT * FROM activity WHERE project = ? AND kind = 'nobody'", project)
    assert [one['text'] for one in told] == [NOBODY_SAYS]
    news = floor_orchestrator._news(store, project, 0)
    assert [one['kind'] for one in news if one['kind'] == 'nobody'] == ['nobody']
    assert floor_orchestrator._wakes(told[0])  # the news wakes it
    settings(store, workers={'ready': 'builder', 'building': 'builder', 'built': 'reviewer'})
    floor_board.tell_nobody(store)  # somebody is next on it again: nothing to tell
    settings(store, workers={'ready': 'builder', 'building': 'builder', 'built': ''})
    floor_board.tell_nobody(store)  # and when nobody is again, it is told again
    told = store.all("SELECT * FROM activity WHERE project = ? AND kind = 'nobody'", project)
    assert len(told) == 2


def test_every_ready_ticket_has_somebody_or_a_reason_and_it_is_true(store: Store, project: str) -> None:
    """A mixed board. What the board calls free is what can be started, until something is full."""
    ready(store, *(f'T-{n}' for n in range(1, 9)), at_most={'building': 3})
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    tickets_write.edit(store, OWNER, project, 'T-3', assignee='@owner')
    had(store, 6, 'T-4', role='builder')
    free = [key for key, row in board(store).items() if row['why']['starts']]
    assert free == ['T-2', 'T-5', 'T-6', 'T-7', 'T-8']
    assert hand_out(store) == ['T-2', 'T-5', 'T-6']
    after = board(store)
    assert all(row['session'] or row['why'] for row in after.values())
    assert after['T-7']['why']['rule'] == after['T-8']['why']['rule'] == 'state_full'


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


def test_a_new_project_starts_at_once(store: Store, project: str) -> None:
    """A runner names a repository in `setup` only after it heard of it and fetched it. Until then nothing
    says that the machine does not take it."""
    for allowed in ({'repos': ['github.com/someone/*']}, {}):
        floor_sessions.hello(store, 'box', {**BOX, 'setup': {'other': {'fetch': '', 'push': ''}}, **allowed})
        key = tickets_write.add(store, OWNER, project, 'Work', state='ready')['key']
        assert why(store, key)['rule'] == 'by_hand'
        assert floor_sessions.start(store, OWNER, project, key)['machine'] == 'box'


def test_a_real_runner_says_what_it_takes_with_its_first_words(
    store: Store, go: Callable[..., Any], repo: Path
) -> None:
    go(repos=('github.com/someone/*',))
    said = floor_machines.machines(store)[0]['report']['repos']
    assert said == ['github.com/someone/*']
    tickets_write.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    assert why(store)['rule'] == 'machine'  # the project of this test is a folder
    projects.create(store, OWNER, 'new', 'New', '', 'https://github.com/someone/new')
    tickets_write.add(store, OWNER, 'new', 'Work', key='N-1', state='ready')
    assert floor_board.ticket(store, OWNER, 'new', 'N-1')['why']['rule'] == 'by_hand'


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
        floor_sessions.start(store, OWNER, 'thing', key)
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
    'a state that is gone': ticket_is(state='limbo'),
    'no state': ticket_is(state=''),
    'an agent that is gone': ticket_is(assignee='painter'),
    'an agent with a strange id': ticket_is(assignee='../x y'),
    'the orchestrator': ticket_is(assignee='orchestrator'),
    'a person who is gone': ticket_is(assignee='@nobody'),
    'nobody in particular': ticket_is(assignee='@'),
    'waits for one that is gone': ticket_is(blocked_by=['T-99']),
    'waits for itself': ticket_is(blocked_by=['T-1']),
    'a type that is gone': ticket_is(type='riddle'),
    'an area that is gone': ticket_is(area='cellar'),
    'a session that is gone': ticket_is(session='nowhere'),
    'a branch that cannot be': ticket_is(branch='..'),
    'an agent on a machine that is gone': setting_is(
        agents=[*AGENTS, {'id': 'painter', 'name': 'Painter', 'machine': 'gone'}]
    ),
    'an agent with no name': setting_is(agents=[*AGENTS, {'id': 'painter'}]),
    'workers in a state that is gone': setting_is(workers={'limbo': 'painter', 'ready': 'builder'}),
    'an empty worker': setting_is(workers={'building': '', 'ready': 'builder'}),
    'limits on a state that is gone': setting_is(at_most={'limbo': 0}),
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
        assert floor_board.ticket(store, OWNER, 'thing', key)['why'] == row['why']
    assert rows['T-2']['why']['rule'] == 'by_hand', rows['T-2']['why']
    floor_board.tell_reasons(store, {})
    one = rows['T-1']
    started = hand_out(store)
    assert 'T-2' in started
    if not one['session'] and not one['why']['starts']:
        assert 'T-1' not in started
        now_says = board(store)['T-1']['why']['text']
        with pytest.raises(Refused) as no:
            floor_sessions.start(store, boss(store), 'thing', 'T-1')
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

    def breaks(here: scene.Scene, wish: scene.Wish) -> None:
        if wish.ticket['key'] == 'T-1':
            raise KeyError('what')

    ready(store, 'T-1', 'T-2')
    monkeypatch.setattr(rules, 'STOPS', (breaks, *rules.STOPS))
    holds_still(store, 'strange', 'cannot tell whether T-1 can start')
    assert hand_out(store) == ['T-2']


def test_an_open_page_hears_of_every_reason_that_changed(store: Store, project: str) -> None:
    """Also of what nothing else tells: time that passes, a machine, its plan, work on another project."""
    ready(store, box={**BOX, 'room': 1}, sessions_per_day=2, coordinator=True)
    told: dict[str, list[Any]] = {}
    floor_board.tell_reasons(store, told)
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
        ('the day is over', lambda: store.run('UPDATE sessions SET started = started - ?', shared.DAY)),
    ]
    for what, change in changes:
        change()
        assert why(store)['text'] != seen, what
        seen = why(store)['text']
        before = store.count
        floor_board.tell_reasons(store, told)
        assert store.news(before, 0)[1] == [(project, 'tickets')], what
        before = store.count
        floor_board.tell_reasons(store, told)
        assert store.count == before, f'{what}: told twice'


def test_the_clock_of_the_hub_tells_it(store: Store, project: str, tmp_path: Path) -> None:
    ready(store, box={**BOX, 'room': 1})
    with listening(make_hub(Settings(data=tmp_path / 'data'), store, ticks=0.05)):
        until(lambda: store.news(0, 0)[1])
        time.sleep(0.3)
        before = store.count
        had(store, 1, None, project='secret', state='working')
        until(lambda: (project, 'tickets') in store.news(before, 0)[1])


def test_the_tool_board_says_why_and_what_can_start(hub: Hub, project: str) -> None:
    store = hub.store
    ready(store, 'T-1', 'T-2', 'T-3')
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    tickets_write.add(store, OWNER, project, 'An idea', key='T-4')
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


def grow(store: Store, project: str, first: int, last: int) -> None:
    with store.change():
        for n in range(first, last):
            after = [f'A-{n - 1}'] if n > first else []
            tickets_write.add(store, OWNER, project, 'Work', key=f'A-{n}', state='ready', blocked_by=after)


def reads(store: Store, project: str, monkeypatch: pytest.MonkeyPatch, tickets_now: int) -> tuple[int, int]:
    """What reading the board asks of the database: how many questions, and how many rows come back. Counted,
    not timed, so the load of the machine cannot change it."""
    asked: list[str] = []
    came = [0]
    real = store.all

    def counted(sql: str, *values: Any) -> list[Row]:
        rows = real(sql, *values)
        came[0] += len(rows)
        return rows

    monkeypatch.setattr(store, 'all', counted)
    store._db.set_trace_callback(asked.append)
    try:
        assert len(floor_board.board(store, OWNER, project)) == tickets_now
    finally:
        store._db.set_trace_callback(None)
    return len(asked), came[0]


def grows_as_a_line(few: tuple[int, int], many: tuple[int, int]) -> bool:
    """Four times the tickets: the questions stay about the same, and the rows about four times as many.
    A square would be sixteen times."""
    (asked_few, rows_few), (asked_many, rows_many) = few, many
    return asked_many <= asked_few * 2 and rows_many <= rows_few * 6


def test_reading_a_long_board_stays_quick(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The board asks the database a fixed number of questions and reads one row per ticket, so four times as
    many tickets are not more than about four times the work."""
    ready(store)
    grow(store, project, 0, 100)
    few = reads(store, project, monkeypatch, 101)
    grow(store, project, 100, 400)
    assert grows_as_a_line(few, reads(store, project, monkeypatch, 401))


def test_a_square_in_reading_a_board_is_seen(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On purpose: each ticket reads every other ticket. The check above must say no to that."""
    real = floor_board._why_nobody

    def every_other(here: scene.Scene, ticket: Row) -> Any:
        here.store.all('SELECT key FROM tickets WHERE project = ?', here.id)
        return real(here, ticket)

    ready(store)
    grow(store, project, 0, 100)
    monkeypatch.setattr(floor_board, '_why_nobody', every_other)
    few = reads(store, project, monkeypatch, 101)
    grow(store, project, 100, 400)
    assert not grows_as_a_line(few, reads(store, project, monkeypatch, 401))
