"""The orchestrator is spoken to, and its program or its runner dies at any moment. Nothing said is lost."""

import json
from pathlib import Path
from typing import Any

from conftest import until
from test_hearing import says
from test_orchestrator import BOX

from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.runner.agents import Heard, Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.session import Running
from kairos.store import Row, Store
from kairos.who import OWNER

# The runner


def running(tmp_path: Path, lines: list[str], answers: list[str], **more: Any) -> tuple[Running, list[Row]]:
    """One whose program prints these lines and then waits. `answers`: what the hub says, in turn."""
    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return answers.pop(0) if answers else 'idle'

    class Prints(ClaudeCode):
        def command(self, order: Order) -> list[str]:
            return ['sh', '-c', 'cat said; cat > /dev/null']

        def environment(self, order: Order) -> dict[str, str]:
            return {'PATH': '/usr/bin:/bin'}

        def clear(self, session: str) -> None: ...

    (tmp_path / 'said').write_text(''.join(f'{line}\n' for line in lines))
    order = Order('s', 'n', 'orchestrator', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, lead=True)
    return Running(Prints(), order, tell, **more), told


def assistant(text: str, **more: Any) -> str:
    return json.dumps(
        {'type': 'assistant', 'uuid': text, 'message': {'content': [{'type': 'text', 'text': text}]}, **more}
    )


def test_nothing_is_told_past_what_did_not_arrive(tmp_path: Path) -> None:
    one, told = running(tmp_path, [assistant('a'), assistant('b'), assistant('c')], ['', 'idle', 'idle'])
    until(lambda: len(told) == 3)
    one.stop()
    # Each line is told once here. What the hub did not get is kept by the runner's `tell`, and told again
    # with the next news, first: test_standing_news checks that.
    assert [[line['mark'] for line in news['lines']] for news in told[:3]] == [['a'], ['b'], ['c']]


def test_a_program_with_a_message_open_is_not_quiet(tmp_path: Path) -> None:
    one, _ = says(tmp_path, ['read+done', 'nothing'])
    assert one.quiet_since is None  # the second is still to be read
    one.stop()
    one, _ = says(tmp_path, ['read+done'])
    assert one.quiet_since
    one.stop()


def test_an_orchestrator_that_dies_says_what_it_gave_no_sign_of(tmp_path: Path) -> None:
    told: list[Row] = []

    class Dies(ClaudeCode):
        def command(self, order: Order) -> list[str]:
            return ['sh', '-c', 'read one; echo x; cat > /dev/null']

        def read(self, line: str) -> Heard:
            return Heard(turn_over=True)  # not read, and yet nothing more comes for it

        def clear(self, session: str) -> None: ...

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return 'idle'

    order = Order('s', 'n', 'orchestrator', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, lead=True)
    one = Running(Dies(), order, tell)
    assert one.say('Paint it', 'job-1')
    until(lambda: one.quiet_since)
    one.close()
    until(lambda: any('lost' in news for news in told))
    assert told[-1]['lost'] == ['job-1']


# The hub


def test_words_a_dead_program_gave_no_sign_of_go_along_marked(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    floor_orchestrator.talk(store, OWNER, project, 'Paint it')
    jobs = [job for job in floor_jobs.take(store, 'box') if 'Paint it' in job.get('prompt', '')]
    floor_jobs.finished(store, 'box', jobs[0]['id'])
    id = jobs[0]['session']
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    floor_sessions.heard(store, 'box', id, {'lost': [jobs[0]['id']]})
    floor_orchestrator.talk(store, OWNER, project, 'And then?')
    (job,) = (job for job in floor_jobs.take(store, 'box') if job['session'] == id)
    assert job['session'] == id and 'Maybe told before. The owner wrote to you:\nPaint it' in job['text']


def test_a_session_opened_by_hand_without_a_name_has_a_title(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    seen = {'id': 'h1', 'state': 'idle', 'repo': 'https://github.com/someone/thing.git'}
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [seen, {**seen, 'id': 'h2', 'name': 'Mine'}]})
    assert floor_sessions.one_session(store, OWNER, 'h1')['called'] == 'The owner'
    assert floor_sessions.one_session(store, OWNER, 'h2')['called'] == 'Mine'


def test_one_that_dies_with_a_message_open_is_over_and_the_next_one_hears_it(tmp_path: Path) -> None:
    """It answered the first one, and did nothing yet for the second."""
    told: list[Row] = []

    class Dies(ClaudeCode):
        def command(self, order: Order) -> list[str]:
            return ['sh', '-c', 'read a; echo did; read b; exit 1']

        def read(self, line: str) -> Heard:
            return Heard(turn_over=True, took=True)

        def clear(self, session: str) -> None: ...

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return 'idle'

    order = Order('s', 'n', 'orchestrator', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, lead=True)
    one = Running(Dies(), order, tell)
    one.say('A', 'job-a')
    until(lambda: one.quiet_since)
    one.say('B', 'job-b')
    until(lambda: told[-1].get('state') == 'failed')
    assert 'job-b' not in told[-1]['took']
