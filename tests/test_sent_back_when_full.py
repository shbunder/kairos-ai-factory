"""Work that is sent back is not new: the limit of a state does not refuse it (KAI-346). The project is on its
old rules, where a reviewer moves its ticket itself."""

import pytest
from test_changeover import PROJECT, _old
from test_phase_steps import BOX, _machine

from kairos import projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import board as floor_board
from kairos.floor import handout, shared
from kairos.floor import sessions as floor_sessions
from kairos.store import Row, Store
from kairos.who import OWNER, Who, make_key, who_has


def _full(store: Store) -> None:
    """Kairos hands out the work. Building takes one ticket and has T-1, which the owner holds; T-2 is built,
    and T-3 is ready, before T-2 by its priority."""
    _machine(store, 'box', {**BOX, 'room': 9})
    _old(store)
    projects.update(store, OWNER, PROJECT, settings={'coordinator': True, 'at_most': {'building': 1}})
    tickets_write.add(store, OWNER, PROJECT, 'Work', key='T-1', state='building', assignee='@owner')
    tickets_write.add(store, OWNER, PROJECT, 'Work', key='T-2', state='built', priority=3)
    tickets_write.add(store, OWNER, PROJECT, 'Work', key='T-3', state='ready', priority=1)


def _send_back(store: Store) -> None:
    """Kairos starts the reviewer on T-2, which sends it back and ends."""
    assert handout.hand_out(store) == ['thing/T-2']
    (one,) = store.all("SELECT * FROM sessions WHERE ticket = 'T-2'")
    assert one['role'] == 'reviewer'
    who = who_has(store, make_key(store, 'agent', 'a session', PROJECT, one['id']))
    assert who is not None
    tickets_move.move(store, who, PROJECT, 'T-2', 'building', 'The test is missing.')
    floor_sessions.end(store, one['id'], 'ended')


def _state(store: Store, key: str) -> str:
    return str(tickets.get(store, PROJECT, key)['state'])


def _why(store: Store, key: str) -> Row:
    why = next(t for t in floor_board.board(store, OWNER, PROJECT) if t['key'] == key)['why']
    assert why is not None
    return dict(why)


def test_a_reviewer_sends_work_back_to_a_full_state_and_a_builder_starts_on_it(
    store: Store, project: str
) -> None:
    _full(store)
    _send_back(store)
    assert _state(store, 'T-2') == 'building'
    assert [one for _ in range(3) for one in handout.hand_out(store)] == ['thing/T-2']
    id = tickets.get(store, PROJECT, 'T-2')['session']
    assert shared.session(store, id)['role'] == 'builder'


def test_what_was_sent_back_goes_before_a_ready_ticket_also_when_there_is_room(
    store: Store, project: str
) -> None:
    _full(store)
    projects.update(store, OWNER, PROJECT, settings={'at_most': {'building': 3}})
    _send_back(store)
    assert [one for _ in range(3) for one in handout.hand_out(store)] == ['thing/T-2', 'thing/T-3']


def test_a_ready_ticket_waits_until_the_state_is_under_its_limit_again(store: Store, project: str) -> None:
    _full(store)
    _send_back(store)
    why = _why(store, 'T-3')
    assert why['rule'] == 'state_full'
    assert why['text'] == (
        'Building is full: at most 1, now 2: T-1, T-2. 2 of them have to move on before another one enters.'
    )
    with pytest.raises(Refused, match='Building is full: at most 1, now 2'):
        tickets_move.move(store, OWNER, PROJECT, 'T-3', 'building')
    tickets_move.move(store, OWNER, PROJECT, 'T-1', 'ready')  # one of the two: it is at its limit, still full
    with pytest.raises(Refused, match='Building is full: at most 1, now T-2'):
        tickets_move.move(store, OWNER, PROJECT, 'T-3', 'building')
    tickets_move.move(store, OWNER, PROJECT, 'T-2', 'ready')
    assert tickets_move.move(store, OWNER, PROJECT, 'T-3', 'building')['state'] == 'building'


@pytest.mark.parametrize('who', [OWNER, Who('agent', 'a laptop')], ids=['owner', 'by hand'])
def test_whoever_sends_it_back_is_not_held_by_the_limit(store: Store, project: str, who: Who) -> None:
    _full(store)
    assert tickets_move.move(store, who, PROJECT, 'T-2', 'building')['state'] == 'building'


def test_only_work_in_progress_that_goes_back_passes_the_limit(store: Store, project: str) -> None:
    """On to a full state, or out of a closed one, it is new there."""
    _full(store)
    projects.update(store, OWNER, PROJECT, settings={'at_most': {'building': 1, 'built': 1}})
    with pytest.raises(Refused, match='Built is full'):
        tickets_move.move(store, OWNER, PROJECT, 'T-1', 'built')
    tickets_move.move(store, OWNER, PROJECT, 'T-2', 'dropped')
    with pytest.raises(Refused, match='Building is full'):
        tickets_move.move(store, OWNER, PROJECT, 'T-2', 'building')


def test_a_state_with_limit_zero_says_that_it_takes_none(store: Store, project: str) -> None:
    _full(store)
    projects.update(store, OWNER, PROJECT, settings={'at_most': {'building': 0}})
    assert _why(store, 'T-3')['text'] == 'Building takes no tickets: its limit in the project settings is 0.'
