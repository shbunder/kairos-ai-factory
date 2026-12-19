"""Leads in the agent's own app: their names, that they stay open there, and that they come back."""

import json
import os
import signal
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import Floor, until
from test_leads import BOX, does, now_there, said

from kairos import crew, floor, projects, tickets
from kairos.runner import machine, run
from kairos.runner.agents import Order, claude_seen
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.store import Row, Store, now
from kairos.who import OWNER


@pytest.fixture(autouse=True)
def there_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """No lead is opened before it was spoken to: that is in test_first_leads.py."""
    monkeypatch.setattr(floor, '_first_leads', lambda *_: None)


OPENS = {**BOX, 'open': []}  # a runner that knows leads that stay open, and has none open


def change(store: Store, id: str, **fields: object) -> None:
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, **fields} if one['id'] == id else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})


def quiet(store: Store, *leads: str) -> list[str]:
    """Each was spoken with, in this order, and its turn is over."""
    ids = []
    for lead in leads:
        floor.talk(store, OWNER, 'thing', 'Hello', lead)
        does(store)
        id = now_there(store, lead)['id']
        floor.heard(store, 'box', id, {'state': 'idle'})
        ids.append(id)
    return ids


def opened(store: Store) -> list[str]:
    """Which sessions the machine is to open without words; it does."""
    jobs = [job for job in floor.take(store, 'box') if job['kind'] == 'open']
    for job in jobs:
        floor.finished(store, 'box', job['id'])
    return [job['session'] for job in jobs]


# Names


def test_a_session_is_called_by_the_names_in_the_settings(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    projects.update(store, OWNER, project, name='The Thing')
    change(store, 'orchestrator', name='Chief')
    tickets.add(store, OWNER, project, 'Paint', key='T-1')
    id = floor.start(store, OWNER, project, 'T-1')['id']
    floor.talk(store, OWNER, project, 'Hello')
    names = {job['role']: job['called'] for job in floor.take(store, 'box')}
    assert names == {'orchestrator': 'The Thing - Chief', 'builder': 'The Thing - Builder - T-1'}
    assert floor.one_session(store, OWNER, id)['called'] == 'The Thing - Builder - T-1'
    change(store, 'orchestrator', name='Boss')
    floor.hello(store, 'box', BOX)  # it starts again
    assert 'The Thing - Boss' in [job['called'] for job in floor.take(store, 'box') if 'called' in job]


def test_a_name_is_never_taken_for_an_option(tmp_path: Path) -> None:
    name = '--dangerously-skip-permissions\n - X'
    order = Order('1' * 9, name, 'builder', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {})
    command = ClaudeCode().command(order)
    assert command[command.index('--name') + 1] == 'dangerously-skip-permissions - X'
    command = ClaudeCode().command(replace(order, name=' -- '))
    assert command[command.index('--name') + 1] == 'builder'


def test_leads_show_in_the_app_unless_switched_off_and_workers_do_not(store: Store, project: str) -> None:
    def shown() -> set[str]:
        return {one['id'] for one in crew.agents(projects.get(store, project)['settings']) if one['shown']}

    assert shown() == {'orchestrator', 'product', 'design', 'architect'}
    change(store, 'design', shown=False)
    change(store, 'builder', shown=True)
    assert shown() == {'orchestrator', 'product', 'architect', 'builder'}


def test_a_lead_starts_in_its_colour_and_a_worker_without(tmp_path: Path, monkeypatch) -> None:
    agent = ClaudeCode()
    monkeypatch.setattr(agent, 'shows', lambda: True)

    def start(**more: object) -> str:
        told = {'role': 'product', 'lead': True, 'show': True, 'colour': 'orange', **more}
        role = str(told.pop('role'))
        agent.command(Order('1' * 9, 'n', role, 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, **told))  # type: ignore[arg-type]
        return (tmp_path / 'start.sh').read_text()

    assert start().endswith(" -- '/color orange'\n")
    for other in ({'lead': False}, {'colour': ''}, {'colour': "pink'; rm"}):
        assert '/color' not in start(**other)


# What is typed in the app


def line(text: str, **more: object) -> str:
    return json.dumps({'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': text}, **more})


def typed(asked: claude_seen.Asked, one: str) -> list[str]:
    return [part['text'] for told in asked.read(one) for part in ClaudeCode().read(told).lines]


def test_what_a_person_typed_in_the_app_is_told_and_what_we_pasted_is_not() -> None:
    asked = claude_seen.Asked()
    ours = 'Kairos | the owner wrote to you\n\nPaint it'
    asked.add(ours, '1')
    pasted = line(f'\n\n<pasted_content id="8f52">\n{ours}\n</pasted_content id="8f52">\n')
    assert [ClaudeCode().read(told).read for told in asked.read(pasted)] == [['1']]  # known as ours, and read
    assert asked.waits == []
    assert typed(asked, pasted) == []  # nor the second time
    assert typed(asked, line('Make it blue.\n\nAnd round.')) == ['Make it blue.\n\nAnd round.']
    queued = {'type': 'queued_command', 'prompt': 'At work', 'origin': {'kind': 'human'}}
    assert typed(asked, json.dumps({'type': 'attachment', 'attachment': queued})) == ['At work']


def test_what_no_person_typed_is_not_told_as_theirs() -> None:
    asked = claude_seen.Asked()
    asked.add('Paint the door', '1')  # for a worker our words bear no mark
    for other in (
        line('Two at once: Paint the door'),
        line('A task ended', origin={'kind': 'task-notification'}),
        line('<command-name>/color</command-name>', origin=None),
        line('A part', isSidechain=True),
        line('A note', isMeta=True),
        line('Member "bob" | wrote'),
        line(' '),
    ):
        assert typed(asked, other) == []


def test_what_is_typed_in_the_app_stands_on_the_page(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    (id,) = quiet(store, 'product')
    lines = [{'kind': 'typed', 'text': 'From my phone'}, {'kind': 'said', 'text': 'Heard'}]
    floor.heard(store, 'box', id, {'lines': lines})
    assert said(store, 'product')[-2:] == [('you', 'From my phone'), ('product', 'Heard')]
    assert [(one['kind'], one['by'], one['text']) for one in floor.log(store, OWNER, id)][-2:] == [
        ('you', OWNER.name, 'From my phone'),
        ('said', '', 'Heard'),
    ]
    floor.end(store, id, 'ended')
    floor.talk(store, OWNER, project, 'Go on', 'product')
    told = does(store)['product']
    assert 'From my phone' in told.partition("=== The owner's own words")[2]  # a fresh one knows whose it was


# What the hub says


def test_leads_that_were_open_come_back_the_last_used_first(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    product, design, _, architect = quiet(store, 'product', 'design', 'orchestrator', 'architect')
    change(store, 'orchestrator', shown=False)
    floor.stop(store, OWNER, architect)
    floor.hello(store, 'box', OPENS)
    assert floor.staying(store, 'box') == [design, product]
    assert opened(store) == [design, product]
    assert floor.session(store, design)['state'] == 'idle'  # nobody said anything to it
    floor.report(store, 'box', {**BOX, 'open': []})
    assert opened(store) == []  # not again and again


def test_a_lead_that_was_put_away_is_opened_again_later(store: Store, project: str) -> None:
    floor.hello(store, 'box', OPENS)
    (id,) = quiet(store, 'product')
    floor.report(store, 'box', {**BOX, 'open': [id]})
    assert opened(store) == []
    floor.report(store, 'box', OPENS)
    floor.report(store, 'box', OPENS)
    assert opened(store) == [id]
    with store.change():
        store.run("UPDATE jobs SET created = ? WHERE kind = 'open'", now() - floor.REOPEN - 1)
    floor.report(store, 'box', OPENS)
    change(store, 'product', shown=False)  # before its machine takes the job
    assert opened(store) == []


@pytest.mark.parametrize('told', [BOX, {**OPENS, 'hides': True}, {**OPENS, 'shows': False}])
def test_where_no_lead_can_stay_open_none_is_opened(store: Store, project: str, told: Row) -> None:
    floor.hello(store, 'box', BOX)
    quiet(store, 'product')
    floor.hello(store, 'box', told)
    floor.report(store, 'box', told)
    assert opened(store) == []


def test_one_that_gets_words_is_opened_by_those(store: Store, project: str) -> None:
    floor.hello(store, 'box', OPENS)
    (id,) = quiet(store, 'product')
    floor.talk(store, OWNER, project, 'Are you there?', 'product')  # while its machine is off
    floor.hello(store, 'box', OPENS)
    assert [(job['kind'], job['session']) for job in floor.take(store, 'box')] == [('say', id)]


def test_what_is_said_to_a_lead_whose_machine_is_off_is_kept(store: Store, project: str) -> None:
    floor.hello(store, 'box', OPENS)
    (id,) = quiet(store, 'product')
    with store.change():
        store.run('UPDATE machines SET seen = ?', now() - 3600)
    floor.talk(store, OWNER, project, 'For later', 'product')
    assert now_there(store, 'product')['id'] == id
    floor.hello(store, 'box', OPENS)
    (job,) = floor.take(store, 'box')
    assert (job['kind'], job['session']) == ('say', id) and 'For later' in job['text']


def test_open_leads_take_no_place(store: Store, project: str) -> None:
    floor.hello(store, 'box', {**OPENS, 'room': 1})
    ids = quiet(store, 'product', 'design', 'architect', 'orchestrator')
    floor.report(store, 'box', {**BOX, 'room': 1, 'open': ids})
    tickets.add(store, OWNER, project, 'Paint', key='T-1')
    assert floor.start(store, OWNER, project, 'T-1')['machine'] == 'box'


# What the runner does, with a program in Claude's place


@pytest.fixture
def shows(monkeypatch: pytest.MonkeyPatch) -> None:
    """As on a machine with tmux, but no real window is opened."""
    command = ClaudeCode.command
    monkeypatch.setattr(ClaudeCode, 'shows', lambda _: True)
    monkeypatch.setattr(ClaudeCode, 'command', lambda self, order: command(self, replace(order, show=False)))
    monkeypatch.setattr(run, 'COMES_UP', 0.1)
    monkeypatch.setattr(machine, 'free', lambda: 0.9)


def lead(it: Floor, name: str = 'product') -> str:
    floor.talk(it.store, OWNER, 'thing', 'Hello', name)
    id = until(lambda: floor.lead_now(it.store, floor.Talk('thing', name)))['id']
    until(lambda: it.session(id)['said'].endswith('Hello') and it.session(id)['state'] == 'idle')
    until(lambda: it.runner.running[id].quiet_since)
    return id


def is_open(it: Floor, id: str) -> bool:
    return (one := it.runner.running.get(id)) is not None and one.alive


def test_a_quiet_lead_stays_open_and_others_do_not(
    go: Callable[..., Floor], shows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go(show=True)
    stays, hidden = lead(it), lead(it, 'design')
    change(it.store, 'design', shown=False)  # while it is open
    monkeypatch.setattr(run, 'ASLEEP', 0.0)
    it.runner.report()
    it.runner._let_sleep()
    assert is_open(it, stays) and not is_open(it, hidden)
    assert floor.machines(it.store)[0]['report']['bears'] >= 1


def test_a_machine_short_of_memory_puts_away_the_longest_quiet_and_it_wakes(
    go: Callable[..., Floor], shows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go(show=True)
    first, second = lead(it), lead(it, 'design')
    it.runner.report()
    monkeypatch.setattr(machine, 'free', lambda: 0.05)
    it.runner._let_sleep()
    assert is_open(it, first) and is_open(it, second)  # it was spoken with just now
    monkeypatch.setattr(run, 'ASLEEP', 0.0)
    it.runner._let_sleep()
    assert not is_open(it, first) and is_open(it, second)
    it.runner.report()  # the hub asks for it again, and the machine has no memory for it
    until(lambda: it.store.one("SELECT 1 FROM jobs WHERE kind = 'open' AND state = 'done'"))
    assert not is_open(it, first) and it.session(first)['state'] == 'idle'
    floor.talk(it.store, OWNER, 'thing', 'Wake up', 'product')
    until(lambda: it.session(first)['said'].endswith('Wake up'))
    assert it.session(first)['id'] == first and '--resume' in it.started()[-1]['args']


def test_a_machine_opens_no_more_than_it_bears(
    go: Callable[..., Floor], shows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go(show=True)
    monkeypatch.setattr(machine, 'memory', lambda: 3000)  # room for two
    ids = [lead(it, name) for name in ('product', 'design', 'architect')]
    it.runner.report()
    monkeypatch.setattr(run, 'ASLEEP', 0.0)
    for _ in range(3):
        it.runner._let_sleep()
    assert [is_open(it, id) for id in ids] == [False, True, True]


def test_after_a_restart_each_lead_comes_back_once(
    go: Callable[..., Floor], shows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The runner that stops still asks for work, and may take a job that it then does not do.
    monkeypatch.setattr(floor, 'AGAIN', 0.5)
    it = go(show=True)
    ids = [lead(it), lead(it, 'design')]
    it.runner.over.set()
    until(lambda: not any(is_open(it, id) for id in ids))
    change(it.store, 'design', name='Looks')
    again = go(show=True)
    until(lambda: it.store.tell('', 'jobs') or all(is_open(again, id) for id in ids))
    back = until(lambda: len(it.started()) == 4 and it.started()[2:])
    assert sorted(args[args.index('--resume') + 1] for args in (one['args'] for one in back)) == sorted(ids)
    names = {args[args.index('--name') + 1] for args in (one['args'] for one in back)}
    assert names == {'Thing - Product', 'Thing - Looks'}
    assert [it.session(id)['state'] for id in ids] == ['idle', 'idle']
    floor.talk(it.store, OWNER, 'thing', 'Still there?', 'product')
    until(lambda: it.session(ids[0])['said'].endswith('Still there?'))
    assert len(it.started()) == 4  # the one that came back heard it


def test_a_quiet_lead_whose_program_ends_is_not_over(go: Callable[..., Floor], shows: None) -> None:
    it = go(show=True)
    id = lead(it)
    os.killpg(it.runner.running[id]._process.pid, signal.SIGKILL)
    until(lambda: any('It was quiet' in line for line in it.lines(id)))
    assert it.session(id)['state'] == 'idle'
    it.runner.report()
    until(lambda: is_open(it, id) and len(it.started()) == 2)
    assert json.dumps(it.started()[1]['args']).count('--resume') == 1
