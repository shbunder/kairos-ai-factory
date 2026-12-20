"""Where the time of a ticket went: a span for each state of a session, and the checks it says it runs."""

import ast
import asyncio
import re
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

import kairos
from kairos import clock, hub, tickets
from kairos.door import Door
from kairos.errors import Refused
from kairos.settings import Settings
from kairos.store import Store
from kairos.tools import make_tools
from kairos.who import OWNER

T0 = 1_000_000.0  # an arbitrary moment; the clock is set by hand below


@pytest.fixture
def at(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The hub's clock: `at[0]` is now."""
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
    """A check marked, then a question to a person: the time of the question is waiting, not checks, and the
    check ends with the question, so the time after it is working."""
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
    assert (got['checks'], got['waiting'], got['working']) == (10, 40, 30)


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
    at[0] = T0 + 40
    put_state(store, 's1', 'working')  # changed again: still no spans for it, so still not measured
    at[0] = T0 + 100
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert got['unmeasured'] == 1
    assert (got['working'], got['waiting'], got['held'], got['checks'], got['landing']) == (0, 0, 0, 0, 0)
    assert store.one('SELECT COUNT(*) AS n FROM clock WHERE session = ?', 's1')['n'] == 0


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


def test_a_wait_or_a_wake_brings_the_phase_back_to_working(
    store: Store, at: list[float], project: str
) -> None:
    """Nothing is marked again after the wait and the wake: the one call does not colour the rest."""
    session(store, 's1', 'working')
    at[0] = T0 + 10
    clock.mark(store, 's1', 'checks')
    at[0] = T0 + 20
    put_state(store, 's1', 'waiting')
    at[0] = T0 + 60
    put_state(store, 's1', 'working')
    at[0] = T0 + 80
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['checks'], got['waiting'], got['working']) == (10, 40, 30)


def test_a_stopped_hub_leaves_a_gap_not_work(store: Store, at: list[float], project: str) -> None:
    """The hub was seen at work until 10 s; it was off until 400 s, when the session still worked."""
    clock.beat(store)
    session(store, 's1', 'working')
    at[0] = T0 + 10
    clock.beat(store)
    at[0] = T0 + 400
    clock.beat(store, first=True)
    at[0] = T0 + 460
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (10 + 60, 390)


def test_a_restart_after_a_short_stop_closes_the_spans_too(
    store: Store, at: list[float], project: str
) -> None:
    clock.beat(store)
    session(store, 's1', 'working')
    at[0] = T0 + 5
    clock.beat(store, first=True)  # started again five seconds later: those five are not measured
    at[0] = T0 + 8
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (3, 5)


def test_a_phase_is_brought_back_to_working_when_the_state_changes_within_work(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 's1', 'starting')
    at[0] = T0 + 5
    clock.mark(store, 's1', 'checks')
    at[0] = T0 + 10
    put_state(store, 's1', 'working')  # the same kind of span, another state: the check is over
    at[0] = T0 + 20
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['checks'], got['working']) == (5, 15)


def test_the_tick_of_the_hub_keeps_the_last_moment_it_was_seen(
    store: Store, at: list[float], project: str
) -> None:
    """The hub's tick, run for a moment with a short pause: it writes the last moment it was seen at work."""
    over = threading.Event()
    worker = threading.Thread(target=hub._tick, args=(store, over, 0.01), daemon=True)
    worker.start()
    time.sleep(0.2)
    over.set()
    worker.join(timeout=10)
    assert store.one('SELECT at FROM clock_beat WHERE id = 1')['at'] == T0


def test_a_jump_of_the_clock_forward_in_a_tick_is_a_gap_not_work(
    store: Store, at: list[float], project: str
) -> None:
    clock.beat(store)
    session(store, 's1', 'working')
    at[0] = T0 + 500
    clock.beat(store)  # more than a minute since the last moment: the stretch is not counted
    at[0] = T0 + 520
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (20, 500)


def test_a_span_an_older_kairos_could_not_close_counts_as_not_measured(
    store: Store, at: list[float], project: str
) -> None:
    """The hub was seen at work until 10 s. An older Kairos ended the session at 20 s, and it is started again
    at 400 s: the time after 10 s is a gap, not the work the session was doing when the older one ended it."""
    clock.beat(store)
    session(store, 's1', 'working')
    at[0] = T0 + 10
    clock.beat(store)
    at[0] = T0 + 20
    older = sqlite3.connect(store.folder / 'kairos.sqlite')
    older.execute("UPDATE sessions SET state = 'ended', updated = ? WHERE id = 's1'", (T0 + 20,))
    older.commit()
    older.close()
    at[0] = T0 + 400
    clock.beat(store, first=True)
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (10, 390)


def test_a_clock_set_back_is_a_gap_once_and_never_less_than_nothing(
    store: Store, at: list[float], project: str
) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 100
    clock.beat(store)
    at[0] = T0 + 40  # set back by 60 s
    clock.beat(store)
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (100, 60)
    at[0] = T0 + 60  # still behind: the same stretch is not a gap twice
    clock.beat(store)
    assert clock.of_ticket(store, 'thing', 'T-1')['gap'] == 60
    at[0] = T0 + 150  # the clock is past the last moment again
    clock.beat(store)
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (150, 60)
    assert all(got[part] >= 0 for part in clock.TIME)


def test_a_span_ended_under_a_clock_set_back_is_not_negative(
    store: Store, at: list[float], project: str
) -> None:
    at[0] = T0 + 100
    session(store, 's1', 'working')
    at[0] = T0 + 50  # the session began at 100 s; the clock now says 50 s
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert all(got[part] >= 0 for part in clock.TIME)
    assert got['working'] == 0
    spans = store.all('SELECT start, end FROM clock WHERE end IS NOT NULL')
    assert spans and all(span['end'] >= span['start'] for span in spans)


def test_the_last_moment_the_hub_was_seen_is_written_at_most_every_ten_seconds(
    store: Store, at: list[float]
) -> None:
    clock.beat(store)
    at[0] = T0 + 5  # a tick: nothing is written
    clock.beat(store)
    assert store.one('SELECT at FROM clock_beat WHERE id = 1')['at'] == T0
    at[0] = T0 + 10
    clock.beat(store)
    assert store.one('SELECT at FROM clock_beat WHERE id = 1')['at'] == T0 + 10


def test_an_older_kairos_still_reads_and_writes_what_this_one_wrote(
    store: Store, at: list[float], project: str
) -> None:
    """Sessions added, changed and ended by a connection that knows no function of this one, or trigger."""
    session(store, 's1', 'working')
    session(store, 's2', 'queued')
    at[0] = T0 + 10
    older = sqlite3.connect(store.folder / 'kairos.sqlite')
    older.execute("UPDATE sessions SET state = 'waiting', updated = ? WHERE id = 's1'", (T0 + 10,))
    older.execute(
        'INSERT INTO sessions (id, project, ticket, machine, role, state, started, updated, ours)'
        " VALUES ('s3', 'thing', 'T-1', 'box', 'builder', 'working', ?, ?, 1)",
        (T0 + 11, T0 + 11),
    )
    older.execute("UPDATE sessions SET state = 'ended', updated = ? WHERE id IN ('s2', 's3')", (T0 + 12,))
    older.commit()
    rows = older.execute('SELECT id, state FROM sessions ORDER BY id').fetchall()
    triggers = older.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger'").fetchone()[0]
    older.close()
    assert rows == [('s1', 'waiting'), ('s2', 'ended'), ('s3', 'ended')]
    assert triggers == 0


def test_the_triggers_of_an_earlier_build_are_dropped(store: Store, at: list[float], project: str) -> None:
    """An earlier build of this kept its spans by triggers that call a function only it registers: they stop
    older Kairos from writing a session, so this one drops them when it opens the database."""
    store.run('CREATE TRIGGER clock_session_new AFTER INSERT ON sessions BEGIN SELECT kairos_now(); END')
    assert store.all("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    reopened = Store(store.folder)
    try:
        assert reopened.all("SELECT name FROM sqlite_master WHERE type = 'trigger'") == []
        session(reopened, 's9', 'working')  # would fail: no function of that name
    finally:
        reopened.close()


def test_a_hub_that_starts_closes_its_spans_at_the_last_moment_it_was_seen(
    store: Store, at: list[float], project: str
) -> None:
    clock.beat(store)
    session(store, 's1', 'working')
    at[0] = T0 + 400
    hub.make_hub(Settings(data=store.folder), store=store)  # the hub starts, and says so first
    at[0] = T0 + 460
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (60, 400)


def test_a_running_ticket_says_it_is_running(store: Store, at: list[float], project: str) -> None:
    session(store, 's1', 'working')
    at[0] = T0 + 5
    assert clock.of_ticket(store, 'thing', 'T-1')['running'] is True
    put_state(store, 's1', 'ended')
    assert clock.of_ticket(store, 'thing', 'T-1')['running'] is False


def test_the_weeks_read_an_index_on_project_and_end(store: Store) -> None:
    rows = store.all("PRAGMA index_info('clock_by_project_end')")
    assert [row['name'] for row in rows] == ['project', 'end']


# A write to the sessions table, as SQL in a string: it must be inside `clock.around`, which reads the
# sessions before and after it, or it is in clock.py itself.
WRITES = re.compile(r'\b(UPDATE|INSERT\s+INTO|DELETE\s+FROM|REPLACE\s+INTO)\s+sessions\b', re.IGNORECASE)


def _inside_around(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.Call) and (
            (isinstance(node.func, ast.Name) and node.func.id == 'around')
            or (isinstance(node.func, ast.Attribute) and node.func.attr == 'around')
        ):
            return True
    return False


def test_no_write_to_a_session_goes_past_the_clock() -> None:
    """A scan of the code: every string that writes the sessions table is in `clock.around`, so no path that
    changes a session can leave out its spans. `Store.set`, `put` and `add` go through it for `sessions`."""
    root = Path(kairos.__file__).parent
    found, past = 0, []
    for path in sorted(root.rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
            elif isinstance(node, ast.JoinedStr):
                text = ''.join(part.value for part in node.values if isinstance(part, ast.Constant))
            else:
                continue
            if not WRITES.search(text):
                continue
            found += 1
            if path.name != 'clock.py' and not _inside_around(node, parents):
                past.append(f'{path.relative_to(root)}:{node.lineno}')
    assert past == []
    assert found >= 3  # the scan sees the writes it is about: the three raw ones, in tickets, asks and crew
