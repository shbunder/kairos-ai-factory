"""An open question to the owner holds its ticket by itself, and the last answer frees it (KAI-401).
Nobody puts the ticket in the owner's name for it, and a name that stands there for something else is
never taken off by Kairos. Each test fails without its rule."""

import json
import threading
from typing import Any

import pytest
from conftest import Hub, orchestrator, orchestrator_key
from test_boundaries import call
from test_hands_out import add, box, on, rounds, sessions, why, working_session
from test_phase_steps import BOX, _command_jobs, _flow, _head, _machine, _ticket

from kairos import asks, holds, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import board as floor_board
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import phases
from kairos.floor import sessions as floor_sessions
from kairos.hub import _tick
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who

LAPTOP = Who('agent', 'a laptop')  # a session opened by hand: nobody of the factory waits for its answer


def ask(store: Store, who: Who = LAPTOP, key: str = 'T-1', **more: Any) -> Row:
    return asks.add(store, who, 'thing', 'One list or two?', '', ['One', 'Two'], key, **more)


def answer(store: Store, asked: Row, text: str = 'One') -> None:
    floor_orchestrator.answer_card(store, OWNER, asked['id'], text)


def give(store: Store, who: Who, to: str, key: str = 'T-1') -> None:
    tickets_write.edit(store, who, 'thing', key, assignee=to)


def named(store: Store) -> list[Row]:
    return store.all("SELECT * FROM activity WHERE kind = 'named' ORDER BY id")


def ready(store: Store) -> None:
    box(store)
    add(store, 'T-1')
    on(store)


def is_held(store: Store, words: str) -> None:
    """The board, Kairos and `start_session` all say no, and name the question."""
    said = why(store, 'T-1')
    assert said and said['rule'] == 'question' and not said['starts']
    assert f"T-1 waits for the owner's answer to {words}." in said['text']
    assert rounds(store, 2) == []
    for who in (OWNER, orchestrator(store)):
        with pytest.raises(Refused, match=words):
            floor_sessions.start(store, who, 'thing', 'T-1')


# 1. The question holds the ticket


def test_an_open_question_holds_a_ready_ticket_and_the_answer_frees_it(store: Store, project: str) -> None:
    ready(store)
    asked = ask(store)
    is_held(store, 'question 1')
    before = tickets.get(store, project, 'T-1')
    answer(store, asked)
    assert tickets.get(store, project, 'T-1') == before  # nobody touched it
    assert why(store, 'T-1')['rule'] == 'by_hand'
    assert rounds(store, 1) == ['thing/T-1']


def test_with_two_questions_only_the_second_answer_frees_it(store: Store, project: str) -> None:
    ready(store)
    first, second = ask(store), ask(store)
    is_held(store, 'questions 1 and 2')
    answer(store, first)
    is_held(store, 'question 2')
    answer(store, second)
    assert rounds(store, 1) == ['thing/T-1']


def test_the_first_of_two_answers_does_not_wake_the_session_that_asked_and_is_over(
    store: Store, project: str
) -> None:
    ready(store)
    id, builder = working_session(store)
    first, second = ask(store, builder), ask(store, builder)
    floor_sessions.end(store, id, 'ended')
    answer(store, first)
    assert floor_sessions.session(store, id)['state'] == 'ended'
    assert asks.get(store, first['id'])['answer'] == 'One'  # kept, for the next session
    with pytest.raises(Refused, match='question 2'):
        floor_orchestrator.say(store, orchestrator(store), id, 'Go on')
    answer(store, second)
    assert tickets.get(store, project, 'T-1')['session'] == id


def test_a_question_about_a_look_holds_as_any_other(store: Store, project: str) -> None:
    ready(store)
    asked = ask(store)
    store.set('asks', {'id': asked['id']}, look=1)
    is_held(store, 'question 1')


def test_news_a_permission_and_a_question_of_kairos_itself_hold_nothing(store: Store, project: str) -> None:
    ready(store)
    asks.add(store, LAPTOP, project, 'Something happened.', '', ['Seen'], 'T-1')
    ask(store, KAIROS)
    ask(store, kind='permission')
    assert holds.holding(store, project) == {}
    assert rounds(store, 1) == ['thing/T-1']


def test_a_question_from_before_they_had_numbers_holds_too(store: Store, project: str) -> None:
    ready(store)
    store.set('asks', {'id': ask(store)['id']}, number=0)
    is_held(store, 'a question')
    ask(store)
    is_held(store, '2 questions')


def test_a_session_at_work_or_waiting_for_its_own_answer_goes_on(store: Store, project: str) -> None:
    ready(store)
    id, builder = working_session(store)
    ask(store)  # of somebody else
    assert why(store, 'T-1') is None
    assert floor_sessions.heard(store, 'box', id, {'state': 'working'}) == 'working'
    own = ask(store, builder)
    assert floor_sessions.heard(store, 'box', id, {'state': 'idle'}) == 'waiting'
    answer(store, own)  # while the other question is still open
    assert floor_sessions.session(store, id)['state'] in ('held', 'starting')
    assert tickets.get(store, project, 'T-1')['session'] == id


def test_a_question_holds_the_next_command_and_not_one_that_runs(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', 'checking')
    _head(store, 'box', 'story/T-1', 'a' * 40)
    asked = ask(store)
    phases.tick(store)
    assert _command_jobs(store) == []
    assert 'question 1' in why(store, 'T-1')['text']
    answer(store, asked)
    phases.tick(store)
    assert len(_command_jobs(store)) == 1
    ask(store)
    said = why(store, 'T-1')
    assert said['rule'] == phases.PHASE and 'Its command' in said['text']


def test_the_board_never_says_it_waits_for_an_answer_that_is_there(store: Store, project: str) -> None:
    ready(store)
    asked = [ask(store), ask(store)]
    give(store, OWNER, '@owner')
    for one in asked:
        assert 'answer' in why(store, 'T-1')['text']
        answer(store, one)
    assert 'answer' not in why(store, 'T-1')['text'] and 'question' not in why(store, 'T-1')['text']


# 2. A person's name is not put there for a question


def test_an_agent_that_gives_a_held_ticket_to_the_owner_is_refused_and_the_owner_may(
    store: Store, project: str
) -> None:
    ready(store)
    asked = ask(store)
    lead = orchestrator(store)
    with pytest.raises(Refused, match=r'question 1.*The question holds it already'):
        give(store, lead, '@owner')
    assert tickets.get(store, project, 'T-1')['assignee'] == ''
    give(store, lead, 'builder')  # an agent's name is no person's
    give(store, OWNER, '@owner')
    give(store, OWNER, '')
    answer(store, asked)
    give(store, lead, '@owner')  # nothing is asked: for something else the orchestrator may


# 3. The name that is there already


def test_a_ticket_the_owner_has_for_something_else_stays_theirs_and_the_orchestrator_is_told_once(
    store: Store, project: str
) -> None:
    ready(store)
    give(store, OWNER, '@owner')
    first, second = ask(store), ask(store)
    answer(store, first)
    floor_board.tell_named(store)
    assert named(store) == []  # something else is still asked
    answer(store, second)
    for _ in range(3):
        floor_board.tell_named(store)
    (note,) = named(store)
    assert note['ticket'] == 'T-1' and floor_orchestrator._wakes(note)
    assert tickets.get(store, project, 'T-1')['assignee'] == '@owner'
    assert rounds(store, 2) == [] and sessions(store) == []
    with pytest.raises(Refused, match='T-1 is for The owner'):  # the owner put it there
        give(store, orchestrator(store), '')
    answer(store, ask(store))  # another question, later: news again
    floor_board.tell_named(store)
    assert len(named(store)) == 2


def test_the_orchestrator_takes_off_the_name_a_session_put_there_once_the_questions_are_answered(
    hub: Hub, project: str
) -> None:
    """As MAR-173 stood: the name was put there while the question waited, and nobody took it off."""
    store = hub.store
    ready(store)
    key = orchestrator_key(store)
    give(store, orchestrator(store), '@owner')
    asked = ask(store)
    went, text = call(hub, 'edit_ticket', key, key='T-1', assignee='')
    assert not went and 'T-1 is for The owner' in text  # not while it is asked
    answer(store, asked)
    with pytest.raises(Refused, match='T-1 is for The owner'):  # only off: it hands the ticket to nobody
        give(store, orchestrator(store), 'builder')
    went, text = call(hub, 'edit_ticket', key, key='T-1', assignee='')
    assert went, text
    assert rounds(store, 1) == ['thing/T-1']


def test_an_answer_from_before_the_name_says_nothing_of_it(store: Store, project: str) -> None:
    ready(store)
    asked = ask(store)
    answer(store, asked)
    store.set('asks', {'id': asked['id']}, answered=now() - 60)
    give(store, orchestrator(store), '@owner')
    floor_board.tell_named(store)
    assert named(store) == []
    with pytest.raises(Refused):
        give(store, orchestrator(store), '')


def test_the_orchestrator_hears_what_to_do_with_the_name(store: Store, project: str) -> None:
    ready(store)
    give(store, OWNER, '@owner')
    answer(store, ask(store))
    floor_board.tell_named(store)
    assert floor_orchestrator.wake(store) == [project]
    texts = json.dumps(store.all("SELECT text FROM messages WHERE who = 'Kairos'"))
    assert 'take the name off' in texts and 'T-1' in texts


def test_the_round_of_the_clock_tells_of_the_name(store: Store, project: str) -> None:
    ready(store)
    give(store, OWNER, '@owner')
    answer(store, ask(store))
    over = threading.Event()
    waits = iter([False, True])
    over.wait = lambda timeout=None: next(waits)  # type: ignore[method-assign]
    _tick(store, over, 0)
    assert len(named(store)) == 1
