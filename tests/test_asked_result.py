"""A session that stops without a result is asked once, in the same session, to go on or to hand in (KAI-423).
Only when it stops again without one does the rule for a session that broke off hold (test_broke_off.py)."""

from collections.abc import Callable
from typing import Any

import pytest
from conftest import Floor, orchestrator, until
from test_broke_off import _itself
from test_hands_out import BOX, rounds
from test_retries import newest, pass_time, start_builder

from kairos import asks, projects, tickets, tickets_move, tickets_write
from kairos.floor import handin, jobs, results, shared
from kairos.floor import sessions as floor_sessions
from kairos.store import Row, Store
from kairos.who import OWNER

LONG = 10 * 86400.0


def works(store: Store) -> str:
    """A builder at work on T-1, which has heard its first words."""
    id = start_builder(store)
    _hears(store)
    return id


def _hears(store: Store) -> list[Row]:
    """The machine gives its sessions what waits for them: those jobs."""
    taken = jobs.take(store, 'box')
    for job in taken:
        jobs.finished(store, 'box', job['id'])
        floor_sessions.heard(store, 'box', job['session'], {'state': 'working', 'took': [job['id']]})
    return taken


def stops(store: Store, id: str, **more: Any) -> str:
    """Its turn is over, and its program is still there: what the hub answers."""
    return floor_sessions.heard(store, 'box', id, {'state': 'turn', **more})


def asked(store: Store, key: str = 'T-1') -> list[str]:
    """The sentences on the ticket that say that its session was asked."""
    return [
        a['text'] for a in tickets.full(store, OWNER, 'thing', key)['activity'] if a['kind'] == handin.ASKED
    ]


def not_asked(store: Store, id: str, **more: Any) -> bool:
    return stops(store, id, **more) == 'closing' and not asked(store) and _hears(store) == []


def _outcomes(store: Store) -> list[str]:
    return [one['outcome'] for one in tickets.full(store, OWNER, 'thing', 'T-1')['results']]


# It is asked once, and its answer counts


def test_a_builder_that_stops_without_a_result_is_asked_in_the_same_session(
    store: Store, project: str
) -> None:
    id = works(store)
    assert stops(store, id) == 'starting'  # it goes on: its program is not closed
    assert asked(store) == [
        'The builder stopped without a result. Kairos asked it once to go on, or to hand one in.'
    ]
    [job] = _hears(store)
    assert (job['kind'], job['session']) == ('say', id)
    assert 'Hand in with `finish`' in job['text']
    assert 'cannot be met' in job['text'] and 'Do not build around it' in job['text']
    assert job['text'] in [line['text'] for line in floor_sessions.log(store, OWNER, id)]

    results.finish(store, _itself(store, id), 'success', 'It is painted.')
    assert stops(store, id) == 'closing'
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    assert _outcomes(store) == ['success']
    assert store.one('SELECT COUNT(*) AS n FROM sessions')['n'] == 1


def test_one_that_stops_again_is_not_asked_twice_and_one_more_follows(store: Store, project: str) -> None:
    id = works(store)
    stops(store, id)
    _hears(store)
    assert stops(store, id) == 'closing'
    assert _hears(store) == [] and len(asked(store)) == 1
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    assert shared.session(store, id)['state'] == 'ended' and _outcomes(store) == ['could_not_run']
    pass_time(store, id, LONG)
    assert rounds(store, 2) == ['thing/T-1']
    second = newest(store)
    [job] = _hears(store)
    assert second != id and 'You stopped without a result' not in job['prompt']  # nor is it told that
    assert stops(store, second) == 'starting'  # the next one is asked for itself


def test_words_nobody_heard_are_not_for_the_next_session(store: Store, project: str) -> None:
    id = works(store)
    stops(store, id)
    floor_sessions.end(store, id, 'failed', 'Its program crashed.', 'crash')  # before its machine took them
    pass_time(store, id, LONG)
    assert rounds(store, 1) == ['thing/T-1']
    [job] = _hears(store)
    assert 'You stopped without a result' not in job['prompt']


# None of these is asked


def test_one_with_a_result_is_not_asked(store: Store, project: str) -> None:
    id = works(store)
    results.finish(store, _itself(store, id), 'failed', 'The ticket cannot be met.')
    assert not_asked(store, id)


def test_one_that_is_woken_after_its_result_and_only_answers_is_not_asked(store: Store, project: str) -> None:
    id = works(store)
    results.finish(store, _itself(store, id), 'failed', 'The ticket cannot be met.')
    stops(store, id)
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    store.set('sessions', {'id': id}, asked_result=0)
    floor_sessions._say(store, OWNER, shared.session(store, id), 'Why?', 'you', ['Why?'])
    store.set('sessions', {'id': id}, state='working')
    _hears(store)
    assert not_asked(store, id)


def test_one_with_an_open_question_is_not_asked(store: Store, project: str) -> None:
    id = works(store)
    asks.ask(store, _itself(store, id), 'thing', 'Which way?', 'Left.', ['Left', 'Right'], 'T-1', id)
    assert stops(store, id) == 'waiting'
    assert asked(store) == [] and _hears(store) == []


@pytest.mark.parametrize('fails', [False, True], ids=['stopped', 'the stop failed'])
def test_one_that_a_person_stops_is_not_asked(store: Store, project: str, fails: bool) -> None:
    id = works(store)
    floor_sessions.stop(store, OWNER, id)
    [job] = jobs.take(store, 'box')
    if fails:
        jobs.finished(store, 'box', job['id'], 'It could not be stopped.')
    assert not_asked(store, id)


def test_one_whose_turn_went_wrong_as_at_a_limit_is_not_asked(store: Store, project: str) -> None:
    assert not_asked(store, works(store), well=False)


def test_one_that_named_a_missing_program_is_not_asked(store: Store, project: str) -> None:
    id = works(store)
    floor_sessions.lacks(store, _itself(store, id), 'docker')
    assert stops(store, id) == 'ended'
    assert asked(store) == [] and _hears(store) == []


@pytest.mark.parametrize('news', [{'state': 'idle'}, {'state': 'failed', 'reason': 'crash'}])
def test_one_whose_program_is_gone_is_not_asked(store: Store, project: str, news: Row) -> None:
    id = works(store)
    floor_sessions.heard(store, 'box', id, news)
    assert shared.session(store, id)['state'] in shared.OVER
    assert asked(store) == [] and _hears(store) == []


def test_the_orchestrator_is_not_asked(store: Store, project: str) -> None:
    lead = orchestrator(store).session or ''
    _hears(store)
    assert stops(store, lead) == 'idle' and _hears(store) == []


@pytest.mark.parametrize(
    'kind', [{'role': 'challenger'}, {'schedule': 'line'}, {'crossed': 1}], ids=lambda kind: next(iter(kind))
)
def test_a_challenge_a_session_on_a_schedule_and_one_on_the_old_rules_are_not_asked(
    store: Store, project: str, kind: Row
) -> None:
    id = works(store)
    store.set('sessions', {'id': id}, **kind)
    assert not_asked(store, id)


@pytest.mark.parametrize('away', [0, 1], ids=['on its machine', 'outside it, where it keeps its ticket'])
def test_one_whose_ticket_was_dropped_is_not_asked(store: Store, project: str, away: int) -> None:
    id = works(store)
    store.set('sessions', {'id': id}, away=away)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'dropped', 'Not needed.')
    assert not_asked(store, id, away=False)


# What holds back other words of Kairos holds this


@pytest.mark.parametrize('coordinator', [True, False])
def test_a_plan_that_is_nearly_used_up_holds_it_and_the_session_ends(
    store: Store, project: str, coordinator: bool
) -> None:
    id = works(store)
    projects.update(store, OWNER, 'thing', settings={'coordinator': coordinator})
    floor_sessions.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 95}]})
    assert not_asked(store, id)
    # Its program closes now, and may still end a turn of something it left running: it hears nothing more.
    floor_sessions.report(store, 'box', {**BOX, 'plan': []})
    assert not_asked(store, id)
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    assert _outcomes(store) == ['could_not_run']


def test_a_question_of_somebody_else_about_the_ticket_holds_it(store: Store, project: str) -> None:
    id = works(store)
    who = orchestrator(store)
    asks.ask(store, who, 'thing', 'Do we want this?', 'Yes.', ['Yes', 'No'], 'T-1', who.session)
    assert stops(store, id) == 'closing' and asked(store) == []


# With the runner and the made-up agent


def _begins(floor: Floor, words: str) -> str:
    tickets_write.add(floor.store, OWNER, 'thing', words, key='T-1')
    return floor_sessions.start(floor.store, OWNER, 'thing', 'T-1')['id']


def test_the_made_up_agent_is_asked_in_its_own_program_and_its_result_counts(
    go: Callable[..., Floor],
) -> None:
    it = go()
    id = _begins(it, 'Paint, but please forget the result')
    it.reaches(id, 'ended')
    assert _outcomes(it.store) == ['success']
    assert len(it.started()) == 1  # the same program: nothing was read again
    assert len(asked(it.store)) == 1


def test_the_made_up_agent_that_hands_in_nothing_is_asked_once(go: Callable[..., Floor]) -> None:
    it = go()
    id = _begins(it, 'Paint')
    it.reaches(id, 'ended')
    assert _outcomes(it.store) == ['could_not_run'] and len(asked(it.store)) == 1
    assert sum('You stopped without a result' in line for line in it.lines(id)) == 2  # asked, and its echo


def test_a_turn_of_the_made_up_agent_that_went_wrong_is_followed_by_no_words(
    go: Callable[..., Floor],
) -> None:
    it = go()
    id = _begins(it, 'please sign out')
    until(lambda: it.session(id)['state'] in shared.OVER)
    assert asked(it.store) == []
