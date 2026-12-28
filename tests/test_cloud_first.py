"""Work goes to a place outside the machines first, such as Claude's cloud, and Kairos sorts what has to run
on a machine (KAI-366). For a worker the owner allowed there, the first that decides it stands:

| Work | Where |
|---|---|
| Commands of a phase, the orchestrator, a challenge, a session on the schedule | A machine |
| A ticket that needs what the cloud lacks, or work that is on one machine only | The machine that has it |
| Every other builder and reviewer | The cloud, while it has a place |
| The same, when the cloud is full, out of reach or failed twice for this ticket | A machine, at once |

No real cloud session starts here: the places are reports of a stand-in runner."""

import time

import pytest

from kairos import PROTOCOL, __version__, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import commands, scene
from kairos.floor import place as floor_place
from kairos.floor import sessions as floor_sessions
from kairos.floor.scene import OUTSIDE, Reason, Scene, Wish
from kairos.store import Store
from kairos.who import OWNER, Who

PLACE = "Claude's cloud"
TAKES = 'github.com/someone/*'  # the repository of the project in conftest
WHERE = {
    'claude-code': {'far': False, 'place': ''},
    'claude-cloud': {'far': True, 'place': PLACE},
}
HAS = {'claude-cloud': ['linux', 'node', 'uv', 'browser']}
BOX = {
    'name': 'Box', 'agents': ['claude-code', 'claude-cloud'], 'where': WHERE, 'far_has': HAS, 'room': 3,
    'repos': [TAKES], 'has': ['linux', 'docker'],
}  # fmt: skip
MAC = {'name': 'Mac', 'agents': ['claude-code'], 'room': 3, 'repos': [TAKES], 'has': ['macos', 'xcodebuild']}


def _cloud_for(
    store: Store, project: str, on: bool = True, roles: tuple[str, ...] = ('builder', 'reviewer')
) -> None:
    agents = projects.get(store, project)['settings']['agents']
    told = [{**one, 'cloud': on} if one['id'] in roles else one for one in agents]
    projects.update(store, OWNER, project, settings={'agents': told})


def _ticket(
    store: Store, project: str, key: str, state: str = 'ready', needs: list[str] | None = None
) -> None:
    fields = {'needs': needs} if needs else {}
    tickets_write.add(store, OWNER, project, f'Work {key}', key=key, state=state, **fields)


def _where(
    store: Store, project: str, key: str, role: str = 'builder', line: dict | None = None
) -> tuple[str, str, Reason | None, str]:
    """Where a session of this ticket goes now, as the rules choose it: (machine, agent, reason, sentence)."""
    here = Scene(store, project)
    ticket = tickets.get(store, project, key) if key else {'key': '', 'area': '', 'state': ''}
    return floor_place._place_at(here, Wish(ticket, OWNER, role, line=line))


def _in_cloud(store: Store, project: str, n: int, key: str = 'X') -> None:
    """`n` sessions at work in the cloud, through Box."""
    for number in range(n):
        store.add(
            'sessions', id=f'cloud-{key}-{number}', project=project, machine='box', role='builder',
            name='builder', state='working', ours=1, branch='', agent='claude-cloud', started=time.time(),
            updated=time.time(), costed=0,
        )  # fmt: skip


def _failed_in_cloud(store: Store, project: str, key: str, number: int) -> None:
    """A start of a builder on `key` in the cloud that failed before it said anything."""
    store.add(
        'sessions', id=f'failed-{key}-{number}', project=project, machine='box', role='builder',
        name=f'builder {key}', state='failed', ours=1, branch='', agent='claude-cloud', started=time.time(),
        updated=time.time(), costed=0, ticket=key, refused=1, failed_for='other',
    )  # fmt: skip


def _branch_on_mac(store: Store, project: str, data: dict) -> None:
    """The branch story/T-1 on Mac, as Mac reports it."""
    store.run("DELETE FROM branches WHERE project = ? AND name = 'story/T-1'", project)
    store.add('branches', project=project, machine='mac', name='story/T-1', seen=time.time(), data=data)


@pytest.fixture
def floor(store: Store, project: str) -> str:
    floor_sessions.hello(store, 'box', BOX)
    floor_sessions.hello(store, 'mac', MAC)
    _cloud_for(store, project)
    return project


# The table, line by line.


def test_the_orchestrator_a_challenge_and_a_session_on_the_schedule_run_on_a_machine(
    store: Store, floor: str
) -> None:
    _cloud_for(store, floor, roles=('builder', 'reviewer', 'orchestrator', 'challenger'))
    _ticket(store, floor, 'T-1')
    for role in ('orchestrator', 'challenger'):
        machine, agent, _, _ = _where(store, floor, 'T-1', role)
        assert agent == 'claude-code' and machine in {'box', 'mac'}, role
    machine, agent, _, _ = _where(store, floor, '', 'builder', line={'id': 1})
    assert agent == 'claude-code' and machine in {'box', 'mac'}


def test_a_command_of_a_phase_runs_on_a_machine(store: Store, floor: str) -> None:
    for name, told in (('box', BOX), ('mac', MAC)):  # a command needs a machine of the factory's version
        floor_sessions.hello(store, name, {**told, 'runner': __version__, 'protocol': PROTOCOL})
    takers = commands.takers(store, projects.get(store, floor))
    assert [m['id'] for m in takers] == ['box', 'mac']  # machines only: a command has no place outside one


def test_a_ticket_that_needs_what_the_cloud_lacks_runs_on_the_machine_that_has_it(
    store: Store, floor: str
) -> None:
    _ticket(store, floor, 'T-1', needs=['xcodebuild'])
    _ticket(store, floor, 'T-2', needs=['docker'])
    machine, agent, reason, sentence = _where(store, floor, 'T-1')
    assert (machine, agent, reason) == ('mac', 'claude-code', None)
    assert sentence == f'Runs on Mac: it needs xcodebuild, and {PLACE} does not have all of it.'
    machine, agent, _, sentence = _where(store, floor, 'T-2')
    assert (machine, agent) == ('box', 'claude-code')  # Box has docker, the cloud through it has not


def test_work_that_stands_on_one_machine_only_runs_there(store: Store, floor: str) -> None:
    _ticket(store, floor, 'T-1')
    store.run("UPDATE tickets SET branch = 'story/T-1' WHERE project = ? AND key = 'T-1'", floor)
    _branch_on_mac(store, floor, {'commit': 'abc1234', 'ahead': 1, 'pushed': True, 'dirty': True})
    machine, agent, reason, sentence = _where(store, floor, 'T-1')
    assert (machine, agent, reason) == ('mac', 'claude-code', None)
    assert sentence == 'Runs on Mac: its work that is in no commit or not pushed stands on Mac.'
    # Committed and pushed, it stands on the repository's server too, and the cloud may take it.
    _branch_on_mac(store, floor, {'ahead': 1, 'pushed': True, 'dirty': False})
    assert _where(store, floor, 'T-1')[:2] == ('box', 'claude-cloud')
    # Committed and not pushed, it stands on Mac only.
    _branch_on_mac(store, floor, {'ahead': 1, 'pushed': False, 'dirty': False})
    assert _where(store, floor, 'T-1')[0] == 'mac'


def test_every_other_builder_and_reviewer_goes_to_the_cloud_while_machines_are_free(
    store: Store, floor: str
) -> None:
    _ticket(store, floor, 'T-1')
    _ticket(store, floor, 'T-2', state='built')
    machine, agent, reason, sentence = _where(store, floor, 'T-1', 'builder')
    assert (machine, agent, reason) == ('box', 'claude-cloud', None)
    assert sentence == f'Runs in {PLACE}, through Box: work goes there first.'
    assert _where(store, floor, 'T-2', 'reviewer')[:3] == ('box', 'claude-cloud', None)
    # Started, it takes no place of Box.
    started = floor_sessions.start(store, OWNER, floor, 'T-1')
    assert started['machine'] == 'box' and floor_place._free(store, 'box') == 3


def test_with_the_cloud_full_a_machine_with_a_free_place_takes_it_at_once(store: Store, floor: str) -> None:
    _ticket(store, floor, 'T-1')
    _in_cloud(store, floor, OUTSIDE)
    machine, agent, reason, sentence = _where(store, floor, 'T-1')
    assert agent == 'claude-code' and machine in {'box', 'mac'} and reason is None
    assert sentence.endswith(f'{PLACE} is full: all {OUTSIDE} places there are taken.')


def test_with_the_cloud_out_of_reach_a_machine_takes_it(store: Store, floor: str) -> None:
    _ticket(store, floor, 'T-1')
    store.run("UPDATE machines SET seen = 0 WHERE id = 'box'")  # Box, the only way to the cloud, is off
    machine, agent, reason, _ = _where(store, floor, 'T-1')
    assert (machine, agent, reason) == ('mac', 'claude-code', None)


def test_a_ticket_that_failed_to_start_in_the_cloud_twice_goes_to_a_machine_and_says_so(
    store: Store, floor: str
) -> None:
    _ticket(store, floor, 'T-1')
    _failed_in_cloud(store, floor, 'T-1', 1)
    assert _where(store, floor, 'T-1')[:2] == ('box', 'claude-cloud')  # once is not enough
    _failed_in_cloud(store, floor, 'T-1', 2)
    machine, agent, reason, sentence = _where(store, floor, 'T-1')
    assert agent == 'claude-code' and machine in {'box', 'mac'} and reason is None
    assert sentence.endswith(f'it failed to start in {PLACE} 2 times.')
    # Another ticket still goes there.
    _ticket(store, floor, 'T-2')
    assert _where(store, floor, 'T-2')[:2] == ('box', 'claude-cloud')
    # The start says so on the ticket.
    floor_sessions.start(store, OWNER, floor, 'T-1')
    said = [
        row['text']
        for row in store.all(
            "SELECT text FROM activity WHERE project = ? AND ticket = 'T-1' AND kind = 'start'", floor
        )
    ]
    assert any(f'it failed to start in {PLACE} 2 times' in text for text in said)


# What the cloud has.


def test_a_ticket_whose_needs_the_cloud_has_may_go_there_and_one_with_another_need_may_not(
    store: Store, floor: str
) -> None:
    _ticket(store, floor, 'T-1', needs=['linux', 'node'])
    _ticket(store, floor, 'T-2', needs=['linux', 'docker'])
    assert _where(store, floor, 'T-1')[:2] == ('box', 'claude-cloud')
    assert _where(store, floor, 'T-2')[:2] == ('box', 'claude-code')


def test_a_runner_that_says_nothing_of_what_the_cloud_has_sends_no_ticket_with_needs_there(
    store: Store, floor: str
) -> None:
    floor_sessions.hello(store, 'box', {k: v for k, v in BOX.items() if k != 'far_has'})
    _ticket(store, floor, 'T-1', needs=['linux'])
    _ticket(store, floor, 'T-2')
    assert _where(store, floor, 'T-1')[:2] == ('box', 'claude-code')
    assert _where(store, floor, 'T-2')[:2] == ('box', 'claude-cloud')


def test_a_machine_reports_what_the_cloud_through_it_has(store: Store, floor: str) -> None:
    box = next(m for m in floor_place.machines(store) if m['id'] == 'box')
    assert box['report']['far_has'] == HAS
    with pytest.raises(Refused, match='wrong type: far_has'):
        floor_sessions.hello(store, 'odd', {**BOX, 'far_has': {'claude-cloud': 'linux'}})


# The owner's number of places.


def test_the_places_in_the_cloud_are_eight_when_the_owner_set_none(store: Store) -> None:
    assert OUTSIDE == 8 and scene.outside_room(store) == 8


def test_the_owners_number_of_places_in_the_cloud_holds(store: Store, floor: str) -> None:
    assert scene.set_outside_room(store, OWNER, 2) == 2
    assert scene.outside_room(store) == 2
    _ticket(store, floor, 'T-1')
    _in_cloud(store, floor, 1)
    assert _where(store, floor, 'T-1')[:2] == ('box', 'claude-cloud')
    _in_cloud(store, floor, 1, key='Y')  # two at work there now, through any machine
    _machine, agent, _, sentence = _where(store, floor, 'T-1')
    assert agent == 'claude-code' and sentence.endswith(f'{PLACE} is full: all 2 places there are taken.')
    # At 0, nothing goes there.
    scene.set_outside_room(store, OWNER, 0)
    assert _where(store, floor, 'T-1')[1] == 'claude-code'


def test_only_the_owner_sets_the_places_and_only_a_whole_number_in_reach(store: Store) -> None:
    for wrong in (-1, scene.OUTSIDE_MOST + 1, 2.5, '8', True):
        with pytest.raises(Refused, match='whole number'):
            scene.set_outside_room(store, OWNER, wrong)
    with pytest.raises(Refused):
        scene.set_outside_room(store, Who('person', 'Ann', '', 'ann'), 3)
    assert scene.outside_room(store) == 8


def test_the_owner_sets_the_places_through_the_page(hub, store: Store) -> None:
    answer = hub.web.put('/api/outside-places', json={'places': 5})
    assert answer.status_code == 200 and answer.json() == {'places': 5}
    assert hub.web.get('/api/overview').json()['outside_places'] == 5


# The switch.


def test_with_the_switch_off_nothing_goes_to_the_cloud(store: Store, floor: str) -> None:
    _cloud_for(store, floor, on=False)
    _ticket(store, floor, 'T-1')
    _ticket(store, floor, 'T-2', state='built')
    assert _where(store, floor, 'T-1')[1] == 'claude-code'
    assert _where(store, floor, 'T-2', 'reviewer')[1] == 'claude-code'
    # Not even with every machine full: it waits.
    for name in ('box', 'mac'):
        for number in range(3):
            store.add(
                'sessions', id=f'{name}-{number}', project=floor, machine=name, role='builder', name='b',
                state='working', ours=1, branch='', agent='claude-code', started=time.time(),
                updated=time.time(),
            )  # fmt: skip
    machine, agent, reason, _ = _where(store, floor, 'T-1')
    assert (machine, agent) == ('', '') and reason is not None and reason.rule == 'room'
