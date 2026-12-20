"""One check for a ticket that enters a state: an add, a move, a start, a claim, and a gate that passes on.

KAI-155: a session passes over no state that is the owner's; the owner may.
KAI-201: a session Kairos started adds a ticket in the first state only, never in a closed one; a limit of a
state counts for an add as for a move.
"""

import pytest

from kairos import projects, tickets
from kairos.errors import Refused
from kairos.store import Store, now
from kairos.who import OWNER, Who

AGENT = Who('agent', 'a laptop')


def seat(store: Store, id: str, role: str = 'builder', ticket: str | None = None) -> Who:
    """A session Kairos started, and who it is at the door."""
    store.add(
        'sessions', id=id, project='thing', ticket=ticket, machine='m', role=role, state='working', ours=1,
        started=now(), updated=now(),
    )  # fmt: skip
    return Who('agent', f'{role} {id}', 'thing', id)


def owners_state(store: Store, project: str, state: str) -> None:
    states = projects.get(store, project)['settings']['states']
    marked = [{**s, 'owner': True} if s['id'] == state else s for s in states]
    projects.update(store, OWNER, project, settings={'states': marked})


def test_a_session_passes_over_no_state_of_the_owners(store: Store, project: str) -> None:
    owners_state(store, project, 'ready')
    tickets.add(store, OWNER, project, 'One', key='T-1')
    tickets.add(store, OWNER, project, 'Two', key='T-2')
    with pytest.raises(Refused, match='may not pass Ready'):
        tickets.move(store, AGENT, project, 'T-1', 'building')
    with pytest.raises(Refused, match='may not pass Ready'):
        tickets.claim(store, AGENT, project, 'T-2', 'mine')  # a claim moves it on to Building as well
    assert tickets.get(store, project, 'T-1')['state'] == 'idea'
    assert tickets.get(store, project, 'T-2')['session'] is None
    assert tickets.move(store, OWNER, project, 'T-1', 'building')['state'] == 'building'


def test_a_session_does_not_enter_a_state_of_the_owners(store: Store, project: str) -> None:
    owners_state(store, project, 'ready')
    tickets.add(store, OWNER, project, 'One', key='T-1')
    with pytest.raises(Refused, match='Only the owner'):
        tickets.move(store, AGENT, project, 'T-1', 'ready')


def test_a_session_adds_in_the_first_state_only(store: Store, project: str) -> None:
    builder = seat(store, 'b')
    tickets.add(store, builder, project, 'Found', key='T-1', type='finding')
    with pytest.raises(Refused, match='adds a ticket in Idea only'):
        tickets.add(store, builder, project, 'Found too', key='T-2', state='ready')
    assert tickets.get(store, project, 'T-1')['state'] == 'idea'
    lead = seat(store, 'o', 'orchestrator')
    assert tickets.add(store, lead, project, 'Planned', key='T-3', state='ready')['state'] == 'ready'


def test_nobody_adds_in_a_closed_state(store: Store, project: str) -> None:
    for who in (seat(store, 'b'), seat(store, 'o', 'orchestrator'), OWNER, AGENT):
        with pytest.raises(Refused, match='Nobody adds a ticket in Done'):
            tickets.add(store, who, project, 'Finished', key='T-1', state='done')
    assert tickets.board(store, OWNER, project) == []


def test_a_limit_counts_for_an_add_as_for_a_move(store: Store, project: str) -> None:
    for n in range(1, 5):  # Building takes four
        tickets.add(store, OWNER, project, f'Work {n}', key=f'T-{n}', state='building')
    lead = seat(store, 'o', 'orchestrator')
    with pytest.raises(Refused, match='Building is full'):
        tickets.add(store, lead, project, 'Five', key='T-5', state='building')
    with pytest.raises(Refused, match='Building is full'):
        tickets.add(store, OWNER, project, 'Five', key='T-5', state='building')  # people, too
    tickets.add(store, OWNER, project, 'Five', key='T-5')  # in Idea, where it may wait
    with pytest.raises(Refused, match='Building is full'):
        tickets.move(store, OWNER, project, 'T-5', 'building')
    assert len(tickets.board(store, OWNER, project)) == 5


def test_a_person_brings_an_earlier_board_in_as_it_stood(store: Store, project: str) -> None:
    tickets.add(store, OWNER, project, 'Old', key='T-1', state='done', history=True)
    assert tickets.get(store, project, 'T-1')['state'] == 'done'
    with pytest.raises(Refused, match='Nobody adds a ticket in Done'):
        tickets.add(store, OWNER, project, 'New', key='T-2', state='done')


def test_a_gate_may_not_pass_on_over_a_ticket_in_the_owners_state(store: Store, project: str) -> None:
    """KAI-201: the gate moved by a session passes on to what is under it, and not over the owner's state."""
    owners_state(store, project, 'landed')  # the last state before done: a gate's ticket waits there
    tickets.add(store, OWNER, project, 'One', key='T-1', state='landed')
    tickets.add(store, OWNER, project, 'Both', key='G-1', type='gate', covers=['T-1'])
    tickets.move(store, OWNER, project, 'G-1', 'landed')
    with pytest.raises(Refused, match='may not pass on'):
        tickets.move(store, AGENT, project, 'G-1', 'done', 'Proven')
    assert tickets.get(store, project, 'T-1')['state'] == 'landed'
    assert tickets.get(store, project, 'G-1')['state'] == 'landed'
    assert tickets.move(store, OWNER, project, 'G-1', 'done')['state'] == 'done'
    assert tickets.get(store, project, 'T-1')['state'] == 'done'
