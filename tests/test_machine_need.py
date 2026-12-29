"""The need `machine`: a ticket whose workers must ask the owner runs on a machine of the factory, never in
Claude's cloud, where a session has none of the factory's tools (KAI-397). It names no program and no
system, so no machine is asked for it, and it may stand beside other needs. It holds for each worker on the
ticket, the builder and the reviewer alike. The places are reports of a stand-in runner, as in
test_cloud_first.py."""

import pytest
from test_cloud_first import BOX, MAC, PLACE, _full, _ticket, _where, floor  # noqa: F401 (floor is a fixture)

from kairos import needs, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import machines
from kairos.floor import place as floor_place
from kairos.floor import sessions as floor_sessions
from kairos.store import Store
from kairos.who import OWNER, Who

WORKERS = [('builder', 'ready'), ('reviewer', 'built')]
WHY = f'it needs a machine, because it has to ask the owner, and a session in {PLACE} cannot'


@pytest.mark.parametrize(('role', 'state'), WORKERS)
def test_with_every_machine_full_it_waits_and_says_why_and_one_without_it_goes_to_the_cloud(
    store: Store,
    floor: str,  # noqa: F811
    role: str,
    state: str,
) -> None:
    _ticket(store, floor, 'T-1', state=state, needs=[needs.MACHINE])
    _ticket(store, floor, 'T-2', state=state)
    _full(store, floor, 'box')
    _full(store, floor, 'mac')
    machine, agent, reason, _ = _where(store, floor, 'T-1', role)
    assert (machine, agent) == ('', '') and reason is not None
    assert reason.text.endswith(f'Not outside the machines: {WHY}.')
    assert _where(store, floor, 'T-2', role)[:3] == ('box', 'claude-cloud', None)


@pytest.mark.parametrize(('role', 'state'), WORKERS)
def test_with_a_free_machine_it_starts_there_on_linux_and_on_a_mac(
    store: Store,
    floor: str,  # noqa: F811
    role: str,
    state: str,
) -> None:
    _ticket(store, floor, 'T-1', state=state, needs=[needs.MACHINE])
    _full(store, floor, 'mac')
    assert _where(store, floor, 'T-1', role) == ('box', 'claude-code', None, f'Runs on Box: {WHY}.')
    store.run("DELETE FROM sessions WHERE machine = 'mac'")
    _full(store, floor, 'box')
    assert _where(store, floor, 'T-1', role) == ('mac', 'claude-code', None, f'Runs on Mac: {WHY}.')


@pytest.mark.parametrize(('role', 'state'), WORKERS)
def test_beside_xcodebuild_it_runs_on_the_mac(
    store: Store,
    floor: str,  # noqa: F811
    role: str,
    state: str,
) -> None:
    _ticket(store, floor, 'T-1', state=state, needs=['xcodebuild', needs.MACHINE])
    machine, agent, reason, _ = _where(store, floor, 'T-1', role)
    assert (machine, agent, reason) == ('mac', 'claude-code', None)
    _full(store, floor, 'mac')
    machine, _, reason, _ = _where(store, floor, 'T-1', role)
    assert machine == '' and reason is not None and 'Waits for Mac: it needs xcodebuild' in reason.text


@pytest.mark.parametrize(('role', 'state'), WORKERS)
def test_no_machine_is_asked_for_it_and_the_owner_gets_no_question_that_it_is_missing(
    store: Store,
    floor: str,  # noqa: F811
    role: str,
    state: str,
) -> None:
    _ticket(store, floor, 'T-1', state=state, needs=[needs.MACHINE])
    _ticket(store, floor, 'T-2', state=state, needs=[needs.MACHINE, 'node'])  # only the cloud has node
    for _ in range(2):  # a machine hears a new word in the answer to one report, and answers in the next
        for name, told in (('box', BOX), ('mac', MAC)):
            floor_sessions.report(store, name, told)
            machines.ask_words(store, name)
    floor_place.tell_needs(store)
    assert needs.MACHINE not in needs.in_use(store)
    for name in ('box', 'mac'):
        asked_of = store.one('SELECT words_asked FROM machines WHERE id = ?', name)['words_asked']
        assert needs.MACHINE not in asked_of
    # No question names the word; T-2 may not go to the cloud, so the owner is asked about node alone.
    asked = [r['question'] for r in store.all("SELECT question FROM asks WHERE says = 'needs'")]
    assert asked == ['T-2 needs node, and no machine has all of them. Nothing starts on it until one does.']
    assert _where(store, floor, 'T-1', role)[1] == 'claude-code'


def test_it_may_stand_beside_other_needs_but_not_beside_any(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key='T-1', needs=['linux', needs.MACHINE])
    assert needs.of({}, tickets.get(store, project, 'T-1')) == ['linux']
    with pytest.raises(Refused):
        tickets_write.add(store, OWNER, project, 'Work', key='T-2', needs=[needs.ANY, needs.MACHINE])


def test_a_program_found_missing_keeps_the_word(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key='T-1', needs=[needs.MACHINE])
    floor_sessions.hello(store, 'box', BOX)
    store.add(
        'sessions', id='s', project=project, machine='box', role='builder', name='b', state='working', ours=1,
        branch='', agent='claude-code', started=0, updated=0, ticket='T-1',
    )  # fmt: skip
    store.set('tickets', {'project': project, 'key': 'T-1'}, session='s')
    floor_sessions.lacks(store, Who('agent', 'builder', project, 's'), 'docker', '')
    assert tickets.get(store, project, 'T-1')['needs'] == [needs.MACHINE, 'docker']
