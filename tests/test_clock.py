"""Where the time of a ticket went: a span for each state of a session, and the checks it says it runs."""

import ast
import asyncio
import logging
import random
import re
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest import mock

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
    """The hub was seen at work until 10 s. An older Kairos ended the session at 20 s, and the hub starts
    again at 400 s: the work after 10 s is not counted, and no gap runs on to 400 s either, since the
    session may have ended at any time after 10 s, so the time it did not run is not shown."""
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
    assert (got['working'], got['gap']) == (10, 0)


def tick_to(store: Store, at: list[float], moment: float) -> None:
    """The hub's tick, every ten seconds, up to `moment` (a tick every few seconds is what the hub does)."""
    while at[0] < moment:
        at[0] = min(moment, at[0] + 10)
        clock.beat(store)


def test_a_clock_set_back_stands_still_until_the_clock_passes_the_moment_kept(
    store: Store, at: list[float], project: str
) -> None:
    """The stretch the clock went back over was counted when it first went by: it is counted once, not twice,
    and it is not a gap either. The time goes on again when the clock passes the moment kept."""
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 100)
    at[0] = T0 + 40  # set back by 60 s
    clock.beat(store)
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (100, 0)
    at[0] = T0 + 60  # still behind: nothing more is counted
    clock.beat(store)
    assert clock.of_ticket(store, 'thing', 'T-1')['working'] == 100
    tick_to(store, at, T0 + 150)  # the clock is past the moment kept again
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (150, 0)
    assert all(got[part] >= 0 for part in clock.TIME)


def test_a_span_written_while_the_clock_is_behind_starts_at_the_moment_kept(
    store: Store, at: list[float], project: str
) -> None:
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 100)
    at[0] = T0 + 40  # behind: the change is written at the moment kept, not before it
    put_state(store, 's1', 'waiting')
    at[0] = T0 + 130
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['waiting']) == (100, 30)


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
WRITES = re.compile(
    r'\b(UPDATE|INSERT\s+INTO|DELETE\s+FROM|REPLACE\s+INTO)\s+(?:main\.)?"?sessions"?\b', re.IGNORECASE
)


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


def older_write(store: Store, id: str, state: str, moment: float) -> None:
    """A change of a session by an older Kairos: it writes the row and keeps no span of it."""
    older = sqlite3.connect(store.folder / 'kairos.sqlite')
    older.execute('UPDATE sessions SET state = ?, updated = ? WHERE id = ?', (state, moment, id))
    older.commit()
    older.close()


def warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.levelno >= logging.WARNING]


def test_a_failure_in_keeping_the_time_does_not_stop_the_write(
    store: Store, at: list[float], project: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The state is written first. The clock fails after it: the state stands, the time after the last moment
    kept is not measured, and the failure is logged once."""
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 10)
    with (
        mock.patch.object(clock, '_open', side_effect=RuntimeError('clock fault')),
        caplog.at_level(logging.WARNING),
    ):
        store.set('sessions', {'id': 's1'}, state='waiting')
    assert store.one('SELECT state FROM sessions WHERE id = ?', 's1')['state'] == 'waiting'
    assert len(warnings(caplog)) == 1
    at[0] = T0 + 30
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap'], got['waiting']) == (10, 20, 0)


def test_a_full_disk_under_the_span_still_makes_the_state_change_alone(
    store: Store, at: list[float], project: str, caplog: pytest.LogCaptureFixture
) -> None:
    """On a full disk SQLite rolls the whole transaction back under the span's insert, and the state change
    with it. A change made alone is then made once more without keeping its time: the state stands, the time
    since the last moment kept is not measured, and the failure is logged once. The disk has room again for
    that retry."""
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 10)
    pages = store.one('PRAGMA page_count')['page_count']  # a limit of its own, on this made-up database
    store.run('CREATE TABLE filler (v TEXT)')
    real_open, tried = clock._open, []

    def full_disk(*args: Any) -> None:
        if tried:
            return real_open(*args)  # the disk has room again
        tried.append(args)
        store.run(f'PRAGMA max_page_count = {pages}')
        try:
            for _ in range(200):
                store.run('INSERT INTO filler (v) VALUES (?)', 'x' * 1000)
        finally:
            store.run('PRAGMA max_page_count = 1073741823')
        raise AssertionError('the limit of the made-up database did not fill')

    with (
        mock.patch.object(clock, '_open', side_effect=full_disk),
        caplog.at_level(logging.WARNING),
    ):
        store.set('sessions', {'id': 's1'}, state='waiting')
    assert len(tried) == 1
    assert store.one('SELECT state FROM sessions WHERE id = ?', 's1')['state'] == 'waiting'
    assert len(warnings(caplog)) == 1
    at[0] = T0 + 30
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap'], got['waiting']) == (10, 20, 0)


def test_a_failure_in_reading_the_sessions_before_a_write_still_writes_it(
    store: Store, at: list[float], project: str, caplog: pytest.LogCaptureFixture
) -> None:
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 10)
    with (
        mock.patch.object(clock, '_read', side_effect=RuntimeError('read fault')),
        caplog.at_level(logging.WARNING),
    ):
        store.set('sessions', {'id': 's1'}, state='waiting')
    assert store.one('SELECT state FROM sessions WHERE id = ?', 's1')['state'] == 'waiting'
    assert len(warnings(caplog)) == 1
    at[0] = T0 + 30
    got = clock.of_ticket(store, 'thing', 'T-1')
    # Whether it ran before the write is not known, so no gap is shown for it: the time is not counted.
    assert (got['working'], got['gap']) == (10, 0)


def test_a_change_by_an_older_kairos_is_not_measured_after_the_moment_that_is_sure(
    store: Store, at: list[float], project: str
) -> None:
    """Working until 10 s, when the hub was last sure. An older Kairos sets it waiting at 20 s, and this one
    sees it at 30 s: the time from 10 s is not measured, so it is not working, and the session works on
    from 30 s."""
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 10)
    at[0] = T0 + 20
    older_write(store, 's1', 'waiting', T0 + 20)
    at[0] = T0 + 30
    put_state(store, 's1', 'working')
    at[0] = T0 + 40
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap'], got['waiting']) == (10 + 10, 20, 0)


def test_the_hub_tick_finds_a_change_by_an_older_kairos_and_the_parts_add_up(
    store: Store, at: list[float], project: str
) -> None:
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 10)
    at[0] = T0 + 15
    older_write(store, 's1', 'waiting', T0 + 15)
    tick_to(store, at, T0 + 25)  # the tick finds it: not measured from 10 s, waiting from 25 s
    at[0] = T0 + 40
    put_state(store, 's1', 'ended')
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap'], got['waiting']) == (10, 15, 15)
    assert sum(got[part] for part in clock.TIME) == 40


def test_a_session_ended_by_an_older_kairos_is_not_given_a_gap_it_may_not_have(
    store: Store, at: list[float], project: str
) -> None:
    """It may have ended any time after the last moment that is sure, so no gap runs on past it: the time it
    did not run is not counted, and it is not counted as not measured either."""
    clock.beat(store)
    session(store, 's1', 'working')
    tick_to(store, at, T0 + 10)
    at[0] = T0 + 20
    older_write(store, 's1', 'ended', T0 + 20)
    at[0] = T0 + 60
    clock.beat(store)
    got = clock.of_ticket(store, 'thing', 'T-1')
    assert (got['working'], got['gap']) == (10, 0)


CHANGES = ('queued', 'starting', 'working', 'waiting', 'held', 'ended')


class Run:
    """One made-up run: the hub's writes, ticks and reads, the clock going forward and back, and an older
    Kairos that changes sessions. The truth is kept beside it: the clock's progress, counted once, while a
    session runs, and while it is working. The clock goes back only right after the hub has looked at it
    at its highest reading, as a tick does. An older Kairos changes a session only once before the hub
    looks at it again: a look is a tick, a write to the session, or a read of its ticket."""

    def __init__(self, folder: Path, rng: random.Random, monkeypatch: pytest.MonkeyPatch) -> None:
        folder.mkdir(parents=True)
        self.store = Store(folder)
        self.rng = rng
        self.reading = T0
        self.top = T0  # the highest reading there has been
        self.last = 'hub'
        self.pending: set[str] = set()
        self.state: dict[str, str] = {}
        self.ticket: dict[str, str] = {}
        self.real: dict[str, float] = {}
        self.working: dict[str, float] = {}
        monkeypatch.setattr(clock, 'now', lambda: self.reading)
        clock.beat(self.store)

    def advance(self) -> None:
        dt = self.rng.choice([-25.0, -5.0, 0.0, 3.0, 7.0, 10.0, 25.0, 70.0, 150.0])
        if dt < 0 and not (self.last == 'hub' and self.reading == self.top):
            dt = 0.0  # the clock goes back only right after the hub looked at its highest reading
        self.reading += dt
        gain = max(0.0, self.reading - self.top)  # the progress of the clock that was not counted before
        self.top = max(self.top, self.reading)
        for id, state in self.state.items():
            if state in clock.ACTIVE:
                self.real[id] += gain
                if state in ('starting', 'working'):
                    self.working[id] += gain

    def play(self, steps: int) -> None:
        for _ in range(steps):
            self.advance()
            roll = self.rng.random()
            if roll < 0.15 and len(self.state) < 12:
                self.add_session()
            elif roll < 0.40 and self.state:
                self.change_session()
            elif roll < 0.48 and self.state:
                clock.mark(self.store, self.rng.choice(list(self.state)), self.rng.choice(clock.PHASES))
                self.last = 'hub'
            elif roll < 0.68:
                clock.beat(self.store)
                self.pending.clear()
                self.last = 'hub'
            elif roll < 0.74:
                clock.beat(self.store, first=True)  # the hub starts again
                self.pending.clear()
                self.last = 'hub'
            elif roll < 0.86:
                self.check(self.rng.choice(['T-1', 'T-2']))
            elif self.state:
                self.older_change()
        for ticket in ('T-1', 'T-2'):
            self.check(ticket)

    def add_session(self) -> None:
        id = f's{len(self.state)}'
        state = self.rng.choice(['queued', 'starting', 'working'])
        self.ticket[id] = self.rng.choice(['T-1', 'T-2'])
        self.store.add(
            'sessions', id=id, project='thing', ticket=self.ticket[id], machine='box',
            role=self.rng.choice(['builder', 'lander']), state=state, started=self.reading,
            updated=self.reading, ours=1,
        )  # fmt: skip
        self.state[id], self.real[id], self.working[id] = state, 0.0, 0.0
        self.pending.discard(id)
        self.last = 'hub'

    def change_session(self) -> None:
        id = self.rng.choice(list(self.state))
        state = self.rng.choice(CHANGES)
        away = 1 if state == 'waiting' and self.rng.random() < 0.3 else 0
        self.store.set('sessions', {'id': id}, state=state, away=away, updated=self.reading)
        self.state[id] = state
        self.pending.discard(id)
        self.last = 'hub'

    def older_change(self) -> None:
        candidates = [id for id in self.state if id not in self.pending]
        if not candidates:
            return
        id = self.rng.choice(candidates)
        state = self.rng.choice(CHANGES)
        older_write(self.store, id, state, self.reading)
        self.state[id] = state
        self.pending.add(id)
        self.last = 'older'

    def check(self, ticket: str) -> None:
        ids = [id for id in self.ticket if self.ticket[id] == ticket]
        got = clock.of_ticket(self.store, 'thing', ticket)  # a read is a look at the ticket's sessions
        self.pending -= set(ids)
        self.last = 'hub'

        real = sum(self.real[id] for id in ids)
        working = sum(self.working[id] for id in ids)
        tolerance = len(clock.TIME)  # each part is a whole number of seconds
        assert all(got[part] >= 0 for part in clock.TIME), got
        assert sum(got[part] for part in clock.TIME) <= real + tolerance, (got, real)
        assert got['working'] + got['checks'] + got['landing'] <= working + tolerance, (got, working)


def test_random_runs_never_count_more_than_the_real_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many made-up runs, in random order with a fixed seed. Whatever comes, the parts of a ticket never add
    up to more than the real time of its sessions, and what is called working was in the state working.
    Where the hub cannot tell, the time is not measured."""
    for seed in range(60):
        run = Run(tmp_path / f'run{seed}', random.Random(seed), monkeypatch)  # noqa: S311 - seeded on purpose
        try:
            run.play(steps=80)
        finally:
            run.store.close()
