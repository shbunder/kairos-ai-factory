"""No password or token in a repository's address is kept, shown or handed out by the hub."""

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import Hub, git
from test_agents_door import PLUGIN, use

from kairos import address as address_
from kairos import asks, floor, projects, spoken, tickets, tools
from kairos import hub as hub_
from kairos.address import bare, is_plain, nameless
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
    'file:///srv/git/me@home/private.git': 'file:///srv/git/me@home/private.git',
    'git@github.com:me/pri@vate.git': 'git@github.com:me/pri@vate.git',
    'https://[::1]:8443/me/private.git': 'https://[::1]:8443/me/private.git',
}
# Not written plainly: refused when somebody gives it, and cleaned when a database holds it.
ODD = {
    'https://me:TO/KEN@github.com/me/private': 'https://github.com/me/private',
    'https://me:12/TOKEN@github.com/me/private': 'https://github.com/me/private',
    'https://TO/KEN@github.com/me/private': 'https://github.com/me/private',
    'https://me:TO@KEN/TOKEN@github.com/me/private': 'https://github.com/me/private',
    'https://https://me:TOKEN@github.com/me/private': 'https://github.com/me/private',
    '//me:TOKEN@github.com/me/private': 'github.com/me/private',
    'https:/me:TOKEN@github.com/me/private': 'https://github.com/me/private',
    'https::https://me:TOKEN@github.com/me/private': 'https://github.com/me/private',
    'HTTPS:///me:TOKEN@github.com/me/private': 'HTTPS://github.com/me/private',
    'file://me:TOKEN@github.com/me/private': 'github.com/me/private',
    'https://me:TO%2FKEN@github.com/me/private': 'https://github.com/me/private',
    'https://me:TO\\KEN@github.com/me/private': 'https://github.com/me/private',
    'https://me:TO KEN@github.com/me/private': 'https://github.com/me/private',
    'https://me:TO?KEN@github.com/me/private': '',
    'https://me:TO#KEN@github.com/me/private': '',
    'https://github.com/me/private?access_token=TO@KEN': '',
    'ssh://me:TO/KEN@github.com/me/private': 'ssh://me@github.com/me/private',
    'me:TO/KEN@github.com:me/private': 'me@github.com:me/private',
    'TO/KEN@github.com:me/private': 'github.com:me/private',
    'me@example.com:TOKEN@github.com/me/private': 'github.com/me/private',
    'me@example.com:TO/KEN@github.com/me/private': 'github.com/me/private',
    'git@example.com:TOKEN@github.com/me/private': 'github.com/me/private',
}


def says_the_plugin(given: str, folder: Path) -> str:
    git(folder, 'init', '-q')
    git(folder, 'config', 'remote.origin.url', given)
    ask = 'import sys; from origin import origin; print(origin(sys.argv[1]))'
    program = [sys.executable, '-c', ask, str(folder)]
    return subprocess.run(program, cwd=PLUGIN / 'bin', capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize('given', KEPT)
def test_only_the_name_for_ssh_stays_and_what_the_plugin_sends_still_matches(
    given: str, tmp_path: Path
) -> None:
    assert bare(given) == bare(bare(given)) == KEPT[given]
    assert is_plain(KEPT[given])
    said = says_the_plugin(given, tmp_path)
    assert said.strip() == nameless(given) == nameless(KEPT[given])
    assert projects.repo_key(said) == projects.repo_key(given) == projects.repo_key(KEPT[given])


@pytest.mark.parametrize('given', ODD)
def test_an_address_that_is_not_written_plainly_is_refused_and_one_that_is_held_is_cleaned(
    given: str, hub: Hub, tmp_path: Path
) -> None:
    new = {'id': 'mine', 'name': 'Mine', 'repo': given}
    assert hub.web.post('/api/projects', json=new).status_code == 400
    hub.web.post('/api/projects', json={**new, 'repo': ''}).raise_for_status()
    for told in ({'repo': given}, {'repos': [{'name': 'kit', 'address': given}]}):
        no = hub.web.patch('/api/projects/mine', json=told)
        assert (no.status_code, 'KEN' in no.text) == (400, False)
    assert bare(given) == bare(bare(given)) == ODD[given]
    said = says_the_plugin(given, tmp_path).strip()
    assert said == nameless(given) and not re.search('TO|KEN', said)
    assert projects.repo_key(said) == projects.repo_key(ODD[given])


def test_the_plugin_has_the_same_rule_word_for_word() -> None:
    def rule(file: Path) -> str:
        found = re.search(r'\nFOLDER = .*?else plain\n', file.read_text(), re.DOTALL)
        assert found
        return found[0]

    assert rule(PLUGIN / 'bin' / 'origin.py') == rule(Path(projects.__file__).with_name('address.py'))


def test_whoever_saves_a_sign_in_the_owner_hears_of_it_once_for_each(hub: Hub) -> None:
    def told() -> list[str]:
        return [one['question'] for one in asks.waiting(hub.store, OWNER)]

    hub.web.post('/api/projects', json={'id': 'mine', 'name': 'Mine', 'repo': SECRET}).raise_for_status()
    assert len(told()) == 1 and 'the address of the repository of Mine' in told()[0]
    assert "end that password or token at the repository's server" in told()[0]
    kit = {'repos': [{'name': 'kit', 'address': KIT}]}
    hub.web.patch('/api/projects/mine', json=kit).raise_for_status()
    assert len(told()) == 2 and 'the address of the repository kit of Mine' in told()[1]
    plain = {'repo': CLEAN, 'repos': [{'name': 'kit', 'address': KIT_CLEAN}], 'about': 'More'}
    hub.web.patch('/api/projects/mine', json=plain).raise_for_status()
    asks.tell_sign_ins(hub.store)
    assert len(told()) == 2 and not hub.store.all('SELECT * FROM marks')
    for table in ('asks', 'activity', 'marks', 'projects'):
        assert 'TOKEN' not in str(hub.store.all(f'SELECT * FROM {table}'))  # noqa: S608 - names from here
    assert 'sign_in' in spoken.SAYS


def test_an_agent_that_adds_a_project_with_a_sign_in_makes_the_owner_hear_it(
    store: Store, address: str
) -> None:
    key = make_key(store, 'agent', 'laptop')
    use(address, key, 'create_project', id='mine', name='Mine', about='', repo=SECRET)
    assert [one['says'] for one in asks.waiting(store, OWNER)] == ['sign_in']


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
    old.run('PRAGMA user_version = 0')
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


def held(folder: Path, repo: str = SECRET) -> Store:
    """A database as a version before this rule left it."""
    old = Store(folder)
    for id in ('mine', 'other'):
        projects.create(old, OWNER, id, id.title(), '', '', {'prefix': id[0].upper()})
    old.set('projects', {'id': 'mine'}, repo=repo)
    old.run('PRAGMA user_version = 0')
    return old


@pytest.mark.parametrize('given', ODD)
def test_an_odd_address_a_database_holds_is_cleaned_too(given: str, tmp_path: Path) -> None:
    held(tmp_path / 'data', given).close()
    new = Store(tmp_path / 'data')
    assert projects.get(new, 'mine')['repo'] == ODD[given]
    asks.tell_sign_ins(new)
    assert len(asks.waiting(new, OWNER)) == 1
    new.close()


def test_the_owner_hears_at_the_first_start_what_was_cleaned_and_not_again(tmp_path: Path) -> None:
    held(tmp_path / 'data').close()
    Store(tmp_path / 'data').close()  # another program of Kairos may open it before the hub does
    for _ in range(2):
        store = Store(tmp_path / 'data')
        hub_.make_hub(hub_.Settings(data=tmp_path / 'data', address=''), store)
        (one,) = asks.waiting(store, OWNER)
        assert one['project'] == 'mine' and 'Kairos took it out' in one['question']
        assert not re.search('TOKEN|github', json.dumps(one))
        store.close()


def test_what_sessions_said_is_cleaned_by_that_very_address_in_that_project(tmp_path: Path) -> None:
    odd = 'https://me:TO"KEN@github.com/me/private.git'
    old = held(tmp_path / 'data', odd)
    said = f'Cloned {odd} and https://me:OTHER@github.com/me/x'
    for project in ('mine', 'other'):
        old.add('sessions', id=project, project=project, machine='box', state='ended', said=said, started=1,
                updated=1)  # fmt: skip
        old.add('session_log', session=project, kind='said', text=said, at=1)
        old.add('activity', project=project, kind='end', text=said, words=said, names={'called': said},
                by='builder', at=1)  # fmt: skip
    old.close()
    new = Store(tmp_path / 'data')
    cleaned = f'Cloned {CLEAN} and https://me:OTHER@github.com/me/x'
    for project, now in (('mine', cleaned), ('other', said)):
        assert new.one('SELECT said FROM sessions WHERE id = ?', project) == {'said': now}
        assert new.one('SELECT text FROM session_log WHERE session = ?', project) == {'text': now}
        wanted = {'text': now, 'words': now, 'names': {'called': now}}
        asked = "SELECT text, words, names FROM activity WHERE kind = 'end' AND project = ?"
        assert new.one(asked, project) == wanted
    new.close()


def holds_it(folder: Path) -> bool:
    return any(b'TOKEN' in one.read_bytes() for one in folder.iterdir() if one.is_file())


def deleted_too(folder: Path) -> None:
    """Beside the address, text that was deleted: the file keeps it in pages nothing uses any more."""
    old = held(folder)
    old.run('PRAGMA secure_delete = OFF')
    for _ in range(50):
        old.add('session_log', session='gone', kind='said', text=SECRET * 200, at=1)
    old.run('DELETE FROM session_log')
    old.close()
    assert holds_it(folder)


def test_the_file_is_written_anew_so_nothing_deleted_stays_in_it(tmp_path: Path) -> None:
    deleted_too(tmp_path / 'data')
    Store(tmp_path / 'data').close()
    assert not holds_it(tmp_path / 'data')


def test_when_another_program_was_in_the_way_the_next_start_writes_it_anew(tmp_path: Path) -> None:
    deleted_too(tmp_path / 'data')
    other = sqlite3.connect(tmp_path / 'data' / 'kairos.sqlite', isolation_level=None)
    other.execute('BEGIN')
    other.execute('SELECT COUNT(*) FROM projects').fetchall()
    new = Store(tmp_path / 'data')
    assert projects.get(new, 'mine')['repo'] == CLEAN
    new.close()
    other.close()
    Store(tmp_path / 'data').close()
    assert not holds_it(tmp_path / 'data')


# What checks on main kept under the key main made of an address: a sign-in with a / in it stays in that key


def known(**kept: Any) -> dict[str, Any]:
    """What checks.py keeps of one check of a repository."""
    return {
        'jobs': {},
        'ticket': '',
        'fails': False,
        'told': [],
        'unnamed': [],
        'seen': [],
        'from': 0,
        **kept,
    }


def leaks(folder: Path, word: str) -> bool:
    """Whether a file of the database holds this word in any letters: the key is kept in small letters."""
    return any(word.lower().encode() in one.read_bytes().lower() for one in folder.iterdir() if one.is_file())


# An address as it was given, the key main made of it, and the key the address has now.
KEYS = [
    ('https://me:SEC/RETTOK@github.com/me/ee', 'me/sec/rettok@github.com/me/ee', 'github.com/me/ee'),
    ('https://me:TOKEN@github.com/me/private.git', 'github.com/me/private', 'github.com/me/private'),
    ('https://me:TO/KEN/X@github.com/me/p', 'me/to/ken/x@github.com/me/p', 'github.com/me/p'),
]


@pytest.mark.parametrize('given, made, now', KEYS)
def test_checks_kept_under_the_key_with_a_sign_in_are_moved_and_nothing_of_it_stays(
    given: str, made: str, now: str, tmp_path: Path
) -> None:
    old = held(tmp_path / 'data', given)
    old.add('main_checks', project='mine', repo=made, name='ci.yml', data=known(seen=['1.1'], ticket='T-9'))
    old.add('main_looks', project='mine', repo=made, machine='box', why='', at=1)
    old.close()
    new = Store(tmp_path / 'data')
    assert new.all('SELECT repo, name, data FROM main_checks WHERE project = ?', 'mine') == [
        {'repo': now, 'name': 'ci.yml', 'data': known(seen=['1.1'], ticket='T-9')}
    ]
    assert new.all('SELECT repo, machine, why, at FROM main_looks WHERE project = ?', 'mine') == [
        {'repo': now, 'machine': 'box', 'why': '', 'at': 1}
    ]
    new.close()
    assert not leaks(tmp_path / 'data', 'rettok') and not leaks(tmp_path / 'data', 'to/ken')


def test_a_row_under_the_clean_key_already_is_joined_with_the_moved_one(tmp_path: Path) -> None:
    given, made, now = KEYS[0]
    old = held(tmp_path / 'data', given)
    earlier = known(seen=['1.1'], ticket='T-9', told=[['ci', 'a']])
    later = known(seen=['2.1'], told=[['ci', 'a'], ['ci', 'b']])
    earlier['jobs'] = {'test': {'order': [1, 1], 'failed': True}}
    later['jobs'] = {'test': {'order': [2, 1], 'failed': False}, 'lint': {'order': [2, 1], 'failed': True}}
    old.add('main_checks', project='mine', repo=made, name='ci.yml', data=earlier)
    old.add('main_checks', project='mine', repo=now, name='ci.yml', data=later)
    old.add('main_looks', project='mine', repo=made, machine='box', why='', at=1)
    old.add('main_looks', project='mine', repo=now, machine='box', why='no_key', at=5)
    old.add('main_looks', project='mine', repo=made, machine='other', why='', at=7)
    old.close()
    new = Store(tmp_path / 'data')
    (row,) = new.all('SELECT repo, data FROM main_checks WHERE project = ?', 'mine')
    assert row['repo'] == now
    assert row['data']['ticket'] == 'T-9'  # the finding made first stays the one
    assert row['data']['seen'] == ['1.1', '2.1'] and row['data']['told'] == [['ci', 'a'], ['ci', 'b']]
    assert row['data']['jobs'] == {'test': {'order': [2, 1], 'failed': False}, 'lint': later['jobs']['lint']}
    assert row['data']['fails'] is True
    looks = new.all('SELECT machine, why, at FROM main_looks WHERE project = ? ORDER BY machine', 'mine')
    assert looks == [{'machine': 'box', 'why': 'no_key', 'at': 5}, {'machine': 'other', 'why': '', 'at': 7}]
    new.close()
    assert not leaks(tmp_path / 'data', 'rettok')


def test_a_second_start_after_the_move_changes_nothing_in_those_tables(tmp_path: Path) -> None:
    given, made, _ = KEYS[0]
    old = held(tmp_path / 'data', given)
    old.add('main_checks', project='mine', repo=made, name='ci.yml', data=known())
    old.close()
    Store(tmp_path / 'data').close()
    db = sqlite3.connect(tmp_path / 'data' / 'kairos.sqlite', isolation_level=None)
    did: list[str] = []
    db.set_trace_callback(did.append)
    address_.clean(db)
    assert not [one for one in did if one.split()[0] in ('INSERT', 'UPDATE', 'DELETE', 'VACUUM')]
    db.close()


def test_a_second_start_searches_and_writes_nothing_again(tmp_path: Path) -> None:
    held(tmp_path / 'data').close()
    Store(tmp_path / 'data').close()
    db = sqlite3.connect(tmp_path / 'data' / 'kairos.sqlite', isolation_level=None)
    did: list[str] = []
    db.set_trace_callback(did.append)
    address_.clean(db)
    assert did == ['BEGIN IMMEDIATE', 'PRAGMA user_version', 'SELECT id, repo, repos FROM projects', 'COMMIT']
    # An older version that ran in between can have put one back.
    db.execute("UPDATE projects SET repo = ? WHERE id = 'mine'", (SECRET,))
    address_.clean(db)
    assert db.execute("SELECT repo FROM projects WHERE id = 'mine'").fetchone()[0] == CLEAN
    db.close()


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
