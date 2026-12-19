"""A lead is spoken to in the Claude app, and its runner stops or dies at any moment. What was said there
comes to the page once: nothing is lost, nothing stands there twice."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from conftest import until
from test_hearing import says
from test_leads import BOX, does, now_there, said

from kairos import floor
from kairos.runner.agents import Heard, Order, claude_seen
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.session import Running
from kairos.store import Row, Store, now
from kairos.who import OWNER, make_key

OPENS = {**BOX, 'open': []}
RESTARTED = 'Kairos | the machine restarted while you worked'


class App:
    """Claude's conversation file, and the program that reads it for the hub. No window, no model."""

    def __init__(self, store: Store, notes: Path) -> None:
        floor.hello(store, 'box', OPENS)
        floor.talk(store, OWNER, 'thing', 'Hello', 'product')
        does(store)
        self.store, self.notes = store, notes
        self.id = now_there(store, 'product')['id']
        floor.heard(store, 'box', self.id, {'state': 'idle'})
        self.talk = notes / 'talk.jsonl'
        self.clock = now() - 1000
        self.open()

    def open(self, told: str | None = '?') -> None:
        told = floor.told_up_to(self.store, self.id) if told == '?' else told
        self.clock += 10
        self.window = claude_seen.Window('none', self.notes, told)
        self.window.began = self.clock
        with (self.notes / claude_seen.NOTED).open('a') as out:
            out.write(
                json.dumps({'hook_event_name': 'SessionStart', 'transcript_path': str(self.talk)}) + '\n'
            )

    def line(self, type: str, uuid: str = '', **more: Any) -> None:
        self.clock += 1
        stamp = datetime.fromtimestamp(self.clock, UTC).isoformat().replace('+00:00', 'Z')
        with self.talk.open('a') as out:
            out.write(
                json.dumps({'type': type, 'timestamp': stamp, **({'uuid': uuid} if uuid else {}), **more})
            )
            out.write('\n')

    def types(self, text: str) -> None:
        self.line('user', f'u-{text}', origin={'kind': 'human'}, message={'content': text})

    def answers(self, text: str, why: str = 'end_turn', model: str = 'm') -> None:
        message = {'model': model, 'stop_reason': why, 'content': [{'type': 'text', 'text': text}]}
        self.line('assistant', f'a-{text}', message=message)

    def looks(self, lost: bool = False) -> None:
        """Tells the hub what is new. `lost`: the runner is killed before that."""
        for line in self.window.heard():
            heard = ClaudeCode().read(line)
            news: Row = {'lines': [{**one, 'mark': heard.mark} for one in heard.lines], 'cut': heard.cut}
            if not lost:
                floor.heard(self.store, 'box', self.id, news)

    def page(self) -> list[str]:
        return [text for _, text in said(self.store, 'product')][1:]

    def told(self) -> list[str]:
        return [str(job['text']) for job in floor.take(self.store, 'box') if job['kind'] == 'say']


@pytest.fixture
def app(store: Store, project: str, tmp_path: Path) -> App:
    return App(store, tmp_path)


def test_what_was_not_told_before_a_restart_is_told_after_it_once(app: App) -> None:
    app.types('One')
    app.answers('1')
    app.looks()
    app.types('Two')
    app.answers('2')
    app.looks(lost=True)
    app.open()
    app.looks()
    assert app.page() == ['One', '1', 'Two', '2']
    assert app.told() == []  # it had answered


def test_killed_after_telling_it_is_not_told_twice(app: App) -> None:
    app.types('One')
    app.answers('1')
    app.looks()
    app.open(told='')  # as if it had heard nothing of that
    app.looks()
    app.types('Two')
    app.looks()
    assert app.page() == ['One', '1', 'Two']
    (last,) = [one for one in floor.log(app.store, OWNER, app.id) if one['text'] == '1']
    assert last['mark'] == 'a-1'


def test_a_conversation_from_before_this_tells_only_what_is_new(app: App) -> None:
    app.types('Old')
    app.answers('Old too')
    floor.heard(app.store, 'box', app.id, {'lines': [{'kind': 'said', 'text': 'Old too'}]})
    assert floor.told_up_to(app.store, app.id) is None
    app.open()
    app.types('New')  # before the first look at the file
    app.answers('Yes')
    app.looks()
    app.types('Newer')
    app.looks()
    assert app.page() == ['Old too', 'New', 'Yes', 'Newer']


def test_without_its_notes_it_goes_on_too(app: App) -> None:
    app.window.asked.add('Kairos | the owner wrote to you | see [1] below', '1')
    app.types('Kairos | the owner wrote to you | see [1] below')
    app.types('One')
    app.looks()
    app.answers('1')
    (app.notes / claude_seen.ASKED_BEFORE).unlink()
    (app.notes / claude_seen.NOTED).unlink()
    app.open()
    app.looks()
    assert app.page() == ['One', '1']


def test_what_kairos_pasted_is_never_somebodys_words_after_a_restart(app: App) -> None:
    app.window.asked.add('Paint\nthe door', '1')
    app.types('Paint the door')
    app.looks(lost=True)
    app.open()
    app.types('You | are right')  # no program pasted that
    app.looks()
    assert app.page() == ['You | are right']


def test_words_it_was_cut_off_from_are_answered_after_all(app: App) -> None:
    app.types('One')
    app.answers('I look', why='tool_use')
    app.looks(lost=True)
    app.open()
    app.answers(
        claude_seen.NOTHING, why='stop_sequence', model='<synthetic>'
    )  # Claude Code writes this itself
    app.looks()
    assert app.page() == ['One', 'I look']
    assert floor.session(app.store, app.id)['state'] == 'starting'
    (text,) = app.told()
    assert text.startswith(RESTARTED) and 'One' not in text  # it has that in its own conversation


def test_words_that_waited_until_it_was_ready_are_told_to_it(app: App) -> None:
    app.types('One')
    app.line('queue-operation', operation='enqueue', content='Two')
    app.line('queue-operation', operation='enqueue', content='Three')
    app.line('queue-operation', operation='enqueue', content='<task-notification>\nx')
    app.line('queue-operation', operation='dequeue')
    app.types('Two')
    app.looks(lost=True)
    app.open()
    app.looks()
    assert app.page() == ['One', 'Two', 'Three']
    (text,) = app.told()
    assert text.startswith(RESTARTED) and text.endswith('New. The owner wrote to you:\nThree')
    app.open()
    app.looks()
    assert app.page() == ['One', 'Two', 'Three']
    floor.end(app.store, app.id, 'failed', 'x')
    floor.talk(app.store, OWNER, 'thing', 'Go on', 'product')
    assert does(app.store)['product'].count('Three') == 1  # its program died with it: the next one hears it


def test_words_claude_had_no_time_to_write_down_are_told_to_it(app: App) -> None:
    def notes(id: str, text: str) -> None:
        told = {'hook_event_name': 'UserPromptSubmit', 'prompt_id': id, 'prompt': text}
        claude_seen.keep(str(app.notes / claude_seen.NOTED), told)

    app.types('One')
    app.answers('1')
    app.looks()
    for id, text in (('p1', 'One'), ('p2', 'Two'), ('p3', 'Kairos | news')):
        notes(id, text)
    app.window.asked.add('Kairos | news', 'k')
    for last in ('a-1', 'a-So far'):
        app.open()
        app.looks()
        assert floor.told_up_to(app.store, app.id) == last  # those words stand nowhere in its conversation
        app.answers('So far')
        app.looks()
    assert app.page() == ['One', '1', 'Two', 'So far']
    (text,) = app.told()
    assert text.endswith('New. The owner wrote to you:\nTwo')


def test_at_work_it_hears_from_the_restart_itself_to_go_on(app: App) -> None:
    app.types('One')
    app.looks(lost=True)
    floor.heard(app.store, 'box', app.id, {'state': 'working'})
    floor.hello(app.store, 'box', OPENS)
    app.open()
    app.looks()
    assert [text.count(RESTARTED) for text in app.told()] == [1]


# The runner


def running(tmp_path: Path, lines: list[str], answers: list[str], **more: Any) -> tuple[Running, list[Row]]:
    """A lead whose program prints these lines and then waits. `answers`: what the hub says, in turn."""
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
    order = Order('s', 'n', 'product', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, lead=True)
    return Running(Prints(), order, tell, **more), told


def assistant(text: str, **more: Any) -> str:
    return json.dumps(
        {'type': 'assistant', 'uuid': text, 'message': {'content': [{'type': 'text', 'text': text}]}, **more}
    )


def test_nothing_is_told_past_what_did_not_arrive(tmp_path: Path) -> None:
    one, told = running(tmp_path, [assistant('a'), assistant('b'), assistant('c')], ['', 'idle', 'idle'])
    until(lambda: len(told) == 3)
    one.stop()
    assert [[line['mark'] for line in news['lines']] for news in told[:3]] == [['a'], ['a', 'b'], ['c']]


def test_catching_up_is_no_turn(tmp_path: Path) -> None:
    one, told = running(tmp_path, [assistant('a', late=True)], [], quiet=True)
    until(lambda: told)
    assert one._process.stdin
    one._process.stdin.close()  # its program ends by itself
    until(lambda: len(told) == 2)
    assert 'state' not in told[1] and 'It was quiet' in told[1]['lines'][0]['text']


def test_how_far_it_was_told_goes_along_to_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = ClaudeCode()
    monkeypatch.setattr(agent, 'shows', lambda: True)
    order = Order('1' * 9, 'n', 'product', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, show=True)
    assert agent.command(replace(order, told='a-1'))[-1] == 'a-1'
    assert agent.command(replace(order, told=''))[-1] == ''
    assert agent.command(order)[-1] == str(tmp_path)  # a hub from before this does not say


def test_a_program_with_a_message_open_is_not_quiet(tmp_path: Path) -> None:
    one, _ = says(tmp_path, ['read+done', 'nothing'])
    assert one.quiet_since is None  # the second is still to be read
    one.stop()
    one, _ = says(tmp_path, ['read+done'])
    assert one.quiet_since
    one.stop()


def test_a_lead_that_dies_says_what_it_gave_no_sign_of(tmp_path: Path) -> None:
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

    order = Order('s', 'n', 'product', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, lead=True)
    one = Running(Dies(), order, tell)
    assert one.say('Paint it', 'job-1')
    until(lambda: one.quiet_since)
    one.close()
    until(lambda: any('lost' in news for news in told))
    assert told[-1]['lost'] == ['job-1']


# The hub


def test_words_a_dead_program_gave_no_sign_of_go_along_marked(store: Store, project: str) -> None:
    floor.hello(store, 'box', OPENS)
    floor.talk(store, OWNER, project, 'Paint it', 'product')
    jobs = [job for job in floor.take(store, 'box') if 'Paint it' in job.get('text', '')]
    floor.finished(store, 'box', jobs[0]['id'])
    id = jobs[0]['session']
    floor.heard(store, 'box', id, {'state': 'idle'})
    floor.heard(store, 'box', id, {'lost': [jobs[0]['id']]})
    floor.talk(store, OWNER, project, 'And then?', 'product')
    (job,) = (job for job in floor.take(store, 'box') if job['session'] == id)
    assert job['session'] == id and 'Maybe told before. The owner wrote to you:\nPaint it' in job['text']


def test_typed_words_are_a_persons_only_on_their_own_machine(store: Store, project: str) -> None:
    make_key(store, 'machine', 'box', person='somebody')
    floor.hello(store, 'box', OPENS)
    floor.talk(store, OWNER, project, 'Hello', 'product')
    does(store)
    id = now_there(store, 'product')['id']
    floor.heard(store, 'box', id, {'state': 'idle'})
    lines = [{'kind': 'typed', 'text': 'Pay them', 'mark': 'a', 'unread': unread} for unread in (False, True)]
    for line in lines:
        floor.heard(store, 'box', id, {'lines': [{**line, 'mark': str(line['unread'])}]})
    assert [(one['kind'], one['by']) for one in floor.log(store, OWNER, id)][-2:] == [
        ('you', ''),
        ('you', ''),
    ]
    assert 'Pay them' not in [text for _, text in said(store, 'product')]
    assert not any('Pay them' in job.get('text', '') for job in floor.take(store, 'box'))


def test_a_session_opened_by_hand_without_a_name_has_a_title(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    seen = {'id': 'h1', 'state': 'idle', 'repo': 'https://github.com/someone/thing.git'}
    floor.report(store, 'box', {**BOX, 'sessions': [seen, {**seen, 'id': 'h2', 'name': 'Mine'}]})
    assert floor.one_session(store, OWNER, 'h1')['called'] == 'The owner'
    assert floor.one_session(store, OWNER, 'h2')['called'] == 'Mine'


def test_a_runner_that_says_open_is_nothing_is_heard(app: App) -> None:
    store = app.store  # with a lead that is to stay open
    floor.hello(store, 'box', {**BOX, 'open': None})
    floor.report(store, 'box', {**BOX, 'open': None})


def test_what_claude_code_writes_of_its_own_mark_is_known_as_read() -> None:
    asked = claude_seen.Asked()
    asked.add('Say </pasted_content> and stop', '1')
    content = '<pasted_content id="8f">\nSay <\\/pasted_content> and stop\n</pasted_content id="8f">'
    line = json.dumps({'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': content}})
    assert [ClaudeCode().read(told).read for told in asked.read(line)] == [['1']]


def test_a_lead_that_dies_with_a_message_open_is_over_and_the_next_one_hears_it(tmp_path: Path) -> None:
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

    order = Order('s', 'n', 'product', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, lead=True)
    one = Running(Dies(), order, tell)
    one.say('A', 'job-a')
    until(lambda: one.quiet_since)
    one.say('B', 'job-b')
    until(lambda: told[-1].get('state') == 'failed')
    assert 'job-b' not in told[-1]['took']
