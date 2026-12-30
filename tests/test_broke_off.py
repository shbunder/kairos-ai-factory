"""A ticket never stands still for nothing (KAI-418). One whose session waits for an answer takes no place
in a state with a limit, nor of its agent, and goes on once it is answered. One whose builder broke off, so
that it ended without a result, gets one more by itself, where the work of the first stands. After the second
somebody looks."""

from typing import Any

import pytest
from test_hands_out import BOX, add, box, on, rounds, why
from test_retries import fail, newest, pass_time, start_builder

from kairos import asks, projects, tickets, tickets_move
from kairos.floor import jobs, orchestrator, results, rules, shared
from kairos.floor import sessions as floor_sessions
from kairos.store import Store, now
from kairos.who import OWNER, Who

LONG = 10 * 86400.0
PAUSE = shared.PAUSES[0]


def _itself(store: Store, id: str) -> Who:
    return Who('agent', shared.session(store, id)['name'], 'thing', id)


def _breaks_off(store: Store, ago: float = LONG, key: str = 'T-1') -> str:
    """The session on the ticket ends without a word, and without a result, that many seconds ago."""
    id = newest(store, key)
    floor_sessions.end(store, id, 'ended')
    pass_time(store, id, ago)
    return id


def _asks(store: Store, key: str) -> str:
    """The session on the ticket asks the owner something, and its turn is over: the id of the question."""
    id = newest(store, key)
    for job in jobs.take(store, 'box'):
        jobs.finished(store, 'box', job['id'])
    asks.ask(store, _itself(store, id), 'thing', f'Which way for {key}?', 'Left.', ['Left', 'Right'], key, id)
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    assert shared.session(store, id)['state'] == 'waiting'
    return store.one('SELECT id FROM asks WHERE session = ?', id)['id']


# 1. A ticket that waits for an answer takes no place in its state


def _two_at_work(store: Store) -> None:
    """Building takes two and has T-1 and T-2, each with a builder. T-3 and T-4 are ready."""
    box(store)
    for key in ('T-1', 'T-2', 'T-3', 'T-4'):
        add(store, key)
    on(store, at_most={'building': 2})
    assert rounds(store, 3) == ['thing/T-1', 'thing/T-2']
    assert why(store, 'T-3')['rule'] == 'state_full'


def test_with_two_tickets_that_wait_for_an_answer_a_third_starts(store: Store, project: str) -> None:
    _two_at_work(store)
    _asks(store, 'T-1')
    _asks(store, 'T-2')
    assert rounds(store, 1) == ['thing/T-3']


def test_an_answered_ticket_goes_on_when_its_state_is_full(store: Store, project: str) -> None:
    _two_at_work(store)
    ask = _asks(store, 'T-1')
    assert rounds(store, 2) == ['thing/T-3']  # one place came free, and no more
    waits = newest(store, 'T-1')
    orchestrator.answer_card(store, OWNER, ask, 'Left')
    assert shared.session(store, waits)['state'] == 'starting'  # it goes on: nothing is taken from it
    assert tickets.get(store, 'thing', 'T-1')['session'] == waits
    assert rounds(store, 2) == []
    assert 'at most 2, now 3' in why(store, 'T-4')['text']  # and it counts again


def test_a_session_that_asked_and_works_on_keeps_its_place(store: Store, project: str) -> None:
    _two_at_work(store)
    id = newest(store, 'T-1')
    asks.ask(store, _itself(store, id), 'thing', 'Which way?', 'Left.', ['Left', 'Right'], 'T-1', id)
    store.set('sessions', {'id': id}, state='working')
    assert rounds(store, 1) == []


def test_a_session_that_waits_without_a_question_keeps_its_place(store: Store, project: str) -> None:
    """As one whose work goes on outside its machine, where Kairos cannot see it."""
    _two_at_work(store)
    store.set('sessions', {'id': newest(store, 'T-1')}, state='waiting')
    assert rounds(store, 1) == []


# Nor does its session count for how many its agent does at once (KAI-425)


def _one_builder_at_once(store: Store) -> None:
    """The builder does one at a time, and is at work on T-1. T-2 and T-3 are ready."""
    box(store)
    for key in ('T-1', 'T-2', 'T-3'):
        add(store, key)
    agents = projects.get(store, 'thing')['settings']['agents']
    on(store, agents=[{**one, 'at_once': 1} if one['id'] == 'builder' else one for one in agents])
    assert rounds(store, 2) == ['thing/T-1']  # a builder at work counts
    assert why(store, 'T-2')['rule'] == 'agent_full'


def test_with_its_one_builder_waiting_for_an_answer_a_second_ticket_starts(
    store: Store, project: str
) -> None:
    _one_builder_at_once(store)
    _asks(store, 'T-1')
    assert rounds(store, 2) == ['thing/T-2']  # and that one counts, so no third
    assert why(store, 'T-3')['rule'] == 'agent_full'


def test_an_answered_session_goes_on_when_its_agent_is_at_its_limit(store: Store, project: str) -> None:
    _one_builder_at_once(store)
    ask = _asks(store, 'T-1')
    assert rounds(store, 1) == ['thing/T-2']
    waits, other = newest(store, 'T-1'), newest(store, 'T-2')
    orchestrator.answer_card(store, OWNER, ask, 'Left')
    assert shared.session(store, waits)['state'] == 'starting'
    assert shared.session(store, other)['state'] in shared.AT_WORK
    assert rounds(store, 2) == []
    assert 'is at work on 2, and does at most 1' in why(store, 'T-3')['text']  # it counts again


def test_a_builder_that_asked_and_works_on_or_waits_without_a_question_counts(
    store: Store, project: str
) -> None:
    _one_builder_at_once(store)
    id = newest(store, 'T-1')
    store.set('sessions', {'id': id}, state='waiting')
    assert rounds(store, 1) == []
    asks.ask(store, _itself(store, id), 'thing', 'Which way?', 'Left.', ['Left', 'Right'], 'T-1', id)
    store.set('sessions', {'id': id}, state='working')
    assert rounds(store, 1) == []


# 2. A builder that broke off is followed by one more


def test_a_builder_that_ended_without_a_result_is_followed_by_one_more(store: Store, project: str) -> None:
    start_builder(store)
    _breaks_off(store, PAUSE - 5)
    assert rounds(store, 1) == []  # not at once: the pause there is
    said = why(store, 'T-1')
    assert said['rule'] == rules.AGAIN and 'try 1 of 1' in said['text']
    pass_time(store, newest(store), PAUSE + 1)
    assert rounds(store, 1) == ['thing/T-1']

    _breaks_off(store)
    assert rounds(store, 3) == []  # after the second nothing starts, however long it waits
    said = why(store, 'T-1')
    assert said['rule'] == rules.LEFT_UNDONE and 'could not run 2 times in a row' in said['text']

    floor_sessions.start(store, OWNER, 'thing', 'T-1')  # somebody looked, and that one breaks off too
    _breaks_off(store)
    assert rounds(store, 2) == []


def test_a_failure_nobody_named_a_reason_for_is_followed_by_one_more(store: Store, project: str) -> None:
    """Such as a machine that was too busy to answer in time."""
    for _ in range(2):
        start_builder(store) if not store.one('SELECT 1 FROM sessions') else rounds(store, 1)
        fail(store, newest(store), 'other', 'Command git timed out after 300 seconds')
        pass_time(store, newest(store), LONG)
    assert store.one('SELECT COUNT(*) AS n FROM sessions')['n'] == 2
    assert rounds(store, 2) == []
    assert 'timed out' in why(store, 'T-1')['text']


def test_a_ticket_made_ready_after_its_builder_broke_off_gets_one_more_too(
    store: Store, project: str
) -> None:
    """The ten of 24 and 25 December stood in Ready."""
    start_builder(store)
    _breaks_off(store)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')
    assert rounds(store, 1) == ['thing/T-1']
    _breaks_off(store)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')
    assert rounds(store, 2) == []  # a move to Ready does not start the count again


def test_after_a_machine_that_went_away_one_that_broke_off_still_gets_its_one_more(
    store: Store, project: str
) -> None:
    fail(store, start_builder(store))
    pass_time(store, newest(store), LONG)
    assert rounds(store, 1) == ['thing/T-1']
    _breaks_off(store)
    assert rounds(store, 1) == ['thing/T-1']
    fail(store, newest(store))  # the one more ended without a result too, whatever the cause
    pass_time(store, newest(store), LONG)
    assert rounds(store, 2) == []


# What stays as it is


def test_a_builder_that_handed_in_failed_is_not_started_again(store: Store, project: str) -> None:
    id = start_builder(store)
    results.finish(store, _itself(store, id), 'failed', 'The ticket cannot be built this way.')
    _breaks_off(store)
    assert rounds(store, 2) == [] and why(store, 'T-1')['rule'] == rules.LEFT_UNDONE


def test_a_builder_that_somebody_stopped_is_not_started_again(store: Store, project: str) -> None:
    id = start_builder(store)
    floor_sessions.stop(store, OWNER, id)
    pass_time(store, id, LONG)
    assert shared.session(store, id)['state'] == 'ended'
    assert rounds(store, 2) == [] and why(store, 'T-1')['rule'] == rules.LEFT_UNDONE


def test_a_ticket_sent_back_on_purpose_is_not_started_again(store: Store, project: str) -> None:
    start_builder(store)
    _breaks_off(store)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'built')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'building', 'Not like this.')
    assert rounds(store, 2) == [] and why(store, 'T-1')['rule'] == rules.LEFT_UNDONE


def test_a_ticket_moved_back_while_its_builder_works_is_not_started_again(store: Store, project: str) -> None:
    start_builder(store)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready', 'Not now.')
    _breaks_off(store)
    assert rounds(store, 2) == [] and why(store, 'T-1')['rule'] == rules.LEFT_UNDONE


def test_a_machine_that_lacks_a_program_it_said_it_has_is_not_tried_again(store: Store, project: str) -> None:
    box(store, has=['docker'])
    add(store, 'T-1', needs=['docker'])
    on(store)
    assert rounds(store, 1) == ['thing/T-1']
    floor_sessions.lacks(store, _itself(store, newest(store)), 'docker')
    pass_time(store, newest(store), LONG)
    floor_sessions.hello(store, 'box', {**BOX, 'has': ['docker']})
    assert rounds(store, 2) == []


# What it left behind is not lost


def _leaves_work_on_the_small_machine(store: Store, project: str, **data: Any) -> None:
    """A builder on Small, which has one place, broke off. Box has many more places free."""
    floor_sessions.hello(store, 'small', {**BOX, 'name': 'Small', 'room': 1})
    start_builder(store)
    store.set('sessions', {'id': newest(store)}, machine='small')
    store.add(
        'branches', project=project, machine='small', name='story/T-1', seen=now(),
        data={'folder': '/work/T-1', 'ahead': 0, 'dirty': False, 'pushed': True, **data},
    )  # fmt: skip
    _breaks_off(store)


@pytest.mark.parametrize('left', [{'dirty': True}, {'ahead': 1, 'pushed': False}], ids=['changes', 'commits'])
def test_the_next_one_goes_to_the_machine_that_has_the_work_and_is_told(
    store: Store, project: str, left: dict[str, Any]
) -> None:
    _leaves_work_on_the_small_machine(store, project, **left)
    assert rounds(store, 1) == ['thing/T-1']
    second = newest(store)
    assert shared.session(store, second)['machine'] == 'small'
    prompt = store.one("SELECT payload FROM jobs WHERE session = ? AND kind = 'start'", second)['payload']
    assert 'may have left work that is in no commit' in prompt['prompt']


def test_a_first_session_is_not_told_of_work_left_behind(store: Store, project: str) -> None:
    id = start_builder(store)
    prompt = store.one("SELECT payload FROM jobs WHERE session = ? AND kind = 'start'", id)['payload']
    assert 'left work' not in prompt['prompt']


def test_with_nothing_left_behind_it_goes_where_there_is_most_room(store: Store, project: str) -> None:
    _leaves_work_on_the_small_machine(store, project)
    assert rounds(store, 1) == ['thing/T-1']
    assert shared.session(store, newest(store))['machine'] == 'box'


def test_it_waits_for_that_machine_while_it_is_off(store: Store, project: str) -> None:
    _leaves_work_on_the_small_machine(store, project, dirty=True)
    store.run("UPDATE machines SET seen = 1 WHERE id = 'small'")
    assert rounds(store, 1) == []
    said = why(store, 'T-1')
    assert 'Small is off' in said['text'] and 'stands on Small' in said['text']


def test_work_the_owner_asks_for_on_another_machine_goes_there(store: Store, project: str) -> None:
    _leaves_work_on_the_small_machine(store, project, dirty=True)
    assert floor_sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['machine'] == 'box'


def test_a_reviewer_that_broke_off_after_a_builder_is_counted_for_itself(store: Store, project: str) -> None:
    """A builder that moved its ticket on itself, as on the old rules, ended without a result as well."""
    id = start_builder(store)
    tickets_move.by_phase(store, 'thing', 'T-1', 'building', 'built', 'It works')
    _breaks_off(store)
    assert rounds(store, 1) == ['thing/T-1']
    assert newest(store) != id and shared.session(store, newest(store))['role'] == 'reviewer'
    _breaks_off(store)
    assert rounds(store, 1) == ['thing/T-1']


def test_the_limit_of_builder_starts_still_holds(store: Store, project: str) -> None:
    start_builder(store)
    projects.update(store, OWNER, 'thing', settings={'builder_starts_per_ticket': 1})
    _breaks_off(store)
    assert rounds(store, 2) == [] and why(store, 'T-1')['rule'] == 'ticket_full'
