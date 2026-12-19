"""The rules around a challenger, each with a test that fails without it. It changes nothing, not even a
comment. It is started by an architect on a document, and by nobody on a ticket or a schedule. The words it
gives reach its architect's conversation once, also when that architect may not be woken now; all of its
words do. It reads only inside its folder, which a hook holds before any permission is asked.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_challenge import DOCUMENT, FINDINGS, QUESTION, as_session, finish, lead_session
from test_leads import BOX, does

from kairos import docs, floor, schedule, tickets
from kairos.errors import Refused
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import CHALLENGER_TOOLS, READ_ONLY, ClaudeCode
from kairos.runner.confine import allowed
from kairos.store import Store
from kairos.who import OWNER, make_key, who_has


@pytest.fixture
def leads(store: Store, project: str) -> str:
    """As in test_challenge: a box, and the document the challenger is asked to look at."""
    floor.hello(store, 'box', BOX)
    docs.save(store, OWNER, project, DOCUMENT, 'We store the sessions in one table.')
    return project


def challenger_of(store: Store, architect: str) -> str:
    """The session of a challenge the architect asked for, and nothing else started."""
    return floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)['id']


# A challenger changes nothing


def test_a_challenger_cannot_comment_on_a_ticket(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    tickets.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    id = challenger_of(store, architect)
    who = who_has(store, make_key(store, 'agent', 'challenger', 'thing', session=id))
    assert who is not None and who.reads_only
    with pytest.raises(Refused, match='reads and changes nothing'):
        tickets.comment(store, who, 'thing', 'T-1', 'A note from the challenger')


# Only an architect starts it, and only on a document


def test_a_challenger_is_never_started_on_a_ticket(store: Store, leads: str) -> None:
    tickets.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    with pytest.raises(Refused):
        floor.start(store, OWNER, 'thing', 'T-1', role='challenger')
    assert store.one("SELECT 1 FROM sessions WHERE role = 'challenger'") is None


def test_a_challenger_is_never_on_a_schedule(store: Store, leads: str) -> None:
    with pytest.raises(Refused, match='not on a schedule'):
        schedule.add(store, OWNER, 'thing', {'name': 'Look', 'role': 'challenger'})


def test_a_builder_is_refused_a_challenge(store: Store, leads: str) -> None:
    floor._add_session(store, OWNER, 'builder-1', 'thing', 'box', 'builder', 'builder', '')
    with pytest.raises(Refused, match='Only a lead asks'):
        floor.challenge(store, as_session('builder-1'), 'thing', DOCUMENT, QUESTION)


# The words of a challenger reach its architect


def test_findings_wait_for_an_architect_that_may_not_be_woken_and_are_told_once(
    store: Store, leads: str
) -> None:
    architect = lead_session(store, 'architect')
    floor.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 95}]})  # nearly used up
    id = challenger_of(store, architect)
    does(store)
    floor.end(store, architect, 'ended')  # the architect is not at work
    finish(store, id, FINDINGS)
    talk = floor.Talk('thing', 'architect')
    words = [m['text'] for m in floor.thread(store, OWNER, 'thing', 'architect') if m['who'] == 'challenger']
    assert words == [FINDINGS]  # in the conversation, once, where the owner reads it
    assert floor.lead_now(store, talk) is None  # and no architect woken on a plan nearly used up
    assert store.one('SELECT told FROM findings')['told'] is None
    floor.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 10}]})
    floor.wake(store)
    assert floor.lead_now(store, talk) is not None
    told = store.one('SELECT told, woke FROM findings')
    assert told['told'] is not None and told['woke'] == 1
    floor.wake(store)
    assert store.one('SELECT told FROM findings')['told'] == told['told']  # once


def test_all_that_a_challenger_says_reaches_its_architect(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    id = challenger_of(store, architect)
    does(store)
    floor.heard(
        store,
        'box',
        id,
        {
            'lines': [
                {'kind': 'said', 'text': 'First finding.'},
                {'kind': 'said', 'text': 'Second finding.'},
            ],
            'state': 'idle',
            'took': [],
        },
    )
    floor.end(store, id, 'ended')
    words = [m['text'] for m in floor.thread(store, OWNER, 'thing', 'architect') if m['who'] == 'challenger']
    assert len(words) == 1, words
    assert 'First finding.' in words[0] and 'Second finding.' in words[0]


def test_a_challenger_that_ends_without_findings_tells_its_architect_once(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    id = challenger_of(store, architect)
    does(store)
    floor.end(store, id, 'failed', 'the program stopped')
    words = [m['text'] for m in floor.thread(store, OWNER, 'thing', 'architect') if m['who'] == 'challenger']
    assert len(words) == 1 and 'the program stopped' in words[0]


# What a challenger may read: its folder only, held before any permission is asked


def test_a_challenger_gets_the_read_tools_only_and_the_hook_that_holds_its_folder(tmp_path: Path) -> None:
    folder, notes = tmp_path / 'work', tmp_path / 'notes'
    folder.mkdir()
    notes.mkdir()
    order = Order(
        session='s1', name='Challenger', role='challenger', role_text='Read.', folder=folder, notes=notes,
        hub='http://127.0.0.1:9', key='k', headers={}, environment={}, reads_only=True,
    )  # fmt: skip
    command = ClaudeCode().command(order)
    assert command[command.index('--tools') + 1] == CHALLENGER_TOOLS == 'Read,Glob,Grep'
    settings = json.loads(command[command.index('--settings') + 1])
    (hook,) = settings['hooks']['PreToolUse']
    assert hook['matcher'] == 'Read|Glob|Grep'
    assert (
        str(folder) in hook['hooks'][0]['command'] and 'kairos.runner.confine' in hook['hooks'][0]['command']
    )
    lead = Order(**{**order.__dict__, 'role': 'architect', 'lead': True, 'reads_only': False})
    lead_command = ClaudeCode().command(lead)
    assert lead_command[lead_command.index('--tools') + 1] == READ_ONLY
    assert 'PreToolUse' not in json.loads(lead_command[lead_command.index('--settings') + 1])['hooks']


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A challenger's folder, with a file inside, a file outside, and a link inside that points outside."""
    work, outside = tmp_path / 'work', tmp_path / 'outside'
    work.mkdir()
    outside.mkdir()
    (work / 'inside.txt').write_text('inside')
    (outside / 'secret.txt').write_text('outside')
    (work / 'link').symlink_to(outside / 'secret.txt')
    return work


def test_the_hook_lets_a_challenger_read_its_folder(folder: Path) -> None:
    assert allowed(folder, {'tool_name': 'Read', 'tool_input': {'file_path': str(folder / 'inside.txt')}})
    assert allowed(folder, {'tool_name': 'Read', 'tool_input': {'file_path': 'inside.txt'}})
    assert allowed(folder, {'tool_name': 'Glob', 'tool_input': {'pattern': '*', 'path': str(folder)}})
    assert allowed(folder, {'tool_name': 'Grep', 'tool_input': {'pattern': 'x'}})  # no path: the folder


def test_the_hook_refuses_what_is_outside_the_folder(folder: Path) -> None:
    outside = folder.parent / 'outside' / 'secret.txt'
    refused = [
        {'tool_name': 'Read', 'tool_input': {'file_path': str(outside)}},
        {'tool_name': 'Read', 'tool_input': {'file_path': f'{folder}/../outside/secret.txt'}},  # a `..`
        {'tool_name': 'Read', 'tool_input': {'file_path': str(folder / 'link')}},  # a link out
        {'tool_name': 'Read', 'tool_input': {}},  # nothing named: refused
        {'tool_name': 'Glob', 'tool_input': {'pattern': '*', 'path': str(outside.parent)}},
        {'tool_name': 'Glob', 'tool_input': {'pattern': '../outside/*'}},  # a pattern that climbs out
        {'tool_name': 'Grep', 'tool_input': {'pattern': 'x', 'path': str(folder.parent)}},
        {'tool_name': 'WebFetch', 'tool_input': {'url': 'https://example.com'}},  # not a read at all
    ]
    assert not any(allowed(folder, told) for told in refused)


def test_the_hook_refuses_what_it_cannot_read(folder: Path) -> None:
    done = subprocess.run(
        [sys.executable, '-I', '-m', 'kairos.runner.confine', str(folder)],
        input='this is not json', capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert 'deny' in done.stdout and 'reads only in its own folder' in done.stdout
