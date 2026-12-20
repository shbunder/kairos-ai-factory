"""Where the time of a ticket went: a span for each state of a session, and the checks it says it runs."""

import asyncio
from datetime import datetime

import pytest

from kairos import clock, tickets
from kairos.door import Door
from kairos.errors import Refused
from kairos.settings import Settings
from kairos.store import Store
from kairos.tools import make_tools
from kairos.who import OWNER

T0 = 1_000_000.0  # an arbitrary moment; the clock is set by hand below


@pytest.fixture
def at(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The hub's clock: `at[0]` is now, for the triggers too."""
    moment = [T0]
    monkeypatch.setattr(clock, 'now', lambda: moment[0])
    return moment


def session(
    store: Store, id: str, state: str = 'working', role: str = 'builder', ticket: str = 'T-1'
) -> None:
    store.add(
        'sessions',
        id=id,
        project='thing',
        ticket=ticket,
        machine='box',
        role=role,
        state=state,
        started=clock.now(),
        updated=clock.now(),
        ours=1,
    )


def put_state(store: Store, id: str, state: str, away: int = 0, ticket: str | None = 'T-1') -> None:
    store.set('sessions', {'id': id}, state=state, away=away, ticket=ticket)


def test_each_state_of_a_session_is_its_own_span(store: Store, at: list[float], project: str) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 10
    put_state(store, 's1', 'waiting')  # waits for a person
    at[0] = T0 + 30
    put_state(store, 's1', 'working')
    at[0] = T0 + 60
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['waiting'], got['held'], got['checks'], got['landing']) == (40, 20, 0, 0, 0)


def test_a_session_held_for_a_place_is_held_not_working(store: Store, at: list[float], project: str) -> None:
    session(store, 's1', 'queued')  # waiting for the machine
    at[0] = T0 + 5
    put_state(store, 's1', 'working')
    at[0] = T0 + 20
    put_state(store, 's1', 'held')  # goes on when there is a place
    at[0] = T0 + 25
    put_state(store, 's1', 'working')
    at[0] = T0 + 30
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['held'], got['working']) == (5 + 5, 15 + 5)


def test_a_session_whose_machine_is_away_is_held_not_waiting_for_a_person(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 10
    put_state(store, 's1', 'waiting', away=1)  # Kairos cannot know whether it still works there
    at[0] = T0 + 40
    put_state(store, 's1', 'waiting', away=0)  # and now it asks a person
    at[0] = T0 + 50
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['held'], got['waiting'], got['working']) == (30, 10, 10)


def test_a_session_woken_again_counts_only_its_own_running_time(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 30
    put_state(store, 's1', 'ended')  # over: nothing counts from here on
    at[0] = T0 + 500
    put_state(store, 's1', 'working')  # woken again, much later
    at[0] = T0 + 540
    put_state(store, 's1', 'ended')
    assert clock.of_ticket(store, 'thing', 'T-1')['working'] == 30 + 40


def test_a_session_still_running_counts_up_to_now(store: Store, at: list[float], project: str) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 77
    assert clock.of_ticket(store, 'thing', 'T-1')['working'] == 77


def test_the_checks_are_marked_by_the_session_and_are_not_working(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 20
    clock.mark(store, 's1', 'checks')
    at[0] = T0 + 50
    clock.mark(store, 's1', 'working')
    at[0] = T0 + 100
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['checks'], got['working']) == (30, 70)


def test_checks_are_counted_only_while_the_session_works(store: Store, at: list[float], project: str) -> None:
    """A check marked, then a question to a person: the time of the question is waiting, not checks."""
    session(store, 's1', 'working')
    at[0] = T0 + 10
    clock.mark(store, 's1', 'checks')
    at[0] = T0 + 20
    put_state(store, 's1', 'waiting')
    at[0] = T0 + 60
    put_state(store, 's1', 'working')
    at[0] = T0 + 70
    clock.mark(store, 's1', 'working')
    at[0] = T0 + 80
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['checks'], got['waiting'], got['working']) == (10 + 10, 40, 20)


def test_checks_left_open_do_not_reach_the_next_run_of_the_session(
    store: Store, at: list[float], project: str
) -> None:
    """A session that forgot to close its checks, then ended and woke: the new run is working, not checks."""
    session(store, 's1', 'working')
    at[0] = T0 + 10
    clock.mark(store, 's1', 'checks')
    at[0] = T0 + 20
    put_state(store, 's1', 'ended')
    at[0] = T0 + 100
    put_state(store, 's1', 'working')
    at[0] = T0 + 150
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['checks'], got['working']) == (10, 10 + 50)


def test_a_lander_has_its_time_as_landing_except_the_checks(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 'l1', 'working', role='lander')
    at[0] = T0 + 40
    clock.mark(store, 'l1', 'checks')
    at[0] = T0 + 50
    clock.mark(store, 'l1', 'working')
    at[0] = T0 + 60
    put_state(store, 'l1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['landing'], got['checks'], got['working']) == (50, 10, 0)


def test_a_session_from_before_the_hub_kept_times_is_unmeasured_not_guessed(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 30
    put_state(store, 's1', 'ended')
    store.run('DELETE FROM clock WHERE session = ?', 's1')  # as if it ran before this was kept
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert got['unmeasured'] == 1
    assert (got['working'], got['waiting'], got['held'], got['checks'], got['landing']) == (0, 0, 0, 0, 0)


def test_a_session_that_never_marks_its_checks_counts_all_as_working(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 60
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['checks'], got['unmeasured']) == (60, 0, 0)


def test_the_parts_of_a_ticket_add_up_across_sessions(store: Store, at: list[float], project: str) -> None:
    session(store, 's1', 'working')  # builds: checks 13 to 29, working to 47
    session(store, 's2', 'waiting', role='lander')  # waits for a person until 31, then lands until 47
    at[0] = T0 + 13
    clock.mark(store, 's1', 'checks')
    at[0] = T0 + 29
    clock.mark(store, 's1', 'working')
    at[0] = T0 + 31
    put_state(store, 's2', 'working')
    at[0] = T0 + 47
    put_state(store, 's1', 'ended')
    put_state(store, 's2', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['checks'], got['landing'], got['waiting'], got['held']) == (31, 16, 16, 31, 0)
    # Both sessions ran 47 seconds each, so the parts add up to all of it.
    assert sum(got[part] for part in clock.PARTS) == 47 + 47


def test_a_marked_phase_of_a_session_the_hub_does_not_know_is_refused(store: Store, at: list[float]) -> None:
    with pytest.raises(Refused):
        clock.mark(store, 'nobody', 'checks')


def test_a_phase_that_is_not_known_is_refused(store: Store, at: list[float], project: str) -> None:
    session(store, 's1', 'working')
    with pytest.raises(Refused):
        clock.mark(store, 's1', 'lunch')


def test_the_week_sums_the_sessions_of_the_project_by_monday(
    store: Store, at: list[float], project: str
) -> None:
    wednesday = datetime(2026, 12, 16, 12, 0, 0).timestamp()
    at[0] = wednesday
    session(store, 's1', 'working', ticket=None)
    at[0] = wednesday + 60
    put_state(store, 's1', 'waiting', ticket=None)
    at[0] = wednesday + 100
    put_state(store, 's1', 'ended', ticket=None)
    weeks = clock.weeks(store, 'thing', count=2)
    assert [week['week'] for week in weeks] == ['2026-12-14', '2026-12-07']
    assert (weeks[0]['working'], weeks[0]['waiting']) == (60, 40)
    assert sum(weeks[1][part] for part in clock.PARTS) == 0


def test_the_ticket_shows_its_time(store: Store, at: list[float], project: str) -> None:
    tickets.add(store, OWNER, 'thing', 'One', key='T-1', state='building')
    session(store, 's1', 'working')
    at[0] = T0 + 25
    put_state(store, 's1', 'ended')
    shown = tickets.full(store, OWNER, 'thing', 'T-1')
    assert shown['time']['working'] == 25
    assert set(shown['time']) >= set(clock.PARTS) | {'unmeasured'}


def test_the_agent_can_mark_its_phase_only_as_a_session(store: Store) -> None:
    tools = asyncio.run(make_tools(store, Door(store, Settings(data=store.folder))).list_tools())
    names = {tool.name: tool for tool in tools}
    assert 'mark_phase' in names
    text = names['mark_phase'].description or ''
    assert 'checks' in text and 'working' in text
