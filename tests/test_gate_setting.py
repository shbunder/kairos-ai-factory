"""Who makes a ticket a gate, or says what a gate covers; and a session Kairos started keeps its ticket.

KAI-199: a worker that makes its own ticket a gate would then edit, unblock, move and claim the others.
Only the orchestrator and people set either; a finding a tester adds under an open gate is the one way in.
"""

import pytest

from kairos import bring, tickets
from kairos.errors import Refused
from kairos.store import Store, now
from kairos.who import OWNER, Who

AGENT = Who('agent', 'a laptop')


def seat(store: Store, id: str, role: str = 'builder', ticket: str | None = None) -> Who:
    """A session Kairos started, with its ticket, and who it is at the door."""
    store.add(
        'sessions', id=id, project='thing', ticket=ticket, machine='m', role=role, state='working', ours=1,
        started=now(), updated=now(),
    )  # fmt: skip
    return Who('agent', f'{role} {id}', 'thing', id)


def three(store: Store) -> None:
    for key in ('T-1', 'T-2', 'T-3'):
        tickets.add(store, OWNER, 'thing', key, key=key)


def test_a_session_cannot_make_its_own_ticket_a_gate(store: Store, project: str) -> None:
    three(store)
    builder = seat(store, 'b', ticket='T-1')
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        tickets.edit(store, builder, project, 'T-1', type='gate')
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        tickets.edit(store, builder, project, 'T-1', covers=['T-2', 'T-3'])
    assert tickets.get(store, project, 'T-1')['type'] == 'story'
    assert tickets.get(store, project, 'T-1')['covers'] == []


def test_a_session_cannot_add_a_gate_or_take_tickets_under_one(store: Store, project: str) -> None:
    three(store)
    builder = seat(store, 'b', ticket='T-1')
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        tickets.add(store, builder, project, 'A gate', type='gate', covers=['T-2'])
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        tickets.add(store, builder, project, 'Over', covers=['T-2'])
    assert len(tickets.board(store, OWNER, project)) == 3


def test_the_orchestrator_and_people_set_a_gate(store: Store, project: str) -> None:
    three(store)
    lead = seat(store, 'o', 'orchestrator')
    assert tickets.edit(store, lead, project, 'T-1', type='gate', covers=['T-2'])['covers'] == ['T-2']
    assert tickets.edit(store, OWNER, project, 'T-1', covers=['T-2', 'T-3'])['covers'] == ['T-2', 'T-3']


def test_a_tester_adds_a_finding_under_an_open_gate(store: Store, project: str) -> None:
    three(store)
    tickets.edit(store, OWNER, project, 'T-1', type='gate', covers=['T-2'])
    tester = seat(store, 't', 'tester', ticket='T-1')
    found = tickets.add(store, tester, project, 'It breaks', under='T-1')
    assert tickets.get(store, project, 'T-1')['covers'] == ['T-2', found['key']]
    tickets.move(store, OWNER, project, 'T-1', 'dropped')
    with pytest.raises(Refused, match='not an open gate'):
        tickets.add(store, tester, project, 'Too late', under='T-1')


def test_a_session_cannot_set_a_gate_by_an_upload(store: Store, project: str) -> None:
    three(store)
    uploaded = Who('agent', 'upload', project, 'b')
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        bring.take(store, uploaded, {'tickets': [{'key': 'T-9', 'title': 'Over', 'covers': ['T-2']}]})
    assert len(tickets.board(store, OWNER, project)) == 3


def test_a_session_started_on_a_ticket_keeps_it(store: Store, project: str) -> None:
    three(store)
    seat(store, 'b', ticket='T-1')
    tickets.claim(store, OWNER, project, 'T-1', 'b')  # what starting it did
    with pytest.raises(Refused, match='keeps it'):
        tickets.claim(store, OWNER, project, 'T-2', 'b')
    assert tickets.get(store, project, 'T-1')['session'] == 'b'
    assert tickets.get(store, project, 'T-2')['session'] is None


def test_a_session_started_on_a_ticket_keeps_it_from_a_person_too(store: Store, project: str) -> None:
    three(store)
    seat(store, 'b', ticket='T-1')
    with pytest.raises(Refused, match='keeps it'):
        tickets.claim(store, AGENT, project, 'T-2', 'b')


def test_a_session_may_edit_a_gates_words_but_not_what_it_covers(store: Store, project: str) -> None:
    """Only the type and the covers are the orchestrator's and people's; the title and text are not."""
    three(store)
    tickets.edit(store, OWNER, project, 'T-1', type='gate', covers=['T-2'])
    builder = seat(store, 'b', ticket='T-1')
    assert (
        tickets.edit(store, builder, project, 'T-1', title='Renamed', body='New words.')['title'] == 'Renamed'
    )
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        tickets.edit(store, builder, project, 'T-1', covers=['T-3'])
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        tickets.edit(store, builder, project, 'T-1', type='story')
    assert tickets.get(store, project, 'T-1')['covers'] == ['T-2']
