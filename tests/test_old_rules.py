"""A project on its old rules (flow 'old') keeps its agents' own moves until its change-over (KAI-337).
The refusal of an agent's move holds only on phases of steps: before the change-over an agent moves its
ticket, after it the same agent is refused, and after undo it is allowed again. Each rule breaks one of these
tests when it is removed.
"""

import pytest
from test_changeover import PROJECT, _old, _switch
from test_phase_steps import BOX, _machine, _ticket

from kairos import changeover, projects, tickets, tickets_move
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.floor import words as floor_words
from kairos.store import Store, now
from kairos.who import OWNER, Who, make_key, who_has

REFUSED = 'An agent does not move it'


def _worker(store: Store, key: str) -> Who:
    """The session Kairos started on the ticket, as the key it signs in with says."""
    id = floor_sessions.start(store, OWNER, PROJECT, key, machine='box')['id']
    who = who_has(store, make_key(store, 'agent', 'a session', PROJECT, id))
    assert who is not None
    return who


def _on_main(store: Store, key: str) -> None:
    """The machine sees the ticket's branch with no commit ahead of main: its work is on main."""
    store.put(
        'branches',
        ('project', 'machine', 'name'),
        project=PROJECT,
        machine='box',
        name=f'story/{key}',
        data={'commit': 'c1', 'at': 1, 'ahead': 0},
        seen=now(),
    )


def _state(store: Store, key: str) -> str:
    return tickets.get(store, PROJECT, key)['state']


def test_on_old_rules_a_builder_moves_its_ticket_to_built(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='building')
    builder = _worker(store, 'T-1')
    moved = tickets_move.move(store, builder, PROJECT, 'T-1', 'built', 'Checked.')
    assert moved['state'] == 'built'


def test_on_old_rules_a_reviewer_moves_its_ticket_to_done_with_its_branch_on_main(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='built')
    _on_main(store, 'T-1')
    reviewer = _worker(store, 'T-1')
    moved = tickets_move.move(store, reviewer, PROJECT, 'T-1', 'done', 'Checked on main.')
    assert moved['state'] == 'done'


def test_on_steps_an_agent_move_is_refused(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _ticket(store, 'T-1', state='building')
    assert projects.get(store, project)['flow'] == projects.STEPS_FLOW
    builder = _worker(store, 'T-1')
    with pytest.raises(Refused, match=REFUSED):
        tickets_move.move(store, builder, project, 'T-1', 'built', 'Checked.')
    assert _state(store, 'T-1') == 'building'


def test_the_agent_move_follows_the_flow_across_a_change_over_and_its_undo(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='building')
    _ticket(store, 'T-2', state='building')
    first = _worker(store, 'T-1')
    assert tickets_move.move(store, first, PROJECT, 'T-1', 'built', 'Checked.')['state'] == 'built'

    second = _worker(store, 'T-2')  # open at the change-over: it keeps the old rules until it ends
    _switch(store)
    assert projects.get(store, PROJECT)['flow'] == projects.STEPS_FLOW
    moved = tickets_move.move(store, second, PROJECT, 'T-2', 'built', 'Checked.')
    assert moved['state'] == 'built'

    _ticket(store, 'T-3', state='building')  # opened after the switch: on steps, so refused
    fresh = _worker(store, 'T-3')
    with pytest.raises(Refused, match=REFUSED):
        tickets_move.move(store, fresh, PROJECT, 'T-3', 'built', 'Checked.')
    assert _state(store, 'T-3') == 'building'

    changeover.undo(store, OWNER, PROJECT)
    assert projects.get(store, PROJECT)['flow'] == projects.OLD_FLOW
    _ticket(store, 'T-4', state='building')
    again = _worker(store, 'T-4')
    assert tickets_move.move(store, again, PROJECT, 'T-4', 'built', 'Checked.')['state'] == 'built'


def test_must_land_holds_only_on_old_rules(store: Store, project: str) -> None:
    _old(store)
    assert projects.must_land(projects.get(store, PROJECT)['settings'])
    _switch(store)
    assert not projects.must_land(projects.get(store, PROJECT)['settings'])
    changeover.undo(store, OWNER, PROJECT)
    assert projects.must_land(projects.get(store, PROJECT)['settings'])


def test_a_session_on_old_rules_is_told_to_move_its_ticket(store: Store, project: str) -> None:
    _old(store)
    old = floor_words.role_text(store, PROJECT, 'builder')
    assert 'Move the ticket to the state that comes after building' in old
    assert 'Kairos moves' not in old
    _switch(store)
    steps = floor_words.role_text(store, PROJECT, 'builder')
    assert 'the ticket goes on when the steps of its phase succeed' in steps
    assert 'Move the ticket to the state' not in steps


@pytest.mark.parametrize('role', ['orchestrator', 'challenger'])
def test_a_role_with_one_text_for_both_flows_is_there_on_old_rules(
    store: Store, project: str, role: str
) -> None:
    _old(store)
    old = floor_words.role_text(store, PROJECT, role)
    _switch(store)
    assert old and old == floor_words.role_text(store, PROJECT, role)


def test_a_role_nobody_wrote_is_refused_on_old_rules(store: Store, project: str) -> None:
    _old(store)
    with pytest.raises(Refused, match='There is no role gardener'):
        floor_words.role_text(store, PROJECT, 'gardener')
