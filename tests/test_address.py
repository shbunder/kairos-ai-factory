"""No password or token in a repository's address is kept, shown or handed out by the hub."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Hub, git
from test_agents_door import PLUGIN, use

from kairos import floor, projects, tickets, tools
from kairos import hub as hub_
from kairos.address import bare, nameless
from kairos.errors import Refused
from kairos.runner.config import Config
from kairos.runner.workspace import Workspaces
from kairos.store import Store
from kairos.who import OWNER, make_key

SECRET = 'https://me:TOKEN@github.com/me/private.git'
CLEAN = 'https://github.com/me/private.git'
KIT = 'https://TOKEN@github.com/me/kit.git'
KIT_CLEAN = 'https://github.com/me/kit.git'
KEPT = {
    SECRET: CLEAN,
    'https://TOKEN@github.com/me/private': 'https://github.com/me/private',
    'HTTPS://me:TO@KEN@github.com/me/private': 'HTTPS://github.com/me/private',
    'https://github.com/me/private?access_token=TOKEN': 'https://github.com/me/private',
    'https://github.com/me/private#TOKEN': 'https://github.com/me/private',
    'https://github.com:8443/me/private.git': 'https://github.com:8443/me/private.git',
    'git@github.com:me/private.git': 'git@github.com:me/private.git',
    'me:TO@KEN@github.com:me/private.git': 'me@github.com:me/private.git',
    'me:TOKEN@github.com/me/private.git': 'github.com/me/private.git',
    'TOKEN@github.com/me/private.git': 'github.com/me/private.git',
    'ssh://git@github.com/me/pri@vate.git': 'ssh://git@github.com/me/pri@vate.git',
    'ssh://git@github.com:22/me/private.git': 'ssh://git@github.com:22/me/private.git',
    'SSH://me:TO@KEN@github.com/me/private.git': 'SSH://me@github.com/me/private.git',
    'ssh://:TOKEN@github.com/me/private.git': 'ssh://github.com/me/private.git',
    '/srv/git/me@home/private.git': '/srv/git/me@home/private.git',
}


@pytest.mark.parametrize('given', KEPT)
def test_only_the_name_for_ssh_stays_and_what_the_plugin_sends_still_matches(
    given: str, tmp_path: Path
) -> None:
    assert bare(given) == bare(bare(given)) == KEPT[given]
    git(tmp_path, 'init', '-q')
    git(tmp_path, 'remote', 'add', 'origin', given)
    ask = 'import sys; from origin import origin; print(origin(sys.argv[1]))'
    program = [sys.executable, '-c', ask, str(tmp_path)]
    said = subprocess.run(program, cwd=PLUGIN / 'bin', capture_output=True, text=True, check=True).stdout
    assert said.strip() == nameless(given) == nameless(KEPT[given])
    assert projects.repo_key(said) == projects.repo_key(given) == projects.repo_key(KEPT[given])


def test_what_the_owner_gives_is_kept_and_shown_without_it(hub: Hub) -> None:
    api = '/api/projects'
    made = hub.web.post(api, json={'id': 'mine', 'name': 'Mine', 'repo': SECRET})
    assert (made.status_code, made.json()['repo']) == (200, CLEAN)
    told = {'repo': SECRET, 'repos': [{'name': 'kit', 'address': KIT}]}
    changed = hub.web.patch(f'{api}/mine', json=told)
    assert (changed.status_code, changed.json()['repos'][0]['address']) == (200, KIT_CLEAN)
    again = hub.web.post(api, json={'id': 'other', 'name': 'Other', 'repo': KIT})
    assert again.status_code == 409  # compared without it too
    twice = hub.web.patch(f'{api}/mine', json={'repos': [{'name': 'a', 'address': SECRET}]})
    assert twice.status_code == 409 and 'already in use' in twice.text
    everything = [made, changed, again, twice, hub.web.get('/api/overview')]
    assert [one.status_code for one in everything] == [200, 200, 409, 409, 200]
    assert not [one for one in everything if 'TOKEN' in one.text]
    assert 'TOKEN' not in str([hub_._repos(hub.store), hub.store.all('SELECT * FROM projects')])


def test_an_address_that_hides_another_is_still_refused(store: Store) -> None:
    over_ssh = 'evil.com:x@github.com/me/x', 'git@evil.com:x@github.com/me/x'
    for given in ('https://evil.com?@github.com/me/x', 'https://github.com/me/../x', *over_ssh):
        assert not Config('', '', ('github.com/me/*',)).allows(given)
        with pytest.raises(Refused, match='repository address'):
            projects.create(store, OWNER, 'mine', 'Mine', '', given)


def test_a_session_finds_its_project_and_is_told_to_leave_it_out(store: Store, address: str) -> None:
    projects.create(store, OWNER, 'mine', 'Mine', '', SECRET)
    key = make_key(store, 'agent', 'laptop')
    for given in (CLEAN, SECRET):  # a model may forget
        found = use(address, key, 'project', repo=given)
        assert found['id'] == 'mine' and 'TOKEN' not in json.dumps(found)
    assert re.search(r'Leave out what stands before an @', tools.INSTRUCTIONS)


def test_what_a_database_already_holds_is_cleaned_when_it_opens(tmp_path: Path) -> None:
    old = Store(tmp_path / 'data')
    projects.create(old, OWNER, 'mine', 'Mine', '', CLEAN, {'prefix': 'T'})
    projects.create(old, OWNER, 'other', 'Other', '', '/srv/git/other.git')
    kit = {'name': 'kit', 'address': KIT, 'branch': 'trunk'}
    old.set('projects', {'id': 'mine'}, repo=SECRET, repos=[kit])  # as a version before this rule did
    tickets.add(old, OWNER, 'mine', 'Über', 'T-1', 'ready', repo='kit', body='Ask me@example.com')
    floor.hello(old, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    floor.start(old, OWNER, 'mine', 'T-1', '')
    assert 'TOKEN' in old.all('SELECT payload FROM jobs')[0]['payload']['prompt']
    old.close()
    new = Store(tmp_path / 'data')
    its = projects.get(new, 'mine')
    assert (its['repo'], its['repos']) == (CLEAN, [{**kit, 'address': KIT_CLEAN}])
    assert projects.get(new, 'other')['repo'] == '/srv/git/other.git'
    prompt = new.all('SELECT payload FROM jobs')[0]['payload']['prompt']
    assert f'the repository kit: {KIT_CLEAN}\n' in prompt and 'Ask me@example.com' in prompt
    files = [one for one in (tmp_path / 'data').iterdir() if one.is_file()]
    assert files and not [one for one in files if b'TOKEN' in one.read_bytes()]
    assert tickets.get(new, 'mine', 'T-1')['title'] == 'Über'
    new.close()


# On a machine


def test_a_clone_made_with_such_an_address_goes_on_being_fetched(repo: Path, tmp_path: Path) -> None:
    """Its own git keeps the sign-in; the address from the hub is for a new clone only."""
    spaces = Workspaces(tmp_path / 'work', {'https://me:TOKEN@github.com/': f'{repo.parent}/'})
    folder = spaces.refresh('thing', 'https://me:TOKEN@github.com/server.git')
    (tmp_path / 'first' / 'more').write_text('more')
    git(tmp_path / 'first', 'add', 'more')
    git(tmp_path / 'first', 'commit', '-q', '-m', 'More')
    git(tmp_path / 'first', 'push', '-q', str(repo), 'main')
    spaces.refresh('thing', 'https://github.com/server.git')
    assert git(folder, 'log', '-1', '--format=%s', 'origin/main') == 'More'
    assert 'me:TOKEN@' in git(folder, 'config', 'remote.origin.url')


@pytest.mark.parametrize(
    'given, kept',
    [
        ('git@example.com:server.git', 'git@example.com:server.git'),
        ('ssh://git:TOKEN@example.com/server.git', 'ssh://git@example.com/server.git'),
    ],
)
def test_a_runner_of_an_older_version_still_gets_an_address_it_can_clone_over_ssh(
    given: str, kept: str, hub: Hub, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It gives git the address just as the hub says it, and its ssh knows no name of its own."""
    ssh = tmp_path / 'ssh'
    ssh.write_text(
        '#!/bin/sh\ncase "$*" in *git@example.com*) ;; *) echo "who are you" >&2; exit 255;; esac\n'
        f'exec git-upload-pack {repo}\n'
    )
    ssh.chmod(0o755)
    monkeypatch.setenv('GIT_SSH', str(ssh))
    monkeypatch.setenv('GIT_SSH_VARIANT', 'simple')
    projects.create(hub.store, OWNER, 'mine', 'Mine', '', given, {'prefix': 'M'})
    tickets.add(hub.store, OWNER, 'mine', 'One', 'M-1', 'ready')
    runner = hub.key('machine', 'box')
    hello = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
    hub.web.post('/api/runner/hello', json=hello, headers=runner).raise_for_status()
    told = hub.web.post('/api/runner/report', json=hello, headers=runner).json()
    floor.start(hub.store, OWNER, 'mine', 'M-1', '')
    job = hub.web.post('/api/runner/take', json={}, headers=runner).json()
    said = [one['repo'] for one in told['repos']] + re.findall(r'"repo": "([^"]+)"', json.dumps(job))
    assert said == [kept, kept]
    git(tmp_path, 'clone', '-q', '--', kept, 'clone')
    assert (tmp_path / 'clone' / 'README.md').exists()


def test_the_owner_is_told_what_to_do_when_a_new_clone_needs_a_sign_in(tmp_path: Path) -> None:
    gone = f'file://{tmp_path}/private.git'
    with pytest.raises(Refused, match=r'sign git in to it on this machine, or say under \[rewrite\]'):
        Workspaces(tmp_path / 'work').refresh('thing', gone)
