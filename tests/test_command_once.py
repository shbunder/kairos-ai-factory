"""A command is given on what its ticket says at that moment (KAI-396).

Seen on a landing: its result came in while the clock went through the tickets it had read before. The ticket
was sent back, and got `make land` once more. Each test fails without the repair."""

import threading
from collections.abc import Callable

import pytest
from test_phases import BOX, _command_jobs, _finish, _flow, _machine, _state, _take, _ticket

from kairos import tickets
from kairos.floor import phases
from kairos.store import Row, Store
from kairos.who import Who

NO_ANSWERS, TICK = 1, 2  # `tick` reads the board twice: for the owner's answers, then for the commands


def _after_read(monkeypatch: pytest.MonkeyPatch, which: int, then: Callable[[], None]) -> None:
    """Does `then` right after the clock has read the board for the `which`th time from now."""
    read, count = tickets.board, 0

    def board(store: Store, who: Who, project: str) -> list[Row]:
        nonlocal count
        rows = read(store, who, project)
        count += 1
        if count == which:
            then()
        return rows

    monkeypatch.setattr(tickets, 'board', board)


def _given(store: Store) -> list[str]:
    """The ticket of each command given so far, the first one first."""
    return [str(job['payload']['ticket']) for job in _command_jobs(store)]


@pytest.fixture
def line(store: Store, project: str) -> Store:
    """T-1 and T-2 wait for their landing, one at a time."""
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    _ticket(store, 'T-2')
    return store


def test_a_ticket_sent_back_after_the_clock_read_it_gets_no_second_command_and_the_next_has_its_turn(
    line: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    phases.tick(line)
    job = _take(line, 'box')
    _after_read(monkeypatch, TICK, lambda: _finish(line, 'box', job, 'failed'))
    phases.tick(line)
    assert _state(line, 'T-1') == 'building'
    assert _given(line) == ['T-1', 'T-2']


def test_the_clock_never_sees_a_command_that_is_over_while_its_ticket_has_not_moved(
    line: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    phases.tick(line)
    job = _take(line, 'box')
    clock = threading.Thread(target=phases.tick, args=(line,))
    judge = phases.outcome

    def outcome(store: Store, id: str) -> None:
        clock.start()
        clock.join(0.5)  # time enough for a whole round, unless it has to wait for the ticket to move
        judge(store, id)

    monkeypatch.setattr(phases, 'outcome', outcome)
    _finish(line, 'box', job, 'failed')
    clock.join(10)
    assert not clock.is_alive()
    assert _state(line, 'T-1') == 'building'
    assert _given(line) == ['T-1', 'T-2']


def test_a_ticket_a_session_took_after_the_clock_read_it_gets_no_command(
    line: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    where = {'project': 'thing', 'key': 'T-1'}
    _after_read(monkeypatch, TICK, lambda: line.set('tickets', where, session='s1') and None)
    phases.tick(line)
    assert _given(line) == ['T-2']


def test_a_command_runs_the_branch_its_ticket_has_when_it_is_given(
    line: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    where = {'project': 'thing', 'key': 'T-1'}
    _after_read(monkeypatch, TICK, lambda: line.set('tickets', where, branch='story/new') and None)
    phases.tick(line)
    (job,) = _command_jobs(line)
    assert job['payload']['branches'] == 'story/new'


@pytest.mark.parametrize('which', [NO_ANSWERS, TICK])
def test_a_ticket_that_moved_after_the_clock_read_it_keeps_its_place_in_its_new_phase(
    line: Store, monkeypatch: pytest.MonkeyPatch, which: int
) -> None:
    where = {'project': 'thing', 'key': 'T-1'}
    steps = {'state': 'building', 'at': 1, 'commit': 'c1'}
    _after_read(
        monkeypatch, which, lambda: line.set('tickets', where, state='building', phase_steps=steps) and None
    )
    phases.tick(line)
    assert tickets.get(line, 'thing', 'T-1')['phase_steps'] == steps


def test_a_ticket_sent_back_after_the_clock_read_it_is_not_taken_along_with_another(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With landings taken together (KAI-364), the others of the run are read again too."""
    _machine(store, 'box', BOX)
    _flow(store, {'together': 5})
    for key in ('T-1', 'T-2', 'T-3'):
        _ticket(store, key)
    where = {'project': 'thing', 'key': 'T-2'}
    _after_read(monkeypatch, TICK, lambda: store.set('tickets', where, state='building') and None)
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['payload']['tickets'] == 'T-1 T-3'
