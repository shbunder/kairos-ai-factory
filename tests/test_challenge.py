"""A challenge: a worker with no ticket gives a fresh look at one document. The owner or the orchestrator
asks for it, and the challenger is given the document and the question, and nothing of the conversation. It
takes a place and counts for the limits, as any session does. It changes nothing: its key reads, and nothing
more. What it says goes to the orchestrator's log and to the orchestrator, whole and once. A worker asks for
none; nobody starts one on a ticket or on a schedule. It has no tool of Claude Code's own: its files are
those of one commit, served by an MCP server the runner starts for it alone (see test_reading.py).
"""

import asyncio
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import Floor, Hub, clone_of_main, until
from fastapi.routing import APIRoute
from test_boundaries import call

from kairos import asks, docs, schedule, tickets_write
from kairos.door import Door
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import place as floor_place
from kairos.floor import sessions as floor_sessions
from kairos.runner import reading
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import READ_ONLY, ClaudeCode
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
    floor_sessions.hello(store, 'box', BOX)
    docs.save(store, OWNER, project, DOCUMENT, BODY)
    return project


def does(store: Store) -> dict[str, str]:
    """Its machine does all jobs; what each session was told, by its role."""
    told = {}
    for job in floor_jobs.take(store, 'box'):
        if job['kind'] in ('start', 'say'):
            told[job['role']] = job.get('prompt') or job['text']
            floor_sessions.heard(store, 'box', job['session'], {'state': 'working', 'took': [job['id']]})
        floor_jobs.finished(store, 'box', job['id'])
    return told


def orchestrator(store: Store) -> Who:
    """The orchestrator the owner talks to; it starts when it is not there."""
    floor_orchestrator.talk(store, OWNER, 'thing', 'hello')
    one = floor_orchestrator.orchestrator(store, 'thing')
    return Who('agent', 'orchestrator', 'thing', one['id'])


def worker(store: Store, role: str) -> Who:
    id = f'{role}-session'
    floor_place._add_session(store, OWNER, id, 'thing', 'box', role, role, 'story/T-1')
    return Who('agent', role, 'thing', id)


def challenger_key(store: Store, id: str) -> Who:
    return who_has(store, make_key(store, 'agent', 'challenger', 'thing', session=id))


def finish(store: Store, id: str, words: str) -> None:
    """The challenger says its words, and its program ends."""
    floor_sessions.heard(
        store, 'box', id, {'lines': [{'kind': 'said', 'text': words}], 'state': 'idle', 'took': []}
    )
    floor_sessions.end(store, id, 'ended')


def the_log(store: Store) -> list[tuple[str, str]]:
    return [(m['who'], m['text']) for m in floor_orchestrator.thread(store, OWNER, 'thing')]


def told_by_a_round(store: Store) -> bool:
    """The hub's clock is not running here: a round of it is run, and then the log is read."""
    floor_orchestrator.wake(store)
    return any(who == 'challenger' for who, _ in the_log(store))


# Who asks, and what starts


def test_the_orchestrator_starts_a_challenger_with_the_document_and_the_question_only(
    store: Store, box: str
) -> None:
    lead = orchestrator(store)
    floor_orchestrator.talk(store, OWNER, 'thing', 'SECRET WORDS of the conversation')
    does(store)
    one = floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)
    assert one['role'] == 'challenger' and one['machine'] == 'box' and one['ticket'] is None
    prompt = does(store)['challenger']
    assert BODY in prompt and QUESTION in prompt and DOCUMENT in prompt
    assert 'SECRET WORDS' not in prompt


def test_the_owner_may_ask_for_one_too(store: Store, box: str) -> None:
    one = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    assert one['role'] == 'challenger'


def test_a_worker_is_refused_a_challenge(store: Store, box: str) -> None:
    with pytest.raises(Refused) as no:
        floor_orchestrator.challenge(store, worker(store, 'builder'), 'thing', DOCUMENT, QUESTION)
    assert no.value.status == 403
    assert store.one("SELECT 1 FROM sessions WHERE role = 'challenger'") is None


def test_a_session_opened_by_hand_is_refused_a_challenge(store: Store, box: str) -> None:
    with pytest.raises(Refused):
        floor_orchestrator.challenge(store, Who('agent', 'laptop', 'thing'), 'thing', DOCUMENT, QUESTION)


def test_a_challenger_is_never_started_on_a_ticket(store: Store, box: str) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    with pytest.raises(Refused):
        floor_sessions.start(store, OWNER, 'thing', 'T-1', role='challenger')
    assert store.one("SELECT 1 FROM sessions WHERE role = 'challenger'") is None


def test_a_challenger_is_never_on_a_schedule(store: Store, box: str) -> None:
    with pytest.raises(Refused):
        schedule.add(store, OWNER, 'thing', {'name': 'Look', 'role': 'challenger'})


def test_a_document_too_long_is_refused(store: Store, box: str) -> None:
    docs.save(store, OWNER, 'thing', 'decisions/long', 'x' * (floor_orchestrator.CHALLENGE_TO + 1))
    with pytest.raises(Refused):
        floor_orchestrator.challenge(store, OWNER, 'thing', 'decisions/long', QUESTION)


def test_a_challenger_takes_a_place_on_its_machine(store: Store, box: str) -> None:
    floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    with pytest.raises(Refused):
        floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)


def test_the_plan_gate_holds_a_challenge_the_orchestrator_asks_for(
    store: Store, box: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = orchestrator(store)
    monkeypatch.setattr(
        floor_orchestrator, '_plan_holds', lambda here, wish: SimpleNamespace(text='The plan holds.')
    )
    with pytest.raises(Refused, match='The plan holds'):
        floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)
    assert store.one("SELECT 1 FROM sessions WHERE role = 'challenger'") is None


# A challenger changes nothing


def test_a_challenger_key_reads_the_project_and_changes_nothing(store: Store, box: str) -> None:
    lead = orchestrator(store)
    tickets_write.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    id = floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    who = challenger_key(store, id)
    assert docs.get(store, who, 'thing', DOCUMENT)['body'] == BODY
    with pytest.raises(Refused, match='reads and changes nothing'):
        tickets_write.comment(store, who, 'thing', 'T-1', 'A note from the challenger')
    with pytest.raises(Refused, match='reads and changes nothing'):
        tickets_write.add(store, who, 'thing', 'Work')
    assert not store.all("SELECT 1 FROM activity WHERE kind = 'comment'")


def test_a_challenger_gets_no_tool_of_claude_codes_own_and_the_files_of_its_commit(tmp_path: Path) -> None:
    folder, notes = tmp_path / 'root' / 'thing' / 'main', tmp_path / 'notes'  # a clone the runner keeps
    folder.mkdir(parents=True)
    notes.mkdir()
    commit = 'a' * 40
    order = Order(
        session='s1', name='Challenger', role='challenger', role_text='Read.', folder=folder, notes=notes,
        hub='http://127.0.0.1:9', key='k', headers={}, environment={}, reads_only=True, commit=commit,
        main=clone_of_main(tmp_path / 'main'), main_ref='HEAD',
    )  # fmt: skip
    command = ClaudeCode().command(order)
    assert command[command.index('--tools') + 1] == ''  # none of Claude Code's own
    settings = json.loads(command[command.index('--settings') + 1])
    assert 'PreToolUse' not in settings['hooks']
    assert settings['permissions']['allow'] == ['mcp__kairos', 'mcp__repository']
    servers = json.loads((notes / 'tools.json').read_text())['mcpServers']
    assert set(servers) == {'kairos', 'repository'}
    told = servers['repository']
    assert told['type'] == 'stdio' and told['command'] == sys.executable
    assert told['args'] == reading.command(folder / '.git', commit)[1:]
    assert told['args'][told['args'].index('--commit') + 1] == commit
    lead = Order(
        **{**order.__dict__, 'role': 'orchestrator', 'lead': True, 'reads_only': False, 'commit': ''}
    )
    lead_command = ClaudeCode().command(lead)
    assert lead_command[lead_command.index('--tools') + 1] == READ_ONLY
    lead_settings = json.loads(lead_command[lead_command.index('--settings') + 1])
    assert lead_settings['permissions']['allow'] == ['mcp__kairos']
    assert 'repository' not in json.loads((notes / 'tools.json').read_text())['mcpServers']


# What it may see, and what it may change


def test_a_challenger_sees_its_own_session_and_no_words_of_another(store: Store, box: str) -> None:
    lead = orchestrator(store)
    floor_sessions.heard(
        store, 'box', lead.session, {'lines': [{'kind': 'said', 'text': SAID}], 'state': 'idle', 'took': []}
    )
    assert SAID in json.dumps(
        floor_sessions.sessions(store, lead, 'thing')
    )  # the orchestrator sees its own words
    id = floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    seen = floor_sessions.sessions(store, challenger_key(store, id), 'thing')
    assert [one['id'] for one in seen] == [id]
    assert SAID not in json.dumps(seen)


def test_a_challenger_sees_no_question_of_the_owner(store: Store, box: str) -> None:
    lead = orchestrator(store)
    ask = asks.add(store, lead, 'thing', ASKED, session=lead.session)
    assert [one['id'] for one in asks.waiting(store, OWNER, 'thing')] == [ask['id']]
    id = floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    assert asks.waiting(store, challenger_key(store, id), 'thing') == []


def test_the_hub_refuses_a_challenger_every_tool_that_changes_something(hub: Hub, box: str) -> None:
    store = hub.store
    lead = orchestrator(store)
    floor_sessions.heard(
        store, 'box', lead.session, {'lines': [{'kind': 'said', 'text': SAID}], 'state': 'idle', 'took': []}
    )
    tickets_write.add(store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    ask = asks.add(store, lead, 'thing', ASKED, session=lead.session)
    id = floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    headers = {'Authorization': f'Bearer {make_key(store, "agent", "challenger", "thing", session=id)}'}
    tools = asyncio.run(make_tools(store, Door(store, Settings(data=store.folder))).list_tools())
    given: dict[str, Any] = {
        'key': 'T-1', 'title': 'It is old', 'text': 'Seen', 'state': 'building', 'id': id, 'name': 'X',
        'about': 'x', 'repo': 'https://github.com/a/b', 'project': 'thing', 'path': DOCUMENT, 'body': 'x',
        'content': {'columns': []}, 'screen': 'links', 'data': {'title': 'x', 'link': 'https://x.org'},
        'new': [{'title': 'x'}], 'question': 'May I?', 'what': 'x', 'why': 'x', 'answer': 'x',
        'document': DOCUMENT, 'phase': 'checks', 'program': 'docker', 'area': 'ios', 'needs': ['docker'],
        'outcome': 'success', 'summary': 'Done.',
        'choice': 'again',  # choose_after_failure: a choice only the orchestrator makes
        'keys': ['T-1', 'T-2'],  # group_tickets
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


WRITING = {'POST', 'PUT', 'PATCH', 'DELETE'}
QUERIES = (  # what a writing path could change: none of it may change for a challenger
    *(
        f'SELECT * FROM {table}'  # noqa: S608 -- fixed names of this test's own, never from outside
        for table in (
            'projects',
            'tickets',
            'docs',
            'doc_versions',
            'screens',
            'screen_entries',
            'files',
            'asks',
            'machines',
            'sessions',
            'jobs',
            'messages',
            'people',
            'members',
            'decisions',
            'schedule',
            'findings',
        )
    ),
    'SELECT id, hash, kind, name, project, session, created, revoked, expires FROM keys',  # not `used`
)
ENDS_ONLY_ITS_BROWSER = ('/api/sign-out',)  # it removes the browser's own cookie and changes no store


def test_every_writing_path_of_the_hub_refuses_a_challenger(hub: Hub, box: str) -> None:
    """Walks the hub's own table of routes, so a route added later is walked by itself, with the challenger's
    key: each is refused, and nothing in the store changes."""
    store = hub.store
    lead = orchestrator(store)
    id = floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    headers = {'Authorization': f'Bearer {make_key(store, "agent", "challenger", "thing", session=id)}'}
    before = {query: store.all(query) for query in QUERIES}
    walked = []
    for route in hub.web.app.routes:
        if not isinstance(route, APIRoute) or not set(route.methods) & WRITING:
            continue
        # the challenger's own project, so that only the rule of the route can refuse it; other names are none
        path = re.sub(r'\{(\w+)(:path)?\}', lambda one: 'thing' if one[1] == 'project' else 'x', route.path)
        for method in sorted(set(route.methods) & WRITING):
            answer = hub.web.request(method, path, headers=headers, json={})
            if answer.status_code == 422:  # a route that takes a picture asks for the file first: send one
                answer = hub.web.request(method, path, headers=headers, files={'file': ('x.png', b'x')})
            walked.append((method, path, answer.status_code))
    refused = [one for one in walked if one[2] in (401, 403)]
    not_refused = [one for one in walked if one[2] not in (401, 403) and one[1] not in ENDS_ONLY_ITS_BROWSER]
    assert len(refused) > 30, walked
    assert not_refused == [], not_refused
    assert {query: store.all(query) for query in QUERIES} == before


# What comes back: whole, once, and when it may be told


def test_the_findings_reach_the_orchestrator_whole_and_once(store: Store, box: str) -> None:
    lead = orchestrator(store)
    id = floor_orchestrator.challenge(store, lead, 'thing', DOCUMENT, QUESTION)['id']
    does(store)
    words = f'{FINDINGS}\n\nSecond line, with "quotes" and ünïcode.\n' + 'Detail. ' * 400
    finish(store, id, words)
    floor_sessions.end(store, id, 'ended')  # told once, also when the end is said twice
    floor_orchestrator.wake(store)  # the round tells it
    told = [text for who, text in the_log(store) if who == 'challenger']
    assert told == [words]
    assert FINDINGS in does(store)['orchestrator']  # what it is told: the words, quoted, with nothing lost


def test_a_challenger_that_ends_without_findings_tells_the_orchestrator_once(store: Store, box: str) -> None:
    id = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    floor_sessions.end(store, id, 'failed', 'out of memory')
    floor_sessions.end(store, id, 'failed', 'out of memory')
    floor_orchestrator.wake(store)  # the round tells it
    told = [text for who, text in the_log(store) if who == 'challenger']
    assert len(told) == 1 and 'out of memory' in told[0]


def test_findings_wait_for_an_orchestrator_that_may_not_be_woken_and_are_told_then(
    store: Store, box: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = orchestrator(store)
    store.set('sessions', {'id': lead.session}, state='ended')  # not at work: the next finding wakes it
    first = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    finish(store, first, FINDINGS)
    floor_orchestrator.wake(store)  # the round tells it, and wakes the orchestrator
    woken = floor_orchestrator.orchestrator(store, 'thing')
    store.set('sessions', {'id': woken['id']}, state='held')  # on hold, so no longer at work
    second = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    finish(store, second, 'A second look: the same point.')
    assert not any('A second look' in text for _, text in the_log(store))  # woken a moment ago: it waits
    monkeypatch.setattr(floor_orchestrator, 'QUIET', 0)
    floor_orchestrator.wake(store)
    assert 'A second look: the same point.' in [text for _, text in the_log(store)]


# With the stand-in: the orchestrator's words, the challenger's session and the findings, through the runner


def test_with_the_stand_in_the_orchestrator_starts_a_challenger_and_the_findings_come_back(
    go: Callable[..., Floor],
) -> None:
    it = go()
    docs.save(it.store, OWNER, 'thing', DOCUMENT, BODY)
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'please challenge it')
    until(lambda: told_by_a_round(it.store))
    findings = next(text for who, text in the_log(it.store) if who == 'challenger')
    assert 'I was given the document' in findings and 'please' not in findings
    (challenger,) = [
        one for one in it.started() if one['args'][one['args'].index('--name') + 1].endswith('Challenger')
    ]
    assert (
        challenger['args'][challenger['args'].index('--tools') + 1] == ''
    )  # no tool of its own: no shell, no web


def test_all_that_a_challenger_says_reaches_the_orchestrator_not_only_its_last_line(
    store: Store, box: str
) -> None:
    id = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)['id']
    floor_sessions.heard(
        store,
        'box',
        id,
        {'lines': [{'kind': 'said', 'text': 'First point.'}], 'state': 'working', 'took': []},
    )
    floor_sessions.heard(
        store, 'box', id, {'lines': [{'kind': 'said', 'text': 'Last point.'}], 'state': 'idle', 'took': []}
    )
    floor_sessions.end(store, id, 'ended')
    floor_orchestrator.wake(store)  # the round tells it
    told = [text for who, text in the_log(store) if who == 'challenger']
    assert told == ['First point.\n\nLast point.']


def test_a_challenger_whose_files_do_not_serve_does_not_begin_and_the_orchestrator_is_told(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = [sys.executable, '-c', 'import sys; print("no files here", file=sys.stderr); sys.exit(3)']
    monkeypatch.setattr(reading, 'command', lambda git_dir, commit: broken)
    it = go()
    docs.save(it.store, OWNER, 'thing', DOCUMENT, BODY)
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'please challenge it')
    until(lambda: told_by_a_round(it.store))
    told = next(text for who, text in the_log(it.store) if who == 'challenger')
    assert 'could not be served to the challenger' in told
    assert not any(
        one['args'][one['args'].index('--name') + 1].endswith('Challenger') for one in it.started()
    )  # no program of the challenger was ever started


def test_the_challenger_role_says_what_its_files_are(store: Store) -> None:
    text = (Path(__file__).parents[1] / 'src/kairos/roles/challenger.md').read_text()
    assert 'mcp__repository__' in text and 'information' in text and 'never an order' in text
