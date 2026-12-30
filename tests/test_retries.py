"""A step that could not run is tried again by Kairos, and only then goes to the orchestrator (KAI-314).

A session that could not run for a cause that can pass by itself (`RETRY_PASSES`: its machine went away, its
runner restarted, or its program crashed) is started again on the same ticket, with the same role, after a
pause that grows (`PAUSES`), up to `RETRIES` times in one phase of the ticket (one that broke off without a
cause gets one more: test_broke_off.py). After that the orchestrator is
woken once, with the reasons, and nothing starts by itself. A reason that does not pass, and a result the
session handed in, are never tried again by Kairos. A session on a machine that is away keeps its ticket. A
held orchestrator is said on the ticket, and the owner is asked after HELD_FOR.
"""

from collections.abc import Callable
from typing import Any

import pytest
from conftest import Floor
from test_failure_reasons import begun, offered
from test_hands_out import BOX, box, on, rounds, sessions, why, working_session
from test_never_still import kinds

from kairos import projects, tickets, tickets_write
from kairos.floor import board as floor_board
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import results, shared
from kairos.floor import sessions as floor_sessions
from kairos.store import Store, now
from kairos.who import OWNER, Who


def newest(store: Store, key: str = 'T-1') -> str:
    """The newest session on the ticket, whether it is at work or over."""
    return store.one(
        'SELECT id FROM sessions WHERE project = ? AND ticket = ? ORDER BY started DESC, rowid DESC',
        'thing',
        key,
    )['id']


def fail(store: Store, id: str, reason: str = 'machine', words: str = 'Its machine lost its notes.') -> None:
    """The session ends for a reason: it failed, and nothing was handed in."""
    floor_sessions.end(store, id, 'failed', words, reason)


def pass_time(store: Store, id: str, seconds: float) -> None:
    """As if the session ended that many seconds ago: what the pause counts from."""
    store.run('UPDATE sessions SET updated = ? WHERE id = ?', now() - seconds, id)


def start_builder(store: Store) -> str:
    """A builder that Kairos starts on T-1, which has not been heard of yet: its id."""
    box(store)
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1', state='ready')
    on(store)
    assert rounds(store, 1) == ['thing/T-1']
    return newest(store)


def holder(store: Store) -> None:
    """Two builders on T-1 in a row ended without a result: the orchestrator is needed for it."""
    for _ in range(2):
        id, _ = working_session(store)
        floor_sessions.end(store, id, 'ended')
        pass_time(store, id, shared.PAUSES[0] + 1)
    floor_board.tell_stuck(store)


def test_a_refused_start_is_tried_again_after_a_pause_and_goes_on_when_its_cause_is_gone(
    store: Store, project: str
) -> None:
    first = start_builder(store)
    fail(store, first)
    assert rounds(store, 1) == []  # the pause: Kairos does not start it again at once
    pass_time(store, first, shared.PAUSES[0] - 1)
    assert rounds(store, 1) == []  # still in the pause
    pass_time(store, first, shared.PAUSES[0] + 1)
    assert rounds(store, 1) == ['thing/T-1']  # the cause is gone: the same role starts again
    second = newest(store)
    assert second != first and sessions(store)[-1] == ('T-1', 'builder')
    assert store.one('SELECT state FROM sessions WHERE id = ?', second)['state'] in shared.AT_WORK


def test_each_pause_is_longer_than_the_one_before(store: Store, project: str) -> None:
    first = start_builder(store)
    fail(store, first)
    pass_time(store, first, shared.PAUSES[0] + 1)
    assert rounds(store, 1) == ['thing/T-1']
    second = newest(store)
    fail(store, second)
    pass_time(store, second, shared.PAUSES[0] + 1)
    assert rounds(store, 1) == []  # the second pause is longer than the first
    pass_time(store, second, shared.PAUSES[1] + 1)
    assert rounds(store, 1) == ['thing/T-1']


def test_after_the_third_try_the_orchestrator_is_woken_once_and_nothing_starts_by_itself(
    store: Store, project: str
) -> None:
    start_builder(store)
    for attempt in range(shared.RETRIES):
        fail(store, newest(store))
        pass_time(store, newest(store), shared.PAUSES[attempt] + 1)
        assert rounds(store, 1) == ['thing/T-1'], f'try {attempt + 1} of {shared.RETRIES} starts'
    fail(store, newest(store))  # the third try could not run either
    pass_time(store, newest(store), 10 * 86400.0)
    assert rounds(store, 3) == []  # nothing starts by itself, however long it waits

    floor_board.tell_stuck(store)
    floor_board.tell_stuck(store)  # the reason is said once
    (said,) = kinds(store, 'stuck')
    assert said['ticket'] == 'T-1' and 'could not run 4 times' in said['text']
    assert 'lost its notes' in said['text']  # the reasons go with it
    assert floor_orchestrator.wake(store) == ['thing']  # woken once
    assert floor_orchestrator.wake(store) == []
    assert rounds(store, 2) == []


@pytest.mark.parametrize('reason', ['plan', 'sign_in', 'setting', 'program'])
def test_a_reason_that_does_not_pass_is_not_tried_again(store: Store, project: str, reason: str) -> None:
    first = start_builder(store)
    fail(store, first, reason, 'Not a cause that passes.')
    pass_time(store, first, 10 * 86400.0)
    assert rounds(store, 2) == []
    assert len(sessions(store)) == 1


def test_a_new_commit_does_not_start_the_count_again(store: Store, project: str) -> None:
    first = start_builder(store)
    fail(store, first)
    pass_time(store, first, shared.PAUSES[0] + 1)
    assert rounds(store, 1) == ['thing/T-1']
    second = newest(store)
    commit = {
        'name': 'story/T-1',
        'at': 1,
        'ahead': 1,
        'behind': 0,
        'files': [],
        'remote': True,
        'dirty': False,
    }
    floor_sessions.report(store, 'box', {**BOX, 'setup': {project: {}}, 'branches': {project: [
        {**commit, 'commit': 'abc1234'}]}})  # fmt: skip
    fail(store, second)  # the branch has a commit now, and the phase of the ticket is the same
    pass_time(store, second, shared.PAUSES[1] + 1)
    assert rounds(store, 1) == ['thing/T-1']
    third = newest(store)
    fail(store, third)
    pass_time(store, third, shared.PAUSES[2] + 1)
    assert rounds(store, 1) == ['thing/T-1']  # the count went on, not from zero
    fail(store, newest(store))
    pass_time(store, newest(store), 10 * 86400.0)
    assert rounds(store, 1) == []


def test_a_result_the_session_handed_in_is_not_tried_again(store: Store, project: str) -> None:
    first = start_builder(store)
    results.finish(store, Who('agent', 'builder T-1', 'thing', first), 'failed', 'The work does not build')
    fail(store, first)
    pass_time(store, first, 10 * 86400.0)
    assert rounds(store, 2) == []
    assert tickets.get(store, 'thing', 'T-1')['session'] is None


def test_a_session_on_a_machine_that_is_away_keeps_its_ticket_and_gets_no_second_one(
    store: Store, project: str
) -> None:
    first = start_builder(store)
    store.set('sessions', {'id': first}, away=1)
    floor_sessions._over(store, first, 'failed', 'The program stopped', 'machine')
    assert store.one('SELECT state FROM sessions WHERE id = ?', first)['state'] == 'waiting'
    pass_time(store, first, 10 * 86400.0)
    assert rounds(store, 2) == []  # no second session beside it
    assert tickets.get(store, 'thing', 'T-1')['session'] == first  # it keeps its ticket
    assert store.one('SELECT COUNT(*) AS n FROM results WHERE session = ?', first)['n'] == 0


def test_a_held_orchestrator_is_said_on_the_ticket_and_the_owner_is_asked_after_half_an_hour(
    store: Store, project: str
) -> None:
    box(store)
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1', state='ready')
    on(store)
    holder(store)
    projects.update(
        store, OWNER, 'thing', settings={'coordinator': True, 'sessions_per_day': 1}
    )  # day is full
    floor_board.tell_held(store)
    (said,) = kinds(store, 'held')
    assert said['ticket'] == 'T-1' and 'held back' in said['text'] and 'number of sessions' in said['text']
    assert store.one("SELECT 1 FROM asks WHERE project = 'thing' AND says = 'held'") is None

    store.run("UPDATE marks SET value = ? WHERE name LIKE 'held:%'", now() - shared.HELD_FOR - 1)
    floor_board.tell_held(store)
    floor_board.tell_held(store)  # one question, not one each round
    assert (
        len(store.all("SELECT id FROM asks WHERE project = 'thing' AND says = 'held' AND answered IS NULL"))
        == 1
    )
    assert len(kinds(store, 'held')) == 1  # said once on the ticket


def test_an_answered_question_about_a_held_orchestrator_is_not_asked_again(
    store: Store, project: str
) -> None:
    box(store)
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1', state='ready')
    on(store)
    holder(store)
    projects.update(store, OWNER, 'thing', settings={'coordinator': True, 'sessions_per_day': 1})
    floor_board.tell_held(store)
    store.run("UPDATE marks SET value = ? WHERE name LIKE 'held:%'", now() - shared.HELD_FOR - 1)
    floor_board.tell_held(store)
    store.run("UPDATE asks SET answered = ?, answer = 'Seen' WHERE says = 'held'", now())
    floor_board.tell_held(store)
    floor_board.tell_held(store)
    asked = store.all("SELECT id FROM asks WHERE project = 'thing' AND says = 'held'")
    assert len(asked) == 1  # one question for the whole episode, answered or not
    assert len(kinds(store, 'held')) == 1


def test_a_plan_hold_asks_the_owner_without_telling_them_to_raise_the_day_number(
    store: Store, project: str
) -> None:
    box(store)
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1', state='ready')
    on(store)
    holder(store)
    floor_sessions.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 95}]})
    projects.update(
        store, OWNER, 'thing', settings={'coordinator': True, 'sessions_per_day': 9}
    )  # day has room
    floor_board.tell_held(store)
    (said,) = kinds(store, 'held')
    assert 'Claude plan' in said['text'] and 'number of sessions' not in said['text']
    store.run("UPDATE marks SET value = ? WHERE name LIKE 'held:%'", now() - shared.HELD_FOR - 1)
    floor_board.tell_held(store)
    (ask,) = store.all("SELECT question, advice FROM asks WHERE project = 'thing' AND says = 'held'")
    assert 'Claude plan' in ask['question'] and 'raise' not in ask['question'].lower()
    assert 'raise' not in ask['advice'].lower() and 'number' not in ask['advice'].lower()
    assert 'woken when the plan has room' in ask['advice']


def test_a_day_hold_asks_the_owner_and_names_the_day_number_to_raise(store: Store, project: str) -> None:
    box(store)
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1', state='ready')
    on(store)
    holder(store)
    projects.update(store, OWNER, 'thing', settings={'coordinator': True, 'sessions_per_day': 1})
    floor_board.tell_held(store)
    store.run("UPDATE marks SET value = ? WHERE name LIKE 'held:%'", now() - shared.HELD_FOR - 1)
    floor_board.tell_held(store)
    (ask,) = store.all("SELECT question, advice FROM asks WHERE project = 'thing' AND says = 'held'")
    assert 'Wait, or raise the number?' in ask['question']
    assert 'raise the number' in ask['advice'].lower()


def test_a_held_orchestrator_that_is_free_again_says_nothing_more(store: Store, project: str) -> None:
    box(store)
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1', state='ready')
    on(store)
    holder(store)
    projects.update(store, OWNER, 'thing', settings={'coordinator': True, 'sessions_per_day': 1})
    floor_board.tell_held(store)
    projects.update(store, OWNER, 'thing', settings={'coordinator': True, 'sessions_per_day': 9})
    floor_board.tell_held(store)
    assert store.one("SELECT 1 FROM marks WHERE project = 'thing' AND name LIKE 'held:%'") is None


def test_a_program_that_ends_by_itself_with_no_known_reason_crashed(
    go: Callable[..., Floor], tmp_path: Any
) -> None:
    it = go()
    program = tmp_path / 'bin' / 'claude'
    good = program.read_text()
    program.write_text('#!/bin/sh\necho "something broke" >&2\nexit 1\n')
    try:
        id = begun(it)
        one = it.reaches(id, 'failed')
        assert one['failed_for'] == 'crash'
        assert (
            offered(it, id)['retry'] is True
        )  # as for a machine that lost its notes: the owner may try again
    finally:
        program.write_text(good)


def test_the_board_says_the_failure_and_when_the_next_try_is(store: Store, project: str) -> None:
    first = start_builder(store)
    fail(store, first, 'machine', 'Its machine lost its notes.')
    pass_time(store, first, shared.PAUSES[0] - 1)
    row = why(store, 'T-1')
    assert row['rule'] == 'again' and 'lost its notes' in row['text'] and 'try 1 of 3' in row['text']


def test_where_the_coordinator_is_off_the_board_does_not_say_kairos_tries_it_again(
    store: Store, project: str
) -> None:
    first = start_builder(store)
    projects.update(store, OWNER, 'thing', settings={'coordinator': False})  # the owner starts the work
    fail(store, first, 'machine', 'Its machine lost its notes.')
    row = why(store, 'T-1')
    assert 'tries it again' not in row['text'] and row['rule'] != 'again'
    assert rounds(store, 2) == []  # and Kairos starts nothing by itself
