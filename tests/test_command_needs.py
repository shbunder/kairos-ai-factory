"""A command of a phase names the needs its machine must have (KAI-338), on top of the ticket's own needs.

Each rule is held by a test that fails without it. Machines are stand-ins: `abe` has no `linux`, `box` has it.
Machines are taken in order of their id, so `abe` is the first a command goes to if `needs` are ignored.
"""

import pytest

from kairos import PROTOCOL, needs, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import phases, sessions
from kairos.floor.scene import Scene, Wish
from kairos.store import Store
from kairos.who import KAIROS, OWNER

ALLOWS = ['github.com/someone/*']
ABE = {'name': 'Abe', 'agents': ['claude-code'], 'room': 9, 'has': []}
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9, 'has': ['linux']}
STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'landing', 'title': 'Landing', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
DEPLOY = {
    'command': 'make deploy-dev',
    'minutes': 30,
    'where': 'ticket',
    'branch': '',
    'to': '',
    'back': 'building',
    'one_at_a_time': False,
}
STEP = {k: v for k, v in DEPLOY.items() if k != 'back'}  # a command step says no `back`: the phase does
AGENT = {'kind': 'agent'}


def _machine(store: Store, id: str, fields: dict[str, object]) -> None:
    sessions.hello(store, id, {**fields, 'protocol': PROTOCOL, 'repos': ALLOWS})


def _flow(store: Store, phases_: dict[str, object]) -> None:
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES,
            'coordinator': True,
            'phases': phases_,
            'lands': False,
        },
    )


def _ticket(store: Store, key: str, state: str, needs_: list[str] | None = None) -> None:
    tickets_write.add(store, OWNER, 'thing', key, key=key, state=state, needs=needs_ or [])
    store.set('tickets', {'project': 'thing', 'key': key}, branch=f'story/{key}')


def _command_jobs(store: Store) -> list[dict[str, object]]:
    return [row for row in store.all("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid")]


def _why(store: Store, key: str) -> str:
    why = phases.reason(Scene(store, 'thing'), Wish(tickets.get(store, 'thing', key), KAIROS, ''))
    assert why is not None
    return why.text


def test_a_command_that_needs_linux_starts_only_on_the_machine_that_has_it(
    store: Store, project: str
) -> None:
    _machine(store, 'abe', ABE)
    _machine(store, 'box', BOX)
    _flow(store, {'landing': {**DEPLOY, 'needs': ['linux']}})
    _ticket(store, 'T-1', 'landing')
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['machine'] == 'box'


def test_with_no_machine_that_has_linux_the_command_does_not_start_and_the_reason_names_it(
    store: Store, project: str
) -> None:
    _machine(store, 'abe', ABE)
    _flow(store, {'landing': {**DEPLOY, 'needs': ['linux']}})
    _ticket(store, 'T-1', 'landing')
    phases.tick(store)
    assert _command_jobs(store) == []
    assert 'linux' in _why(store, 'T-1')


def test_the_command_needs_add_to_the_ticket_needs_for_that_command(store: Store, project: str) -> None:
    _machine(store, 'abe', ABE)
    _machine(store, 'box', BOX)
    _flow(store, {'landing': {**DEPLOY, 'needs': ['docker']}})
    _ticket(store, 'T-1', 'landing', needs_=['linux'])  # the ticket needs linux, the command docker
    phases.tick(store)
    assert _command_jobs(store) == []  # no machine has both: box has linux, abe has neither
    assert 'docker' in _why(store, 'T-1') and 'linux' in _why(store, 'T-1')


def test_an_agent_step_in_the_same_phase_is_not_held_by_the_command_needs(store: Store, project: str) -> None:
    _machine(store, 'abe', ABE)  # no linux anywhere: the command waits, the agent does not
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES,
            'coordinator': True,
            'phases': {
                'building': {
                    'steps': [AGENT, {'kind': 'command', **STEP, 'needs': ['linux']}],
                    'back': 'building',
                }
            },
            'workers': {'building': 'builder'},
            'lands': False,
        },
    )
    _ticket(store, 'T-1', 'building')
    assert phases.reason(Scene(store, 'thing'), Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, '')) is None
    one = sessions.start(store, OWNER, 'thing', 'T-1')
    assert one['machine'] == 'abe'


def test_a_word_that_is_not_a_plain_name_is_refused_when_the_settings_are_saved(
    store: Store, project: str
) -> None:
    command = {**DEPLOY, 'needs': ['../evil']}
    with pytest.raises(Refused):
        _flow(store, {'landing': command})
    with pytest.raises(Refused):
        _flow(
            store,
            {'landing': {'steps': [{'kind': 'command', **STEP, 'needs': ['two words']}], 'back': 'building'}},
        )
    with pytest.raises(Refused):
        _flow(store, {'landing': {**DEPLOY, 'needs': 'linux'}})


def test_the_hub_asks_the_machines_for_a_word_only_a_command_names(store: Store, project: str) -> None:
    _flow(store, {'landing': {**DEPLOY, 'needs': ['linux']}})
    assert 'linux' in needs.in_use(store)  # no machine is asked about a word nobody names


def test_a_phase_without_needs_goes_where_it_went_before(store: Store, project: str) -> None:
    _machine(store, 'abe', ABE)
    _machine(store, 'box', BOX)
    _flow(store, {'landing': dict(DEPLOY)})
    _ticket(store, 'T-1', 'landing')
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['machine'] == 'abe'  # no needs: the first machine that takes the repository, as before
