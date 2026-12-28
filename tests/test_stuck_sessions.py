"""A session that hangs is named, from what its runner last reported (KAI-13, with KAI-18): silent, at work
with no line for SILENT seconds; gone, at work on a machine that went off. Being named changes nothing by
itself: the page puts Stop and Message beside it, and the orchestrator is told once. A program that says
nothing for SILENT seconds after its input was closed is ended by its runner, and its ticket says so."""

import json
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from chrome import Chromium, needs_chromium
from conftest import until
from page_probe import Probe
from test_hands_out import add, box, on, working_session
from test_page_repairs import MACHINES, OVERVIEW, PROJECT, SESSIONS, _fixtures, _text
from test_schedule import Once
from test_started_programs import config

from kairos import SILENT, asks, clock, tickets
from kairos.floor import board as floor_board
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor.place import let_on
from kairos.floor.shared import ON
from kairos.hub import _tick
from kairos.hub_runner import _permission_ask
from kairos.runner import session as session_module
from kairos.runner.agents import Order, claude_window
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.run import Runner
from kairos.runner.session import Running
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who


def kinds(store: Store, kind: str) -> list[Row]:
    return store.all('SELECT * FROM activity WHERE project = ? AND kind = ? ORDER BY id', 'thing', kind)


def listed(store: Store, id: str) -> Row:
    return next(one for one in floor_sessions.sessions(store, OWNER, 'thing') if one['id'] == id)


def quiet_for(store: Store, id: str, seconds: float) -> None:
    """As if the session started, came to work, and said its last line, this long ago."""
    store.run(
        'UPDATE sessions SET started = ?, at_work = ? WHERE id = ?', now() - seconds, now() - seconds, id
    )
    store.run('UPDATE session_log SET at = ? WHERE session = ?', now() - seconds, id)


def at_work(store: Store, monkeypatch: pytest.MonkeyPatch) -> str:
    """A builder at work on T-1, in a project that coordinates, and an orchestrator that heard all before."""
    box(store)
    add(store, 'T-1')
    on(store)
    id, _ = working_session(store)
    monkeypatch.setattr(floor_orchestrator, 'QUIET', 0.0)
    drain(store)
    return id


def drain(store: Store) -> None:
    floor_orchestrator.wake(store)
    if lead := floor_orchestrator.orchestrator(store, 'thing'):
        floor_sessions.heard(store, 'box', lead['id'], {'state': 'idle'})


def test_a_session_at_work_that_says_nothing_for_the_set_time_is_named_and_told_once(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    quiet_for(store, id, SILENT - 60)
    assert listed(store, id)['stuck'] is None  # not yet
    floor_board.tell_silent(store)
    assert kinds(store, 'silent') == []

    quiet_for(store, id, SILENT + 60)
    stuck = listed(store, id)['stuck']
    assert stuck['how'] == 'silent' and stuck['last'] == ''
    assert floor_sessions.one_session(store, OWNER, id)['stuck']['how'] == 'silent'
    floor_board.tell_silent(store)
    floor_board.tell_silent(store)
    (said,) = kinds(store, 'silent')
    assert said['ticket'] == 'T-1' and 'said nothing for 45 minutes' in said['text']
    assert floor_orchestrator.wake(store) == ['thing']  # it is news that wakes the orchestrator


def ask_permission(store: Store, id: str) -> str:
    """Its program asks whether it may push: the session waits, and the question is open."""
    who = Who('agent', 'builder T-1', 'thing', id)
    return _permission_ask(store, who, {'tool_name': 'Bash', 'tool_input': {'command': 'git push'}})['id']


def test_time_spent_waiting_for_an_answer_is_no_silence(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    line = {'kind': 'tool', 'text': 'Bash git push', 'mark': 'a'}
    floor_sessions.heard(store, 'box', id, {'lines': [line]})
    ask = ask_permission(store, id)
    quiet_for(store, id, 10 * SILENT)
    asks.answer(store, OWNER, ask, 'Allow')
    let_on(store, 'box')
    assert listed(store, id)['state'] == 'working' and listed(store, id)['stuck'] is None
    floor_board.tell_silent(store)
    assert kinds(store, 'silent') == []

    later = now() + SILENT + 60
    monkeypatch.setattr(floor_sessions, 'now', lambda: later)
    floor_sessions.heard(store, 'box', id, {'took': []})  # news that is no line is no sign of work
    stuck = listed(store, id)['stuck']  # silent since the answer, not since its last line
    assert stuck['how'] == 'silent' and round((later - stuck['since']) / 60) == 46
    assert round((later - stuck['last_at']) / 60) == 496


def test_a_question_taken_back_brings_it_back_to_work(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    ask = ask_permission(store, id)
    quiet_for(store, id, 10 * SILENT)
    floor_sessions.heard(store, 'box', id, {'state': 'working', 'settled': [ask]})
    assert listed(store, id)['state'] == 'working' and listed(store, id)['stuck'] is None


def test_the_time_before_a_restart_is_no_silence(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    quiet_for(store, id, 10 * SILENT)
    floor_sessions.hello(store, 'box', {'name': 'Box'})
    floor_sessions.heard(store, 'box', id, {'state': 'working'})
    assert listed(store, id)['state'] == 'working' and listed(store, id)['stuck'] is None
    later = now() + SILENT + 60
    monkeypatch.setattr(floor_sessions, 'now', lambda: later)
    assert listed(store, id)['stuck']['how'] == 'silent'


def test_the_step_of_its_last_line_is_said_with_when_it_began(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    floor_sessions.heard(
        store, 'box', id, {'lines': [{'kind': 'tool', 'text': 'Bash make check', 'mark': 'a'}]}
    )
    quiet_for(store, id, SILENT + 600)
    stuck = listed(store, id)['stuck']
    assert stuck['how'] == 'silent' and stuck['last'] == 'Bash make check'
    floor_board.tell_silent(store)
    (said,) = kinds(store, 'silent')
    assert 'Its last line, 55 minutes ago, is a step that may still run: Bash make check.' in said['text']


def test_it_is_no_longer_named_once_it_says_something(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    quiet_for(store, id, SILENT + 60)
    floor_board.tell_silent(store)
    floor_sessions.heard(store, 'box', id, {'lines': [{'kind': 'said', 'text': 'Still here.', 'mark': 'b'}]})
    assert listed(store, id)['stuck'] is None
    floor_board.tell_silent(store)
    assert not store.one("SELECT 1 FROM marks WHERE name LIKE 'silent:%'")
    quiet_for(store, id, SILENT + 60)  # silent once more: told once more
    floor_board.tell_silent(store)
    assert len(kinds(store, 'silent')) == 2


def test_one_that_waits_for_a_person_is_never_named(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    floor_sessions.heard(store, 'box', id, {'state': 'waiting', 'waiting': 'May I push?'})
    quiet_for(store, id, 10 * SILENT)
    assert listed(store, id)['state'] == 'waiting'
    assert listed(store, id)['stuck'] is None
    floor_board.tell_silent(store)
    assert kinds(store, 'silent') == [] and kinds(store, 'gone') == []


def test_a_session_on_a_machine_that_went_off_is_named_as_gone(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    store.run("UPDATE machines SET seen = ? WHERE id = 'box'", now() - 3600)
    stuck = listed(store, id)['stuck']
    assert stuck['how'] == 'gone'
    floor_board.tell_silent(store)
    floor_board.tell_silent(store)
    (said,) = kinds(store, 'gone')
    assert said['ticket'] == 'T-1' and 'went off' in said['text']
    assert kinds(store, 'silent') == []  # gone, not silent: nothing can be heard of it
    store.run("UPDATE machines SET seen = ? WHERE id = 'box'", now())  # the orchestrator works there too
    assert floor_orchestrator.wake(store) == ['thing']


@pytest.mark.parametrize('first', ['report', 'take', 'hello'])
def test_the_time_its_machine_was_off_is_no_silence(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    """A laptop that slept: its runner does not start anew, and its session was at work all the time."""
    id = at_work(store, monkeypatch)
    quiet_for(store, id, 3 * SILENT)
    store.run("UPDATE machines SET seen = ? WHERE id = 'box'", now() - 2 * SILENT)
    floor_board.tell_silent(store)
    assert listed(store, id)['stuck']['how'] == 'gone' and len(kinds(store, 'gone')) == 1

    back = now()
    if first == 'report':
        floor_sessions.report(store, 'box', {'name': 'Box'})
    elif first == 'take':  # the call for work may come before the report
        floor_jobs.take(store, 'box')
    else:  # one that is being stopped stays at work over a new start of its runner
        floor_sessions.stop(store, OWNER, id)
        floor_sessions.hello(store, 'box', {'name': 'Box'})
    assert listed(store, id)['state'] == 'working' and listed(store, id)['stuck'] is None
    floor_board.tell_silent(store)
    assert kinds(store, 'silent') == []

    store.run('UPDATE sessions SET at_work = at_work - ? WHERE id = ?', SILENT + 60, id)
    stuck = listed(store, id)['stuck']  # still no line: silent since its machine came back
    assert stuck['how'] == 'silent' and stuck['since'] >= back - SILENT - 60


def test_a_machine_that_stayed_on_does_not_hide_a_silence(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    quiet_for(store, id, SILENT + 60)
    floor_sessions.report(store, 'box', {'name': 'Box'})
    floor_jobs.take(store, 'box')
    assert listed(store, id)['stuck']['how'] == 'silent'


def hub_was_away(store: Store, seconds: float) -> None:
    """As if the hub stood still this long: its last beat and the last call of the machine are as old."""
    clock.beat(store)
    store.run('UPDATE clock_beat SET at = ?', now() - seconds)
    store.run("UPDATE machines SET seen = ? WHERE id = 'box'", now() - seconds)


def up_since(store: Store, seconds: float) -> None:
    store.run('UPDATE clock_beat SET back = ?', now() - seconds)


@pytest.mark.parametrize('how', ['started', 'woke up'])
def test_none_is_gone_until_its_machine_could_call_a_hub_that_was_away(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    id = at_work(store, monkeypatch)
    hub_was_away(store, 300)
    if how == 'started':
        clock.beat(store, first=True)  # as make_hub does
    assert listed(store, id)['stuck'] is None  # also before the first round
    _tick(store, Once(), 0)
    assert listed(store, id)['stuck'] is None and kinds(store, 'gone') == []

    up_since(store, ON - 5)
    floor_board.tell_silent(store)
    assert listed(store, id)['stuck'] is None and kinds(store, 'gone') == []
    up_since(store, ON + 1)  # it had the time to call in, and did not
    floor_board.tell_silent(store)
    floor_board.tell_silent(store)
    assert listed(store, id)['stuck']['how'] == 'gone' and len(kinds(store, 'gone')) == 1


def test_one_told_as_gone_is_not_told_again_after_a_restart_of_the_hub(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    at_work(store, monkeypatch)
    store.run("UPDATE machines SET seen = ? WHERE id = 'box'", now() - 3600)
    floor_board.tell_silent(store)
    clock.beat(store, first=True)
    floor_board.tell_silent(store)
    up_since(store, ON + 1)
    floor_board.tell_silent(store)
    assert len(kinds(store, 'gone')) == 1


def test_the_time_its_work_was_outside_its_machine_is_no_silence(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    floor_sessions.heard(store, 'box', id, {'state': 'working', 'away': True})
    quiet_for(store, id, 10 * SILENT)
    assert listed(store, id)['stuck'] is None
    floor_sessions.heard(store, 'box', id, {'away': False})
    assert listed(store, id)['state'] == 'working' and listed(store, id)['stuck'] is None
    quiet_for(store, id, SILENT + 60)
    floor_sessions.heard(store, 'box', id, {'away': False})  # it was back already: nothing new
    assert listed(store, id)['stuck']['how'] == 'silent'


# The runner: a program that stays silent after its input was closed.


def hangs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str = 'closing', more: str = ''
) -> tuple[Running, list[Row]]:
    """A program that finishes its turn, and then stays, saying nothing, after its input was closed. `state`:
    what the hub answers when the turn is over. `more`: a line it says after that."""
    turn = json.dumps({'type': 'result', 'total_cost_usd': 0})
    says = f'print({turn!r}, flush=True)\nprint({more!r}, flush=True)'
    program = f'import sys, time\nsys.stdin.readline()\n{says}\ntime.sleep(600)'

    class Hangs(ClaudeCode):
        def command(self, order: Order) -> list[str]:
            return [sys.executable, '-c', program]

        def environment(self, order: Order) -> dict[str, str]:
            return {'PATH': '/usr/bin:/bin'}

    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return state if news.get('state') == 'turn' else 'working'  # the hub has nothing more for it

    monkeypatch.setattr(session_module, 'SILENT', 0.5)
    order = Order('s', 'n', 'builder', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {})
    one = Running(Hangs(), order, tell)
    one.say('Go', 'job-1')
    until(lambda: any(news.get('state') == 'turn' for news in told))
    return one, told


def test_a_program_silent_for_the_set_time_after_its_input_was_closed_is_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, told = hangs(tmp_path, monkeypatch)
    assert not one.end_if_silent()  # its input was closed just now
    time.sleep(0.6)
    assert one.end_if_silent()
    assert not one.end_if_silent()  # once
    until(lambda: one.gone)
    until(lambda: any(news.get('state') == 'idle' for news in told))
    lines = [line for news in told for line in news.get('lines') or []]
    assert [line['kind'] for line in lines if line['kind'] == 'silenced'] == ['silenced']
    assert 'said nothing for' in next(line['text'] for line in lines if line['kind'] == 'silenced')


def noted(one: Running, what: str) -> None:
    """What the program that asks the owner notes in the session's notes (runner/approve.py)."""
    with (one.order.notes / claude_window.NOTED).open('a') as out:
        out.write(json.dumps({'hook_event_name': what, 'ask': 'q-1'}) + '\n')


def test_one_whose_permission_question_is_open_is_not_ended_and_its_silence_counts_from_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, told = hangs(tmp_path, monkeypatch, 'waiting')  # its turn is over, a part of it asks
    try:
        noted(one, claude_window.ASKED)
        until(lambda: bool(one._asking))
        one.close()  # it was quiet for long: see `_let_sleep`
        time.sleep(0.6)
        assert not one.end_if_silent()
        noted(one, claude_window.ANSWERED)
        until(lambda: not one._asking)
        assert not one.end_if_silent()  # answered just now
        time.sleep(0.6)
        assert one.end_if_silent()
        until(lambda: any(news.get('state') == 'idle' for news in told))
    finally:
        one.stop(1)


def test_a_question_nobody_waits_for_any_more_does_not_keep_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The program that asked was killed, so it noted nothing. No question lives longer than LONGEST."""
    one, told = hangs(tmp_path, monkeypatch, 'waiting')
    noted(one, claude_window.ASKED)
    until(lambda: bool(one._asking))
    one.close()
    time.sleep(0.6)
    monkeypatch.setattr(session_module, 'LONGEST', 0.1)
    assert one.end_if_silent()
    until(lambda: any(news.get('state') == 'idle' and news.get('settled') == ['q-1'] for news in told))


def test_one_ended_in_a_turn_the_hub_still_waits_for_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It began a turn by itself after its input was closed, and hangs in it: its work is not done."""
    more = json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'On.'}]}})
    one, told = hangs(tmp_path, monkeypatch, 'waiting', more)
    until(lambda: one._in_turn)
    one.close()
    time.sleep(0.6)
    assert one.end_if_silent()
    until(lambda: any(news.get('state') == 'failed' for news in told))
    failed = next(news for news in told if news.get('state') == 'failed')
    assert failed['reason'] == 'crash' and 'said nothing for' in failed['waiting']


def test_the_hub_is_not_left_with_a_session_whose_program_was_ended(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    ask = ask_permission(store, id)
    assert floor_sessions.heard(store, 'box', id, {'state': 'turn', 'given': []}) == 'waiting'
    line = {'kind': 'silenced', 'text': 'It said nothing.', 'mark': 'c'}
    news = {'lines': [line], 'state': 'idle', 'given': [], 'settled': [ask]}
    assert floor_sessions.heard(store, 'box', id, news) == 'ended'
    assert asks.get(store, ask)['answered'] is not None
    assert not tickets.get(store, 'thing', 'T-1')['session']  # its ticket is free


def test_the_runner_ends_it_in_its_rounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = Runner(config(root=tmp_path / 'kairos'), {'claude-code': ClaudeCode()})
    one, told = hangs(tmp_path, monkeypatch)
    runner.running['s'] = one
    time.sleep(0.6)
    runner._let_sleep()
    until(lambda: any(line['kind'] == 'silenced' for news in told for line in news.get('lines') or []))
    assert one.gone


def test_a_program_that_still_speaks_after_its_input_was_closed_is_not_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, _ = hangs(tmp_path, monkeypatch)
    try:
        time.sleep(0.6)
        one._hear('{"type": "system", "subtype": "status"}')  # a line, as from what it still finishes
        assert not one.end_if_silent()
    finally:
        one.stop(1)


def test_the_hub_puts_the_runner_s_words_on_the_ticket(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    words = 'It said nothing for 45 minutes after its input was closed, so the runner ended it.'
    floor_sessions.heard(store, 'box', id, {'lines': [{'kind': 'silenced', 'text': words, 'mark': 'c'}]})
    (said,) = kinds(store, 'silenced')
    assert said['ticket'] == 'T-1' and words in said['text']


# The page.


@pytest.fixture
def probe(tmp_path: Path, chromium: Chromium) -> Iterator[Callable[..., Probe]]:
    made: list[Probe] = []

    def make(width: int) -> Probe:
        made.append(Probe(tmp_path / f'page-{len(made)}', width, 900, 'dark', chromium))
        return made[-1]

    yield make
    for one in made:
        one.close()


def stuck_sessions() -> list[dict[str, Any]]:
    """Two sessions at work, silent: one with no line, one whose last line is a step it began. Made
    when the test draws them, so that the minutes it reads are those it set."""
    return [
        {**SESSIONS[0], 'stuck': {'how': 'silent', 'since': time.time() - 3000, 'last': '', 'last_at': 0}},
        {
            **SESSIONS[1],
            'machine': 'box',
            'stuck': {
                'how': 'silent',
                'since': time.time() - 3000,
                'last': 'Bash make check',
                'last_at': time.time() - 3300,
            },
        },
    ]


@needs_chromium
def test_the_page_names_a_stuck_session_with_stop_and_message_beside_it(probe: Callable[..., Probe]) -> None:
    page = probe(1440)
    stuck = stuck_sessions()
    overview: dict[str, Any] = {**OVERVIEW, 'sessions': stuck}
    props = {'project': PROJECT, 'part': [], 'sessions': stuck, 'overview': overview, 'asks': []}
    page.show('sessions', props, {**_fixtures(), 'overview': overview})
    text = _text(page)
    assert 'Silent: no line for 50 min' in text
    assert 'Its last line, 55 min ago, is a step that may still run: Bash make check' in text
    rows = page.js(
        '[...document.querySelectorAll(".stuck")].map((one) => [...one.querySelectorAll("button, a.btn")]'
        '.map((b) => b.textContent.trim()))'
    )
    assert rows == [['Stop', 'Message'], ['Stop', 'Message']]
    assert page.js('document.querySelector(".stuck a.btn").getAttribute("href")') == '/p/thing/sessions/s-1'
    assert MACHINES  # the machines the sessions name
