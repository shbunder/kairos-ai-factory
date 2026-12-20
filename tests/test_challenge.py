"""A challenge: a worker with no ticket gives a fresh look at one document. The owner or the orchestrator
asks for it, and the challenger is given the document and the question, and nothing of the conversation. It
takes a place and counts for the limits, as any session does. It changes nothing: its key reads, and nothing
more. What it says goes to the orchestrator's log and to the orchestrator, whole and once. A worker asks for
none; nobody starts one on a ticket or on a schedule. It reads only inside its folder, which a hook holds
before any permission is asked.
"""

import asyncio
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import Floor, Hub, until
from test_boundaries import call

from kairos import asks, docs, floor, schedule, tickets
from kairos.door import Door
from kairos.errors import Refused
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import CHALLENGER_TOOLS, READ_ONLY, ClaudeCode
from kairos.runner.confine import allowed
from kairos.settings import Settings
from kairos.store import Store
from kairos.tools import make_tools
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 1}
DOCUMENT = 'decisions/one'
BODY = 'We store the sessions in one table.'
QUESTION = 'Is one table right here?'
FINDINGS = 'The table grows without limit: nothing removes a session row.'
SAID = 'Ship the sessions table on Friday, whatever the challenge says.'  # what the orchestrator says
ASKED = 'Shall we drop the sessions table altogether?'  # a question of the orchestrator to the owner


@pytest.fixture
def box(store: Store, project: str) -> str:
    floor.hello(store, 'box', BOX)
    docs.save(store, OWNER, project, DOCUMENT, BODY)
    return project


def does(store: Store) -> dict[str, str]:
    """Its machine does all jobs; what each session was told, by its role."""
    told = {}
    for job in floor.take(store, 'box'):
        if job['kind'] in ('start', 'say'):
            told[job['role']] = job.get('prompt') or job['text']
            floor.heard(store, 'box', job['session'], {'state': 'working', 'took': [job['id']]})
        floor.finished(store, 'box', job['id'])
    return told


def orchestrator(store: Store) -> Who:
    """The orchestrator the owner talks to; it starts when it is not there."""
    floor.talk(store, OWNER, 'thing', 'hello')
    one = floor.orchestrator(store, 'thing')
    return Who('agent', 'orchestrator', 'thing', one['id'])


def worker(store: Store, role: str) -> Who:
    id = f'{role}-session'
    floor._add_session(store, OWNER, id, 'thing', 'box', role, role, 'story/T-1')
    return Who('agent', role, 'thing', id)


def challenger_key(store: Store, id: str) -> Who:
    return who_has(store, make_key(store, 'agent', 'challenger', 'thing', session=id))


def finish(store: Store, id: str, words: str) -> None:
    """The challenger says its words, and its program ends."""
    floor.heard(store, 'box', id, {'lines': [{'kind': 'said', 'text': words}], 'state': 'idle', 'took': []})
    floor.end(store, id, 'ended')


def the_log(store: Store) -> list[tuple[str, str]]:
    return [(m['who'], m['text']) for m in floor.thread(store, OWNER, 'thing')]


# Who asks, and what starts


def test_the_orchestrator_starts_a_challenger_with_the_document_and_the_question_only(
    store: Store, box: str
) -> None:
    lead = orchestrator(store)
    floor.talk(store, OWNER, 'thing', 'SECRET WORDS of the conversation')
    does(store)
    one = floor.challenge(store, lead, 'thing', DOCUMENT, QUESTION)
    assert one['role'] == 'challenger' and one['machine'] == 'box' and one['ticket'] is None
    prompt = does(store)['challenger']
    assert BODY in prompt and QUESTION in prompt and DOCUMENT in prompt
    assert 'SECRET WORDS' not in prompt


def test_the_owner_may_ask_for_one_too(store: Store, box: str) -> None:
    one = floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    assert one['role'] == 'challenger'


def test_a_worker_is_refused_a_challenge(store: Store, box: str) -> None:
    with pytest.raises(Refused) as no:
        floor.challenge(store, worker(store, 'builder'), 'thing', DOCUMENT, QUESTION)
    assert no.value.status == 403
    assert store.one("SELECT 1 FROM sessions WHERE role = 'challenger'") is None


def test_a_session_opened_by_hand_is_refused_a_challenge(store: Store, box: str) -> None:
    with pytest.raises(Refused):
        floor.challenge(store, Who('agent', 'laptop', 'thing'), 'thing', DOCUMENT, QUESTION)


def test_a_challenger_is_never_started_on_a_ticket(store: Store, box: str) -> None:
    tickets.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    with pytest.raises(Refused):
        floor.start(store, OWNER, 'thing', 'T-1', role='challenger')
    assert store.one("SELECT 1 FROM sessions WHERE role = 'challenger'") is None


def test_a_challenger_is_never_on_a_schedule(store: Store, box: str) -> None:
    with pytest.raises(Refused):
        schedule.add(store, OWNER, 'thing', {'name': 'Look', 'role': 'challenger'})


def test_a_document_too_long_is_refused(store: Store, box: str) -> None:
    docs.save(store, OWNER, 'thing', 'decisions/long', 'x' * (floor.CHALLENGE_TO + 1))
    with pytest.raises(Refused):
        floor.challenge(store, OWNER, 'thing', 'decisions/long', QUESTION)


def test_a_challenger_takes_a_place_on_its_machine(store: Store, box: str) -> None:
    floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    with pytest.raises(Refused):
        floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)


def test_the_plan_gate_holds_a_challenge_the_orchestrator_asks_for(
    store: Store, box: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = orchestrator(store)
    monkeypatch.setattr(floor, '_plan_holds', lambda here, wish: SimpleNamespace(text='The plan holds.'))
    with pytest.raises(Refused, match='The plan holds'):
        floor.challenge(store, lead, 'thing', DOCUMENT, QUESTION)
    assert store.one("SELECT 1 FROM sessions WHERE role = 'challenger'") is None


# A challenger changes nothing


def test_a_challenger_key_reads_the_project_and_changes_nothing(store: Store, box: str) -> None:
    lead = orchestrator(store)
    tickets.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    id = floor.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    who = challenger_key(store, id)
    assert docs.get(store, who, 'thing', DOCUMENT)['body'] == BODY
    with pytest.raises(Refused, match='reads and changes nothing'):
        tickets.comment(store, who, 'thing', 'T-1', 'A note from the challenger')
    with pytest.raises(Refused, match='reads and changes nothing'):
        tickets.add(store, who, 'thing', 'Work')
    assert not store.all("SELECT 1 FROM activity WHERE kind = 'comment'")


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
    lead = Order(**{**order.__dict__, 'role': 'orchestrator', 'lead': True, 'reads_only': False})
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


def hook_input(folder: Path, tool: str, given: object, cwd: object = None) -> dict[str, object]:
    """What Claude Code gives the hook: the tool, its input, and the folder the session works in."""
    return {'tool_name': tool, 'tool_input': given, 'cwd': str(folder) if cwd is None else cwd}


def test_the_hook_lets_a_challenger_read_its_folder(folder: Path) -> None:
    assert allowed(folder, hook_input(folder, 'Read', {'file_path': str(folder / 'inside.txt')}))
    assert allowed(folder, hook_input(folder, 'Read', {'file_path': 'inside.txt'}))
    assert allowed(folder, hook_input(folder, 'Glob', {'pattern': '*', 'path': str(folder)}))
    assert allowed(folder, hook_input(folder, 'Glob', {'pattern': '*.txt'}))
    assert allowed(folder, hook_input(folder, 'Grep', {'pattern': 'x'}))  # no path: the folder it works in
    assert allowed(
        folder, hook_input(folder, 'Grep', {'pattern': 'x', 'path': '.', 'glob': '*.txt', '-n': True})
    )


def test_the_hook_refuses_what_is_outside_the_folder(folder: Path) -> None:
    outside = folder.parent / 'outside' / 'secret.txt'
    refused = [
        hook_input(folder, 'Read', {'file_path': str(outside)}),
        hook_input(folder, 'Read', {'file_path': f'{folder}/../outside/secret.txt'}),  # a `..`
        hook_input(folder, 'Read', {'file_path': str(folder / 'link')}),  # a link out
        hook_input(folder, 'Read', {}),  # nothing named: refused
        hook_input(folder, 'Glob', {'pattern': '*', 'path': str(outside.parent)}),
        hook_input(folder, 'Glob', {'pattern': '../outside/*'}),  # a pattern that climbs out
        hook_input(folder, 'Grep', {'pattern': 'x', 'path': str(folder.parent)}),
        hook_input(folder, 'WebFetch', {'url': 'https://example.com'}),  # not a read at all
    ]
    assert not any(allowed(folder, told) for told in refused)


@pytest.mark.parametrize(
    ('tool', 'given'),
    [
        ('Read', {'file_path': '~/.kairos/runner.toml'}),  # a home folder: `~` is not expanded here
        ('Read', {'file_path': '~'}),
        ('Read', {'file_path': 'inside/~/x'}),
        ('Read', {'file_path': '$HOME/.kairos/runner.toml'}),  # a variable
        ('Read', {'file_path': '%USERPROFILE%/x'}),
        ('Glob', {'pattern': '~/*'}),
        ('Glob', {'pattern': '*', 'path': '~'}),
        ('Glob', {'pattern': '$HOME/*'}),
        ('Grep', {'pattern': 'x', 'path': '~/.kairos'}),
        ('Grep', {'pattern': 'x', 'glob': '~/*'}),
    ],
)  # fmt: skip
def test_the_hook_refuses_a_home_folder_path_and_a_variable(folder: Path, tool: str, given: dict) -> None:
    assert not allowed(folder, hook_input(folder, tool, given))


@pytest.mark.parametrize(
    'told',
    [
        {'tool_name': 'Bash', 'tool_input': {'command': 'ls ~'}, 'cwd': 'folder'},  # a tool it does not know
        {'tool_name': 'Read', 'tool_input': {'file_path': 'inside.txt', 'root': '/'}, 'cwd': 'folder'},
        {'tool_name': 'Grep', 'tool_input': {'pattern': 'x', 'dir': '/'}, 'cwd': 'folder'},  # unknown
        {'tool_name': 'Read', 'tool_input': 'inside.txt', 'cwd': 'folder'},  # input it cannot read
        {'tool_name': 'Read', 'cwd': 'folder'},
        {'tool_name': 'Read', 'tool_input': {'file_path': ''}, 'cwd': 'folder'},  # an empty path
        {'tool_name': 'Read', 'tool_input': {'file_path': 3}, 'cwd': 'folder'},
        {'tool_name': 'Glob', 'tool_input': {'pattern': '*', 'path': ''}, 'cwd': 'folder'},
        {'tool_name': 'Glob', 'tool_input': {'pattern': '*'}},  # no working folder told: no place to look in
        {'tool_name': 'Glob', 'tool_input': {'pattern': '*'}, 'cwd': '/elsewhere/else'},  # not the folder
        {'tool_name': 'Grep', 'tool_input': {'pattern': 'x', 'path': ''}, 'cwd': 'folder'},
        {'tool_name': 'Grep', 'tool_input': {'pattern': 3}, 'cwd': 'folder'},
        'not a dict',
        None,
    ],
)  # fmt: skip
def test_the_hook_refuses_what_it_does_not_understand(folder: Path, told: object) -> None:
    if isinstance(told, dict) and told.get('cwd') == 'folder':
        told = {**told, 'cwd': str(folder)}
    assert not allowed(folder, told)


def test_the_hook_refuses_a_glob_through_a_link_to_a_folder_out(folder: Path) -> None:
    outside = folder.parent / 'outside'
    (outside / 'name.txt').write_text('x')
    (folder / 'linkdir').symlink_to(outside)
    assert not allowed(folder, hook_input(folder, 'Glob', {'pattern': 'linkdir/*'}))
    assert not allowed(folder, hook_input(folder, 'Glob', {'pattern': 'linkdir/**'}))
    assert not allowed(folder, hook_input(folder, 'Glob', {'pattern': '*', 'path': 'linkdir'}))
    assert not allowed(folder, hook_input(folder, 'Grep', {'pattern': 'x', 'glob': 'linkdir/*'}))


def test_the_hook_refuses_when_it_is_run_with_no_folder_at_all(folder: Path) -> None:
    done = subprocess.run(
        [sys.executable, '-I', '-m', 'kairos.runner.confine'],
        input=json.dumps(hook_input(folder, 'Read', {'file_path': 'inside.txt'})),
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert 'deny' in done.stdout and 'reads only in its own folder' in done.stdout


def test_the_hook_refuses_what_it_cannot_read(folder: Path) -> None:
    done = subprocess.run(
        [sys.executable, '-I', '-m', 'kairos.runner.confine', str(folder)],
        input='this is not json', capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert 'deny' in done.stdout and 'reads only in its own folder' in done.stdout


# What it may see, and what it may change


def test_a_challenger_sees_its_own_session_and_no_words_of_another(store: Store, box: str) -> None:
    lead = orchestrator(store)
    floor.heard(
        store, 'box', lead.session, {'lines': [{'kind': 'said', 'text': SAID}], 'state': 'idle', 'took': []}
    )
    assert SAID in json.dumps(floor.sessions(store, lead, 'thing'))  # the orchestrator sees its own words
    id = floor.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    seen = floor.sessions(store, challenger_key(store, id), 'thing')
    assert [one['id'] for one in seen] == [id]
    assert SAID not in json.dumps(seen)


def test_a_challenger_sees_no_question_of_the_owner(store: Store, box: str) -> None:
    lead = orchestrator(store)
    ask = asks.add(store, lead, 'thing', ASKED, session=lead.session)
    assert [one['id'] for one in asks.waiting(store, OWNER, 'thing')] == [ask['id']]
    id = floor.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    assert asks.waiting(store, challenger_key(store, id), 'thing') == []


def test_the_hub_refuses_a_challenger_every_tool_that_changes_something(hub: Hub, box: str) -> None:
    store = hub.store
    lead = orchestrator(store)
    floor.heard(
        store, 'box', lead.session, {'lines': [{'kind': 'said', 'text': SAID}], 'state': 'idle', 'took': []}
    )
    tickets.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    ask = asks.add(store, lead, 'thing', ASKED, session=lead.session)
    id = floor.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    headers = {'Authorization': f'Bearer {make_key(store, "agent", "challenger", "thing", session=id)}'}
    tools = asyncio.run(make_tools(store, Door(store, Settings(data=store.folder))).list_tools())
    given: dict[str, Any] = {
        'key': 'T-1', 'title': 'It is old', 'text': 'Seen', 'state': 'building', 'id': id, 'name': 'X',
        'about': 'x', 'repo': 'https://github.com/a/b', 'project': 'thing', 'path': DOCUMENT, 'body': 'x',
        'content': {'columns': []}, 'screen': 'links', 'data': {'title': 'x', 'link': 'https://x.org'},
        'new': [{'title': 'x'}], 'question': 'May I?', 'what': 'x', 'why': 'x', 'answer': 'x',
        'document': DOCUMENT,
    }  # fmt: skip
    changing = [tool for tool in tools if not (tool.annotations and tool.annotations.read_only_hint)]
    before = (
        store.all('SELECT * FROM docs'),
        store.all('SELECT * FROM asks'),
        store.all('SELECT * FROM tickets'),
    )
    went = set()
    for tool in changing:
        told = {name: given[name] for name in tool.parameters.get('required', [])}
        if tool.name == 'add_ticket':
            told['type'] = 'finding'
        ok, _ = call(hub, tool.name, headers, **told)
        went |= {tool.name} if ok else set()
    assert len(changing) > 15 and went == set(), went
    assert (
        store.all('SELECT * FROM docs'),
        store.all('SELECT * FROM asks'),
        store.all('SELECT * FROM tickets'),
    ) == before
    for tool, told in (('sessions', {}), ('questions', {}), ('answer', {'id': ask['id']})):
        _, said = call(
            hub, tool, headers, **told
        )  # what it reads: not the orchestrator's words, nor the question
        assert SAID not in said and ASKED not in said, (tool, said)


# What comes back: whole, once, and when it may be told


def test_the_findings_reach_the_orchestrator_whole_and_once(store: Store, box: str) -> None:
    lead = orchestrator(store)
    id = floor.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    does(store)
    words = f'{FINDINGS}\n\nSecond line, with "quotes" and ünïcode.\n' + 'Detail. ' * 400
    finish(store, id, words)
    floor.end(store, id, 'ended')  # told once, also when the end is said twice
    told = [text for who, text in the_log(store) if who == 'challenger']
    assert told == [words]
    assert FINDINGS in does(store)['orchestrator']  # what it is told: the words, quoted, with nothing lost


def test_a_challenger_that_ends_without_findings_tells_the_orchestrator_once(store: Store, box: str) -> None:
    id = floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    floor.end(store, id, 'failed', 'out of memory')
    floor.end(store, id, 'failed', 'out of memory')
    told = [text for who, text in the_log(store) if who == 'challenger']
    assert len(told) == 1 and 'out of memory' in told[0]


def test_findings_wait_for_an_orchestrator_that_may_not_be_woken_and_are_told_then(
    store: Store, box: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = orchestrator(store)
    store.set('sessions', {'id': lead.session}, state='ended')  # not at work: the next finding wakes it
    first = floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    finish(store, first, FINDINGS)
    woken = floor.orchestrator(store, 'thing')
    store.set('sessions', {'id': woken['id']}, state='held')  # on hold, so no longer at work
    second = floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    finish(store, second, 'A second look: the same point.')
    assert not any('A second look' in text for _, text in the_log(store))  # woken a moment ago: it waits
    monkeypatch.setattr(floor, 'QUIET', 0)
    floor.wake(store)
    assert 'A second look: the same point.' in [text for _, text in the_log(store)]


# With the stand-in: the orchestrator's words, the challenger's session and the findings, through the runner


def test_with_the_stand_in_the_orchestrator_starts_a_challenger_and_the_findings_come_back(
    go: Callable[..., Floor],
) -> None:
    it = go()
    docs.save(it.store, OWNER, 'thing', DOCUMENT, BODY)
    floor.talk(it.store, OWNER, 'thing', 'please challenge it')
    until(lambda: any(who == 'challenger' for who, _ in the_log(it.store)))
    findings = next(text for who, text in the_log(it.store) if who == 'challenger')
    assert 'I was given the document' in findings and 'please' not in findings
    (challenger,) = [
        one for one in it.started() if one['args'][one['args'].index('--name') + 1].endswith('Challenger')
    ]
    tools = challenger['args'][challenger['args'].index('--tools') + 1].split(',')
    assert not {'Bash', 'Edit', 'Write', 'WebFetch', 'WebSearch'} & set(tools)  # it reads: no shell, no web


def test_all_that_a_challenger_says_reaches_the_orchestrator_not_only_its_last_line(
    store: Store, box: str
) -> None:
    id = floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    floor.heard(
        store,
        'box',
        id,
        {'lines': [{'kind': 'said', 'text': 'First point.'}], 'state': 'working', 'took': []},
    )
    floor.heard(
        store, 'box', id, {'lines': [{'kind': 'said', 'text': 'Last point.'}], 'state': 'idle', 'took': []}
    )
    floor.end(store, id, 'ended')
    told = [text for who, text in the_log(store) if who == 'challenger']
    assert told == ['First point.\n\nLast point.']
