"""What happens when news is late, gets lost, or comes at the same time as other news."""

import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from conftest import Floor, Hub, listening, until

from kairos import __version__, asks, projects, tickets, tickets_claim, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator, shared
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.runner import session as session_module
from kairos.runner.agents import Heard, Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.settings import Settings
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'runner': __version__}


def work(store: Store, key: str = 'T-1') -> str:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, 'thing', 'Something', key=key)
    return floor_sessions.start(store, OWNER, 'thing', key)['id']


def finish_all(store: Store) -> None:
    for job in floor_jobs.take(store, 'box'):
        floor_jobs.finished(store, 'box', job['id'])


# On the hub


def test_an_answer_during_the_turn_keeps_the_session(store: Store, project: str) -> None:
    id = work(store)
    finish_all(store)
    floor_sessions.heard(store, 'box', id, {'state': 'working'})
    orchestrator.say(store, OWNER, id, 'Blue')
    job = floor_jobs.take(store, 'box')[0]['id']
    assert floor_sessions.heard(store, 'box', id, {'state': 'idle', 'given': []}) == 'starting'
    assert tickets.get(store, project, 'T-1')['session'] == id
    assert floor_sessions.heard(store, 'box', id, {'state': 'idle', 'given': [job]}) == 'ended'


def test_late_news_wakes_nobody(store: Store, project: str) -> None:
    id = work(store)
    floor_sessions.end(store, id, 'ended')
    assert floor_sessions.heard(store, 'box', id, {'state': 'working'}) == 'ended'


@pytest.mark.parametrize(
    ('over', 'news'),
    [
        ('ended', {'result': {'outcome': 'success', 'summary': 'Built.', 'report': '', 'commit': 'b' * 40}}),
        ('ended', {'commit': 'b' * 40}),
        ('ended', {'state': 'working'}),
        ('ended', {'state': 'working', 'away': True}),
        ('ended', {'state': 'failed', 'waiting': 'exit 1', 'reason': 'crash'}),
        ('failed', {'state': 'turn'}),
        ('failed', {'state': 'idle'}),
        ('failed', {'state': 'ended'}),
        ('ended', {'settled': ['q']}),
    ],
    ids=['result', 'commit', 'working', 'away', 'failed', 'turn', 'idle', 'ended', 'settled'],
)
def test_late_news_changes_nothing_of_a_session_that_is_over(
    store: Store, project: str, over: str, news: Row
) -> None:
    id = work(store)
    finish_all(store)
    floor_sessions.heard(store, 'box', id, {'state': 'working', 'commit': 'a' * 40})
    floor_sessions.end(store, id, over, 'It was stopped')
    store.add(
        'asks', id='q', session=id, project=project, kind='permission', by='builder', question='May it?',
        at=now(),
    )  # fmt: skip

    def kept() -> tuple[Row, Row, list[Row]]:
        one = shared.session(store, id)
        del one['updated']  # when it was last heard of
        return one, asks.get(store, 'q'), store.all('SELECT * FROM results')

    before = kept()
    assert floor_sessions.heard(store, 'box', id, news) == over
    assert kept() == before


def test_what_a_session_that_is_over_said_and_cost_is_still_kept(store: Store, project: str) -> None:
    id = work(store)
    floor_sessions.end(store, id, 'ended')
    line = {'kind': 'said', 'text': 'My last words.', 'mark': 'l'}
    news = {'state': 'working', 'lines': [line], 'folder': '/work', 'address': 'https://there.example/1'}
    assert floor_sessions.heard(store, 'box', id, {**news, 'costs': [{'mark': 'c', 'amount': 2}]}) == 'ended'
    one = shared.session(store, id)
    assert (one['said'], one['cost'], one['folder']) == ('My last words.', 2, '/work')
    assert one['address'] == 'https://there.example/1'


def test_a_job_that_got_lost_is_offered_again(store: Store, project: str) -> None:
    work(store)
    first = floor_jobs.take(store, 'box')
    assert floor_jobs.take(store, 'box') == []
    store.run('UPDATE jobs SET taken = ?', now() - floor_jobs.AGAIN - 30)
    assert [job['id'] for job in floor_jobs.take(store, 'box')] == [first[0]['id']]
    floor_jobs.finished(store, 'box', first[0]['id'])
    store.run('UPDATE jobs SET taken = ?', now() - floor_jobs.AGAIN - 30)
    assert floor_jobs.take(store, 'box') == []


def test_a_message_that_could_not_be_given_frees_the_ticket(store: Store, project: str) -> None:
    id = work(store)
    finish_all(store)
    orchestrator.say(store, OWNER, id, 'Go on')
    floor_jobs.finished(store, 'box', floor_jobs.take(store, 'box')[0]['id'], 'no network')
    assert shared.session(store, id)['state'] == 'failed'
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_after_a_restart_one_that_waited_for_permission_goes_on(store: Store, project: str) -> None:
    id = work(store)
    finish_all(store)
    ask = asks.add(store, Who('agent', 'b', project, id), project, 'May it?', 'ls', kind='permission')
    store.set('sessions', {'id': id}, state='waiting')
    floor_sessions.hello(store, 'box', BOX)
    assert asks.get(store, ask['id'])['answered'] is not None
    assert [(j['kind'], j['session']) for j in floor_jobs.take(store, 'box')] == [('say', id)]


def test_a_ticket_taken_before_the_first_report_is_freed_at_the_end(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'Something', key='T-1')
    tickets_claim.claim(store, OWNER, project, 'T-1', 'by-hand')
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [{'id': 'by-hand', 'state': 'working'}]})
    assert shared.session(store, 'by-hand')['ticket'] == 'T-1'
    floor_sessions.report(store, 'box', BOX)  # it could not tell: nothing is over
    assert tickets.get(store, project, 'T-1')['session'] == 'by-hand'
    floor_sessions.report(store, 'box', {**BOX, 'sessions': []})
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_a_session_opened_elsewhere_counts_where_its_ticket_is(store: Store, project: str) -> None:
    projects.create(store, OWNER, 'other', 'Other', repo='https://github.com/someone/other')
    tickets_write.add(store, OWNER, 'other', 'Something', key='O-1')
    seen = {**BOX, 'sessions': [{'id': 'by-hand', 'state': 'working', 'repo': 'github.com/someone/thing'}]}
    floor_sessions.report(store, 'box', seen)
    assert shared.session(store, 'by-hand')['project'] == project
    with pytest.raises(Refused, match='another project'):
        tickets_claim.claim(store, Who('agent', 'a', 'other'), 'other', 'O-1', 'by-hand')
    tickets_claim.claim(store, Who('agent', 'a'), 'other', 'O-1', 'by-hand')
    floor_sessions.report(store, 'box', seen)
    assert shared.session(store, 'by-hand')['project'] == 'other'
    tickets_move.move(store, OWNER, 'other', 'O-1', 'done')
    floor_sessions.report(store, 'box', seen)
    assert shared.session(store, 'by-hand')['project'] == project


# On a machine


def test_a_program_that_cannot_tell_is_not_an_empty_list(
    fake: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert ClaudeCode().others(dict(os.environ)) == []
    monkeypatch.setenv('FAKE_AGENTS', 'not what you expect')
    assert ClaudeCode().others(dict(os.environ)) is None


def test_stopping_the_runner_fails_no_session(go: Callable[..., Floor]) -> None:
    it = go(room=3)
    ids = []
    for number in range(3):
        tickets_write.add(it.store, OWNER, 'thing', 'Slow', key=f'T-{number}')
        ids.append(
            floor_sessions.start(it.store, OWNER, 'thing', f'T-{number}', words='please take long')['id']
        )
    for id in ids:
        it.reaches(id, 'working')
    until(lambda: len(it.runner.running) == 3)
    it.runner.over.set()
    until(lambda: not any(one._process.poll() is None for one in it.runner.running.values()))
    time.sleep(0.3)
    assert {it.session(id)['state'] for id in ids} == {'working'}


def test_one_bad_round_does_not_end_the_reports(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    rounds: list[int] = []

    def report() -> None:
        rounds.append(1)
        raise subprocess.TimeoutExpired('git fetch', 300)

    monkeypatch.setattr(it.runner, 'report', report)
    monkeypatch.setattr('kairos.runner.run.REPORT', 0.01)
    thread = threading.Thread(target=it.runner.watch, daemon=True)
    thread.start()
    until(lambda: len(rounds) > 2)


def test_two_messages_are_two_turns_or_one(
    go: Callable[..., Floor],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`please take along` answers two messages in one turn, as a real agent may."""
    monkeypatch.setattr(session_module, 'NOTHING_FOLLOWS', 0.3)
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1', words='please take along')['id']
    it.reaches(id, 'working')
    until(lambda: id in it.runner.running)
    orchestrator.say(it.store, OWNER, id, 'And blue')
    it.reaches(id, 'ended')
    assert any('And blue' in line for line in it.lines(id) if line.startswith('together'))


# The hub stops


def test_a_hub_that_stops_lets_go_of_whoever_waits(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = work(store)
    finish_all(store)
    session = {'Authorization': f'Bearer {floor_sessions.new_key(store, "box", id)}'}
    key = {'Authorization': f'Bearer {make_key(store, "machine", "box")}'}
    owner = {'Authorization': f'Bearer {make_key(store, "owner", "owner")}', 'X-Kairos': '1'}
    inside: list[str] = []  # who waits at this moment

    def watched(name: str) -> Callable[..., object]:
        real = getattr(store, name)

        def wait(*told: object) -> object:
            inside.append(name)
            try:
                return real(*told)
            finally:
                inside.remove(name)

        return wait

    for name in ('wait', 'news'):
        monkeypatch.setattr(store, name, watched(name))
    came: dict[str, object] = {}

    def take(address: str) -> None:
        answer = httpx.post(f'{address}/api/runner/take', json={}, headers=key, timeout=30)
        came['take'] = (answer.status_code, answer.text)

    def may_it(address: str) -> None:
        with httpx.Client(base_url=address, headers=session, timeout=30) as hub:
            told = {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}
            ask = hub.post('/api/hook/permission', json=told).json()['id']
            answer = hub.get(f'/api/hook/permission/{ask}')
        came['permission'] = (answer.status_code, answer.text)  # an error here counts as a no

    def look(address: str) -> None:
        with httpx.stream('GET', f'{address}/api/news', headers=owner, timeout=30) as page:
            came['page'] = b''.join(page.iter_raw()).startswith(b'event: open')  # else it was cut off

    with listening(make_hub(Settings(data=store.folder), store, ticks=3600)) as address:
        threads = [threading.Thread(target=one, args=(address,)) for one in (take, may_it, look)]
        for thread in threads:
            thread.start()
        until(lambda: sorted(inside) == ['news', 'wait', 'wait'])
    for thread in threads:
        thread.join()
    assert came == {'take': (200, '[]'), 'permission': (200, '{"answer":null}'), 'page': True}


def test_a_runner_over_gives_up_its_open_call_for_work(
    store: Store, address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runner that is over takes no more work: its open call for work gives up at once (KAI-307). Else the
    call would wait the whole twenty seconds, and could be handed a job that nothing would start."""
    floor_sessions.hello(store, 'box', BOX)
    key = {'Authorization': f'Bearer {make_key(store, "machine", "box")}'}
    waiting = threading.Event()
    real_wait = store.wait

    def wait(*told: object) -> object:
        waiting.set()  # the call for work is open and waits
        return real_wait(*told)

    monkeypatch.setattr(store, 'wait', wait)
    came: dict[str, object] = {}

    def take() -> None:
        started = time.monotonic()
        answer = httpx.post(f'{address}/api/runner/take', json={}, headers=key, timeout=30)
        came['take'] = (answer.status_code, answer.text, time.monotonic() - started < 15)

    thread = threading.Thread(target=take)
    thread.start()
    until(waiting.is_set)
    answer = httpx.post(f'{address}/api/runner/over', json={}, headers=key, timeout=30)
    assert answer.status_code == 200
    thread.join(timeout=15)
    assert not thread.is_alive(), 'the open call for work did not give up'
    assert came == {'take': (200, '[]', True)}


@pytest.mark.parametrize('left', ['x', True, False, [1.0], {'at': 1}])
def test_a_stamp_that_is_no_time_is_refused_and_the_job_stays(hub: Hub, project: str, left: object) -> None:
    """A runner over leaves a job with the time of its take. Any other value is refused, and must never read
    as a job that was done: the job stays as it was (KAI-307)."""
    id = work(hub.store)
    (job,) = floor_jobs.take(hub.store, 'box')
    before = hub.store.one('SELECT state, taken FROM jobs WHERE id = ?', job['id'])
    one = shared.session(hub.store, id)['state']
    told = hub.web.post(
        f'/api/runner/jobs/{job["id"]}', json={'left': left}, headers=hub.key('machine', 'box')
    )
    assert told.status_code == 400, told.text
    assert hub.store.one('SELECT state, taken FROM jobs WHERE id = ?', job['id']) == before
    assert shared.session(hub.store, id)['state'] == one


# The front


@pytest.mark.parametrize(
    'host', [None, '', 'x.example.com:', 'x.example.com:99999', 'a b', '127.0.0.1@x.example.com', '[::1', '/']
)
def test_an_odd_name_is_not_the_hubs_own(address: str, host: str | None) -> None:
    port = int(address.rsplit(':', 1)[1])
    with socket.create_connection(('127.0.0.1', port), timeout=5) as line:
        head = '' if host is None else f'Host: {host}\r\n'
        line.sendall(f'GET /api/health HTTP/1.1\r\n{head}Connection: close\r\n\r\n'.encode())
        said = line.recv(200).decode()
    assert said.split()[1] in ('400', '404'), said


def test_the_service_stops_the_runner_first() -> None:
    unit = Path(__file__).parent.parent / 'deploy/kairos-runner.service'
    assert 'KillMode=mixed' in unit.read_text()


@pytest.mark.usefixtures('asked_before')
def test_a_turn_that_ends_does_not_end_a_session_whose_program_still_runs(store: Store, project: str) -> None:
    id = work(store)
    finish_all(store)
    key = floor_sessions.new_key(store, 'box', id)
    assert floor_sessions.heard(store, 'box', id, {'state': 'turn'}) == 'closing'
    assert shared.session(store, id)['state'] == 'working'
    assert who_has(store, key) is not None  # what it left running may still move its ticket
    assert tickets.get(store, 'thing', 'T-1')['session'] == id
    assert floor_sessions.heard(store, 'box', id, {'state': 'idle'}) == 'ended'
    assert who_has(store, key) is None


class Lingers:
    """A stand-in agent whose turn ends while something of it still runs, as with a test in the background."""

    def command(self, order: object) -> list[str]:
        program = (
            'import sys\n'
            'sys.stdin.readline(); print("turn", flush=True)\n'
            'sys.stdin.read(); print("late", flush=True)\n'
        )
        return [sys.executable, '-c', program]

    def environment(self, order: object) -> dict[str, str]:
        return {}

    def message(self, text: str, id: str) -> str:
        return text

    def beside(self, order: object) -> Callable[[], list[str]]:
        return list

    def read(self, line: str) -> Heard:
        if line.strip() == 'turn':
            return Heard(turn_over=True)
        return Heard(lines=[{'kind': 'said', 'text': line.strip()}])


def test_the_runner_says_a_session_is_over_only_when_its_program_is(tmp_path: Path) -> None:
    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return 'closing' if news.get('state') == 'turn' else ''

    order = Order('s', 'n', 'builder', 'text', tmp_path, tmp_path, 'http://127.0.0.1:9', 'k', {}, {})
    running = session_module.Running(Lingers(), order, tell)  # type: ignore[arg-type]
    running.say('Go')
    until(lambda: told and told[-1].get('state') == 'idle')
    states = [news.get('state') or news['lines'][0]['text'] for news in told]
    assert states == ['working', 'turn', 'late', 'idle']


class Moves(Lingers):
    """One that takes the second message along in its turn, and then only says where its app shows it."""

    def command(self, order: object) -> list[str]:
        program = (
            'import sys, time\n'
            'sys.stdin.readline(); sys.stdin.readline(); print("turn", flush=True)\n'
            'time.sleep(0.1); print("place", flush=True); sys.stdin.read()\n'
        )
        return [sys.executable, '-c', program]

    def read(self, line: str) -> Heard:
        if line.strip() == 'place':
            return Heard(address='https://app.example/s', seen_as='n')
        return super().read(line)


def test_a_stop_of_a_program_that_has_just_ended_is_no_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Mac says `not permitted`, where Linux says `no such process`, of a group whose programs have all
    ended and are not taken away yet. The stop then has nothing left to do: it does not fail."""
    order = Order('s', 'n', 'builder', 'text', tmp_path, tmp_path, 'http://127.0.0.1:9', 'k', {}, {})
    running = session_module.Running(Moves(), order, lambda _, news: '')  # type: ignore[arg-type]
    real = os.killpg

    def as_a_mac(group: int, how: int) -> None:
        real(group, how)
        raise PermissionError(1, 'Operation not permitted')

    monkeypatch.setattr(session_module.os, 'killpg', as_a_mac)
    running.stop()
    assert until(lambda: running.gone)


def test_a_new_address_is_not_a_next_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_module, 'NOTHING_FOLLOWS', 0.6)
    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return 'closing' if news.get('state') == 'turn' else ''

    order = Order('s', 'n', 'builder', 'text', tmp_path, tmp_path, 'http://127.0.0.1:9', 'k', {}, {})
    running = session_module.Running(Moves(), order, tell)  # type: ignore[arg-type]
    running.say('Go')
    running.say('And blue')
    try:
        until(lambda: any(news.get('state') == 'turn' for news in told))
        assert any(news.get('address') for news in told)
    finally:
        running.stop()


def test_why_a_session_is_over_is_kept_short_however_long_a_machine_makes_it(
    store: Store, project: str
) -> None:
    """One reason of 6 MB, sent with every session of the list, was too heavy for the page."""
    id = work(store)
    floor_sessions.end(store, id, 'failed', 'The folder differs: ' + 'x' * 1_000_000)
    kept = shared.session(store, id)['waiting']
    assert len(kept) == shared.WHY and kept.startswith('The folder differs: xxx') and shared.CUT in kept
    told = store.all("SELECT * FROM activity WHERE ticket = 'T-1' AND kind = 'trouble'")
    assert told and all(len(a['text']) < shared.WHY + 100 and len(a['words']) <= shared.WHY for a in told)
    step = work(store, 'T-3')
    floor_sessions.end(store, step, 'failed', 'z' * 100_000 + ' Then start again.')
    assert shared.session(store, step)['waiting'].endswith(' Then start again.')  # what to do is said last
    other = work(store, 'T-2')
    floor_sessions.end(store, other, 'failed', 'It ran out of time.')
    assert shared.session(store, other)['waiting'] == 'It ran out of time.'  # a short one is kept whole
