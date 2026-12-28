"""A worker the owner allowed may also work in a place outside its machine, such as Claude's cloud (KAI-324),
and goes there first (KAI-366, tests/test_cloud_first.py). Such a session takes no place of a machine, has a
number of its own, has only the needs that place has, and its cost is not known. The orchestrator, a
challenge and a session on a schedule never go there.
No real cloud session starts here: the places are reports of a stand-in runner."""

import time

from kairos import projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import handout, machines, shared
from kairos.floor import place as floor_place
from kairos.floor import results as floor_results
from kairos.floor import sessions as floor_sessions
from kairos.floor.scene import OUTSIDE, Reason, Scene, Wish, _outside_used
from kairos.store import Store
from kairos.who import OWNER

PLACE = "Claude's cloud"
WHERE = {
    'claude-code': {'far': False, 'place': ''},
    'claude-cloud': {'far': True, 'place': PLACE},
}
ONE = {'name': 'Box', 'agents': ['claude-code', 'claude-cloud'], 'where': WHERE, 'room': 1}


def _saved(store: Store, project: str, **settings: object) -> None:
    projects.update(store, OWNER, project, settings=settings)


def _cloud_for(store: Store, project: str, role: str, on: bool) -> None:
    agents = projects.get(store, project)['settings']['agents']
    _saved(
        store,
        project,
        agents=[{**one, 'cloud': on} if one['id'] == role else one for one in agents],
    )


def _ticket(store: Store, project: str, key: str, needs: list[str] | None = None) -> None:
    fields = {'needs': needs} if needs else {}
    tickets_write.add(store, OWNER, project, f'Work {key}', key=key, state='ready', **fields)


def _where(
    store: Store, project: str, key: str, role: str = 'builder'
) -> tuple[str, str, Reason | None, str]:
    """Where a session of this ticket goes now, as the rules choose it: (machine, agent, reason, sentence)."""
    here = Scene(store, project)
    wish = Wish(tickets.get(store, project, key), OWNER, role)
    return floor_place._place_at(here, wish)


def _fill(store: Store, project: str, key: str) -> str:
    """Starts a session of `key` on the machine, so that it has its one place taken."""
    started = floor_sessions.start(store, OWNER, project, key)
    return started['machine']


def test_with_every_place_taken_an_allowed_worker_starts_outside_and_another_waits(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', ONE)
    _ticket(store, project, 'T-1')
    _ticket(store, project, 'T-2')
    assert _fill(store, project, 'T-1') == 'box'  # the machine's one place, before the worker was allowed out
    _cloud_for(store, project, 'builder', True)

    machine, agent, reason, sentence = _where(store, project, 'T-2')
    assert (machine, agent, reason) == ('box', 'claude-cloud', None)
    assert sentence == f'Runs in {PLACE}, through Box: work goes there first.'

    # The same worker, not allowed: it waits, and the ticket says that the machine is full.
    _cloud_for(store, project, 'builder', False)
    machine, agent, reason, _ = _where(store, project, 'T-2')
    assert machine == '' and agent == '' and reason is not None and reason.rule == 'room'
    assert reason.text.startswith('Box is full')


def test_with_a_free_place_on_the_machine_an_allowed_worker_still_goes_outside_first(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', {**ONE, 'room': 2})
    _cloud_for(store, project, 'builder', True)
    _ticket(store, project, 'T-1')
    machine, agent, reason, _ = _where(store, project, 'T-1')
    assert (machine, agent, reason) == ('box', 'claude-cloud', None)


def test_a_ticket_with_a_need_the_place_outside_lacks_never_goes_there_and_says_why(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', {**ONE, 'has': ['docker']})
    _ticket(store, project, 'T-1', needs=['docker'])
    _ticket(store, project, 'T-2')
    assert _fill(store, project, 'T-2') == 'box'  # the one place is taken by a ticket with no needs
    _cloud_for(store, project, 'builder', True)

    machine, agent, reason, _ = _where(store, project, 'T-1')
    assert machine == '' and agent == ''
    assert reason is not None
    assert f'Not outside the machines: it needs docker, and {PLACE} does not have all of it.' in reason.text


def test_a_cloud_session_takes_no_place_of_its_machine(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', ONE)
    store.add(
        'sessions', id='outside-1', project=project, machine='box', role='builder', name='builder T-9',
        state='working', ours=1, branch='story/T-9', agent='claude-cloud', started=time.time(),
        updated=time.time(), costed=0,
    )  # fmt: skip
    room, at_work, held, waiting = floor_place._room(store, 'box')
    assert (room, at_work, held, waiting) == (1, 0, 0, 0)
    assert floor_place._free(store, 'box') == 1


def test_a_place_outside_has_a_number_of_its_own(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', ONE)
    now = time.time()
    for number in range(OUTSIDE):
        store.add(
            'sessions', id=f'out-{number}', project=project, machine='box', role='builder',
            name=f'builder T-{number}', state='working', ours=1, branch='', agent='claude-cloud',
            started=now, updated=now, costed=0,
        )  # fmt: skip
    store.add(
        'sessions', id='own-now', project=project, machine='box', role='builder', name='builder T-0',
        state='working', ours=1, branch='', agent='', started=now, updated=now,
    )  # fmt: skip
    assert _outside_used(store, 'claude-cloud') == OUTSIDE
    _cloud_for(store, project, 'builder', True)
    _ticket(store, project, 'T-1')
    # The machine's one place is taken by its own session, and the place outside has its number taken.
    machine, agent, reason, _ = _where(store, project, 'T-1')
    assert machine == '' and agent == ''
    assert reason is not None and f'{PLACE} is full: all {OUTSIDE} places there are taken.' in reason.text


def test_the_orchestrator_a_challenge_and_a_schedule_never_go_outside(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', ONE)
    _cloud_for(store, project, 'builder', True)
    _cloud_for(store, project, 'orchestrator', True)
    _ticket(store, project, 'T-1')
    store.add(
        'sessions', id='full', project=project, machine='box', role='builder', name='builder T-0',
        state='working', ours=1, branch='', agent='', started=time.time(), updated=time.time(),
    )  # fmt: skip
    assert (
        floor_place._may_outside(projects.get(store, project)['settings'], 'orchestrator', False, '') is False
    )
    assert floor_place._may_outside(projects.get(store, project)['settings'], 'builder', True, '') is False
    assert (
        floor_place._may_outside(projects.get(store, project)['settings'], 'challenger', False, '') is False
    )
    assert (
        floor_place._may_outside(projects.get(store, project)['settings'], 'builder', False, 'box') is False
    )


def test_a_session_outside_its_machine_has_no_cost_known_and_the_page_says_so(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', ONE)
    store.add(
        'sessions', id='outside-2', project=project, machine='box', role='builder', name='builder T-8',
        state='ended', ours=1, branch='', agent='claude-cloud', started=time.time(), updated=time.time(),
        costed=0, cost=0,
    )  # fmt: skip
    row = shared.session(store, 'outside-2')
    shown = floor_place._placed(store, row, machines.machines(store))
    assert shown['cost'] is None
    assert shown['place'] == f'{PLACE}, through Box'


def test_a_session_outside_counts_with_the_usual_cost_of_its_project(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', ONE)
    now = time.time()
    for number in range(2):  # the project's usual session costs 2 dollars
        store.add(
            'sessions', id=f'own-{number}', project=project, machine='box', role='builder', name='b',
            state='ended', ours=1, branch='', agent='claude-code', started=now, updated=now, cost=2.0,
        )  # fmt: skip
    store.add(
        'sessions', id='outside-3', project=project, machine='box', role='builder', name='b',
        state='ended', ours=1, branch='', agent='claude-cloud', started=now, updated=now, costed=0, cost=0,
    )  # fmt: skip
    # Own sessions: 2 + 2. The outside one counts as the usual 2, weighted as every cost is: now, so 2.
    assert round(handout.use(store, now)[project], 6) == 6.0


def test_the_cloud_setting_is_yes_or_no(store: Store, project: str) -> None:
    agents = projects.get(store, project)['settings']['agents']
    bad = [{**one, 'cloud': 'yes'} if one['id'] == 'builder' else one for one in agents]
    try:
        _saved(store, project, agents=bad)
    except Refused as problem:
        assert 'yes or no' in str(problem)
    else:
        raise AssertionError('a cloud setting that is not yes or no was accepted')


def _cloud_builder_handed_in(store: Store, project: str, key: str, outcome: str = 'success') -> None:
    """A builder that worked outside its machine on `key`, and handed in its result (`outcome`)."""
    now = time.time()
    store.add(
        'sessions', id=f'cloud-{key}', project=project, machine='box', role='builder', name=f'builder {key}',
        state='working', ours=1, branch=f'story/{key}', agent='claude-cloud', started=now, updated=now,
        costed=0, ticket=key,
    )  # fmt: skip
    floor_results.hold(
        store,
        f'cloud-{key}',
        {'outcome': outcome, 'summary': 'It builds.', 'report': '', 'commit': 'abc1234'},
    )
    floor_results.settle(store, shared.session(store, f'cloud-{key}'), 'ended', '', refused=False)


def test_a_cloud_builder_that_handed_in_its_result_is_not_started_again_by_kairos(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', ONE)
    projects.update(store, OWNER, project, settings={'coordinator': True})
    _cloud_for(store, project, 'builder', True)
    tickets_write.add(store, OWNER, project, 'Work T-1', key='T-1', state='building')
    _cloud_builder_handed_in(store, project, 'T-1')

    assert (
        handout.hand_out(store) == []
    )  # the ticket stays in building, and no second builder starts by itself
    # The owner may still start one by hand: the rule holds only what Kairos starts.
    assert floor_sessions.start(store, OWNER, project, 'T-1')['role'] == 'builder'
