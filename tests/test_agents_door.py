"""What a Claude session reaches: the tools, the uploads, and the plugin's own programs."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO, Hub, git, opts, orchestrator
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError

from kairos import asks, docs, floor, projects, screens, tickets
from kairos.store import Store, now
from kairos.who import OWNER, make_key

PLUGIN = Path(__file__).parent.parent / 'plugin'


def use(address: str, with_key: str, tool: str, **told: Any) -> Any:
    async def once() -> Any:
        headers = {'Authorization': f'Bearer {with_key}'}
        async with Client(StreamableHttpTransport(f'{address}/mcp/', headers=headers)) as client:
            answer = await client.call_tool(tool, told)
            return answer.structured_content if answer.structured_content is not None else answer.data

    return asyncio.run(once())


def send(to: str, *words: str) -> str:
    """The address goes in as the input: it holds a key, and every user here can read a command line."""
    done = subprocess.run(
        [sys.executable, str(PLUGIN / 'bin/send.py'), *words], input=f'{to}\n', capture_output=True, text=True
    )
    return done.stdout + done.stderr


def test_a_session_brings_a_project_in(store: Store, address: str, tmp_path: Path) -> None:
    key = make_key(store, 'agent', 'laptop')
    with pytest.raises(ToolError, match='not onboarded yet'):
        use(address, key, 'project', repo=REPO)
    use(address, key, 'create_project', id='thing', name='Thing', about='Does things.', repo=REPO)
    assert use(address, key, 'project', repo='git@github.com:someone/thing')['id'] == 'thing'

    folder = tmp_path / 'design'
    (folder / 'deep').mkdir(parents=True)
    (folder / 'How it looks.md').write_text('# How it looks\nBlue.')
    (folder / 'deep' / 'two.md').write_text('Two')
    (folder / '.secret.md').write_text('no')
    (folder / 'code.py').write_text('no')
    board = tmp_path / 'board.json'
    new = [
        {'key': 'T-2', 'title': 'Second', 'state': 'ready', 'blocked_by': ['T-9']},
        {'key': 'T-9', 'title': 'Ninth', 'state': 'done', 'priority': 2},
    ]
    board.write_text(json.dumps(new))
    to = use(address, key, 'upload_address', project='thing')['address']
    assert "'documents': 2" in send(to, 'docs', str(folder), '--to', 'design')
    assert "'tickets': 2" in send(to, 'tickets', str(board))
    assert [d['path'] for d in docs.tree(store, OWNER, 'thing')] == ['design/How-it-looks', 'design/deep/two']
    assert tickets.get(store, 'thing', 'T-2')['blocked_by'] == ['T-9']

    # A second time changes nothing, also not what somebody changed here meanwhile.
    docs.save(store, OWNER, 'thing', 'design/deep/two', 'Changed here')
    assert "'documents': 0" in send(to, 'docs', str(folder), '--to', 'design')
    assert docs.get(store, OWNER, 'thing', 'design/deep/two')['body'] == 'Changed here'


@pytest.mark.parametrize(
    'words',
    [
        ['{to}', 'docs', '{folder}'],
        ['docs', '{folder}', '{to}'],
        ['docs', '{folder}', '--to', '{to}'],
        ['docs', '{folder}', '--address={to}'],
        ['{word}', 'docs', '{folder}'],
    ],
)
def test_an_upload_address_on_the_command_line_is_refused_and_not_repeated(
    words: list[str], store: Store, address: str, project: str, tmp_path: Path
) -> None:
    (tmp_path / 'one.md').write_text('One')
    to = use(address, make_key(store, 'agent', 'laptop'), 'upload_address', project=project)['address']
    word = to.rsplit('/', 1)[1]
    said = send(to, *(one.format(to=to, word=word, folder=tmp_path) for one in words))
    assert 'never on the command line' in said
    assert word not in said
    assert docs.tree(store, OWNER, project) == []


def test_what_is_wrong_with_an_upload_address_is_told_without_it(
    store: Store, address: str, project: str, tmp_path: Path
) -> None:
    (tmp_path / 'one.md').write_text('One')
    to = use(address, make_key(store, 'agent', 'laptop'), 'upload_address', project=project)['address']
    word = to.rsplit('/', 1)[1]
    for wrong in ('', word, f'"{to}"', f'{to} {to}', f'{to}\x00', f'{to}\xe9', to.replace('http', 'file', 1)):
        said = send(wrong, 'docs', str(tmp_path))
        assert 'not an address from the tool upload_address' in said
        assert word not in said
    away = send(f'http://127.0.0.1:1/api/agent/bring/{word}', 'docs', str(tmp_path))
    assert 'cannot be reached' in away
    ended = send(f'{to}x', 'docs', str(tmp_path))
    assert 'no longer works' in ended
    assert word not in away + ended
    assert docs.tree(store, OWNER, project) == []
    # Looking first needs no address.
    assert 'one  (3 characters)' in send('', 'docs', str(tmp_path), '--dry')


@pytest.mark.parametrize(
    'words',
    [
        ['tickets', 'nowhere.json'],
        ['picture', 'nowhere.png'],
        ['docs', 'nowhere'],
        ['docs', 'nowhere', '--dry'],
        ['tickets', '.', '--dry'],  # a folder is no file
    ],
)
def test_a_file_that_is_not_there_is_told_in_one_sentence(words: list[str], tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(PLUGIN / 'bin/send.py'), *words],
        input='http://127.0.0.1:1/api/agent/bring/x', capture_output=True, text=True, cwd=tmp_path,
    )  # fmt: skip
    assert done.returncode not in (0, None)
    assert done.stdout == ''
    assert done.stderr.startswith(f'{words[1]} is not a ')
    assert done.stderr.count('\n') == 1


def test_a_key_in_the_place_of_a_file_is_not_repeated() -> None:
    assert 'Zq7' not in send('', 'docs', 'kairos_agent_Zq7-Xw9_Vt3Kp5Rm8Yb2')


def test_a_session_hears_how_to_keep_an_upload_address_off_a_command_line(
    store: Store, address: str, project: str
) -> None:
    """From the hub, because the plugin on its machine may be an old one that says otherwise."""
    told = use(address, make_key(store, 'agent', 'laptop'), 'upload_address', project=project)
    assert 'never in a command' in told['keep']
    assert 'older plugin' in told['keep']


def test_half_an_upload_is_no_upload(store: Store, address: str, project: str) -> None:
    to = use(address, make_key(store, 'agent', 'laptop'), 'upload_address', project=project)['address']
    path = store.folder / 'wrong.json'
    path.write_text(
        json.dumps([{'key': 'T-1', 'title': 'Good'}, {'key': 'T-2', 'title': 'x', 'state': 'nowhere'}])
    )
    assert 'nowhere is not a state here' in send(to, 'tickets', str(path))
    assert tickets.board(store, OWNER, project) == []


def test_an_upload_address_does_nothing_else_and_ends(hub: Hub, project: str) -> None:
    word = make_key(hub.store, 'upload', 'x', project, expires=now() + 60)
    bearer = {'Authorization': f'Bearer {word}'}
    assert hub.web.get('/api/agent/project', params={'repo': REPO}, headers=bearer).status_code == 401
    old = make_key(hub.store, 'upload', 'x', project, expires=now() - 1)
    assert hub.web.post(f'/api/agent/bring/{old}', json={}).status_code == 401
    agent = make_key(hub.store, 'agent', 'x', project)
    assert hub.web.post(f'/api/agent/bring/{agent}', json={}).status_code == 401


def test_a_picture_reaches_a_screen(store: Store, address: str, project: str, tmp_path: Path) -> None:
    key = make_key(store, 'agent', 'laptop')
    picture = tmp_path / 'Week view.png'
    picture.write_bytes(b'\x89PNG picture')
    id = send(
        use(address, key, 'upload_address', project=project)['address'], 'picture', str(picture)
    ).split()[-1]
    shows = {'part': 'pictures', 'items': [{'title': 'Week', 'file': id}]}
    content = {'columns': [{'panels': [{'title': 'Wireframes', 'parts': [shows]}]}]}
    use(address, key, 'save_screen', project=project, id='wires', title='Wireframes', content=content)
    assert id in screens.get(store, OWNER, project, 'wires')['content']
    assert (store.files / id).read_bytes() == b'\x89PNG picture'


def test_a_session_of_the_factory_needs_to_say_nothing_about_itself(
    store: Store, address: str, project: str
) -> None:
    floor.hello(store, 'box', {'agents': ['claude-code']})
    tickets.add(store, OWNER, project, 'Paint', key='T-1')
    id = floor.start(store, OWNER, project, 'T-1')['id']
    key = floor.new_key(store, 'box', id)
    assert use(address, key, 'project')['id'] == project
    asked = {'question': 'Which blue?', 'options': opts('Navy', 'Sky')}
    with pytest.raises(ToolError, match='Only the orchestrator of a project asks the owner'):
        use(address, key, 'ask_owner', **asked)
    lead = orchestrator(store).session or ''  # the one session that asks the owner says no more of itself
    use(address, floor.new_key(store, 'box', lead), 'ask_owner', **asked)
    (ask,) = asks.waiting(store, OWNER)
    assert (ask['session'], ask['by'], ask['options']) == (lead, 'orchestrator', ['Navy', 'Sky'])
    with pytest.raises(ToolError, match='Only the owner and the orchestrator'):
        use(address, key, 'start_session', key='T-1')
    use(address, key, 'move_ticket', key='T-1', state='built', why='The test passes')
    assert tickets.get(store, project, 'T-1')['state'] == 'built'


def test_nobody_uses_the_tools_without_a_key(address: str) -> None:
    with pytest.raises(ToolError, match='not known here'):
        use(address, 'wrong', 'project')


def start(folder: Path, address: str, key: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, 'CLAUDE_PLUGIN_OPTION_ADDRESS': address, 'CLAUDE_PLUGIN_OPTION_KEY': key}
    told = json.dumps({'session_id': 'abc-123', 'cwd': str(folder)})
    program = [sys.executable, str(PLUGIN / 'bin/start.py')]
    return subprocess.run(program, input=told, capture_output=True, text=True, env=env)


def test_a_new_session_hears_which_project_it_is_in(
    store: Store, address: str, project: str, tmp_path: Path
) -> None:
    folder = tmp_path / 'checkout'
    folder.mkdir()
    git(folder, 'init', '-q')
    key = make_key(store, 'agent', 'laptop')
    assert start(folder, address, key).stdout == ''
    git(folder, 'remote', 'add', 'origin', 'git@github.com:Someone/Thing.git')
    said = start(folder, address, key).stdout
    assert 'the project "Thing" (id thing)' in said
    assert 'abc-123' in said
    quiet = start(folder, 'http://127.0.0.1:9', key)
    assert (quiet.stdout, quiet.returncode) == ('', 0)


def test_an_agent_key_for_one_project_cannot_make_another(store: Store, address: str, project: str) -> None:
    with pytest.raises(ToolError, match='cannot add projects'):
        use(
            address,
            make_key(store, 'agent', 'x', project),
            'create_project',
            id='b2',
            name='B',
            about='',
            repo='',
        )
    assert [p['id'] for p in projects.overview(store, OWNER)] == [project]
