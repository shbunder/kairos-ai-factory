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
from test_started_programs import config

from kairos import SILENT
from kairos.floor import board as floor_board
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.runner import session as session_module
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.run import Runner
from kairos.runner.session import Running
from kairos.store import Row, Store, now
from kairos.who import OWNER


def kinds(store: Store, kind: str) -> list[Row]:
    return store.all('SELECT * FROM activity WHERE project = ? AND kind = ? ORDER BY id', 'thing', kind)


def listed(store: Store, id: str) -> Row:
    return next(one for one in floor_sessions.sessions(store, OWNER, 'thing') if one['id'] == id)


def quiet_for(store: Store, id: str, seconds: float) -> None:
    """As if the session started, and said its last line, this long ago."""
    store.run('UPDATE sessions SET started = ? WHERE id = ?', now() - seconds, id)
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
    assert stuck['how'] == 'silent' and stuck['runs'] == ''
    assert floor_sessions.one_session(store, OWNER, id)['stuck']['how'] == 'silent'
    floor_board.tell_silent(store)
    floor_board.tell_silent(store)
    (said,) = kinds(store, 'silent')
    assert said['ticket'] == 'T-1' and 'said nothing for 45 minutes' in said['text']
    assert floor_orchestrator.wake(store) == ['thing']  # it is news that wakes the orchestrator


def test_a_command_that_still_runs_is_said_with_how_long(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = at_work(store, monkeypatch)
    floor_sessions.heard(
        store, 'box', id, {'lines': [{'kind': 'tool', 'text': 'Bash make check', 'mark': 'a'}]}
    )
    quiet_for(store, id, SILENT + 600)
    stuck = listed(store, id)['stuck']
    assert stuck['how'] == 'silent' and stuck['runs'] == 'Bash make check'
    floor_board.tell_silent(store)
    (said,) = kinds(store, 'silent')
    assert 'Bash make check' in said['text'] and 'still runs, for 55 minutes' in said['text']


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


# The runner: a program that stays silent after its input was closed.


def hangs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Running, list[Row]]:
    """A program that finishes its turn, and then stays, saying nothing, after its input was closed."""
    turn = json.dumps({'type': 'result', 'total_cost_usd': 0})
    program = f'import sys, time\nsys.stdin.readline()\nprint({turn!r}, flush=True)\ntime.sleep(600)'

    class Hangs(ClaudeCode):
        def command(self, order: Order) -> list[str]:
            return [sys.executable, '-c', program]

        def environment(self, order: Order) -> dict[str, str]:
            return {'PATH': '/usr/bin:/bin'}

    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return 'closing' if news.get('state') == 'turn' else 'working'  # the hub has nothing more for it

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


def test_the_runner_ends_it_in_its_rounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = Runner(config(root=tmp_path / 'kairos'), {'claude-code': ClaudeCode()})
    one, told = hangs(tmp_path, monkeypatch)
    runner.running['s'] = one
    time.sleep(0.6)
    runner._let_sleep()
    until(lambda: one.gone)
    assert any(line['kind'] == 'silenced' for news in told for line in news.get('lines') or [])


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
    """Two sessions at work, silent: one with no line, one whose last line is a command that still runs. Made
    when the test draws them, so that the minutes it reads are those it set."""
    return [
        {**SESSIONS[0], 'stuck': {'how': 'silent', 'since': time.time() - 3000, 'runs': ''}},
        {
            **SESSIONS[1],
            'machine': 'box',
            'stuck': {'how': 'silent', 'since': time.time() - 3300, 'runs': 'Bash make check'},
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
    assert 'A command still runs, for 55 min: Bash make check' in text
    rows = page.js(
        '[...document.querySelectorAll(".stuck")].map((one) => [...one.querySelectorAll("button, a.btn")]'
        '.map((b) => b.textContent.trim()))'
    )
    assert rows == [['Stop', 'Message'], ['Stop', 'Message']]
    assert page.js('document.querySelector(".stuck a.btn").getAttribute("href")') == '/p/thing/sessions/s-1'
    assert MACHINES  # the machines the sessions name
