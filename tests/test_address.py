"""No password or token in a repository's address is kept, shown or handed out by the hub."""

import json
import re
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from conftest import Hub, git
from test_agents_door import PLUGIN, use

import kairos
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


def test_the_hub_takes_the_sign_in_off_before_it_looks_a_repository_up(
    store: Store, address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects.create(store, OWNER, 'mine', 'Mine', '', CLEAN)
    key = make_key(store, 'agent', 'laptop')
    seen: list[str] = []
    real = projects.repo_key
    monkeypatch.setattr(projects, 'repo_key', lambda url: seen.append(url) or real(url))
    assert use(address, key, 'project', repo=SECRET)['id'] == 'mine'
    query = urllib.parse.urlencode({'repo': SECRET})
    ask = urllib.request.Request(  # noqa: S310 - the test's own hub, on plain http
        f'{address}/api/agent/project?{query}', headers={'Authorization': f'Bearer {key}'}
    )
    with urllib.request.urlopen(ask) as answer:  # noqa: S310
        assert json.loads(answer.read())['id'] == 'mine'
    assert seen and not [one for one in seen if 'TOKEN' in one]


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


def test_what_sessions_said_is_cleaned_wherever_a_sign_in_stands_in_it(tmp_path: Path) -> None:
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
    cleaned = f'Cloned {CLEAN} and https://github.com/me/x'
    for project in ('mine', 'other'):
        assert new.one('SELECT said FROM sessions WHERE id = ?', project) == {'said': cleaned}
        assert new.one('SELECT text FROM session_log WHERE session = ?', project) == {'text': cleaned}
        wanted = {'text': cleaned, 'words': cleaned, 'names': {'called': cleaned}}
        asked = "SELECT text, words, names FROM activity WHERE kind = 'end' AND project = ?"
        assert new.one(asked, project) == wanted
    new.close()


def test_an_address_without_a_scheme_told_to_a_session_is_cleaned_even_if_the_project_lost_it(
    tmp_path: Path,
) -> None:
    # Without :// the sign-in is no sign-in in running text: only the words a session was told take it out.
    told = 'You work in the repository gone: me:TOKEN@github.com/me/gone.git\nAsk me@example.com'
    kept = 'You work in the repository kit: github.com/me/kit.git'
    old = held(tmp_path / 'data')
    old.add('jobs', id='j1', machine='box', kind='start', payload={'prompt': told}, created=1)
    old.add('jobs', id='j2', machine='box', kind='start', payload={'prompt': kept}, created=2)
    old.close()
    new = Store(tmp_path / 'data')
    prompts = {row['id']: row['payload']['prompt'] for row in new.all('SELECT id, payload FROM jobs')}
    assert prompts == {
        'j1': 'You work in the repository gone: github.com/me/gone.git\nAsk me@example.com',
        'j2': kept,
    }
    new.close()


# Found by its form, not by the addresses a project has now: an @ that is no sign-in stays as it is.
TEXT_AS_IT_IS = [
    'Mail me@example.com or bob@example.org',
    'git@github.com:me/private.git and ssh://git@github.com/me/private.git',
    'See https://github.com/@me/private and https://example.com/a@b.com',
    'Cloned https://github.com/me/private.git by me, with a@b.c',
    'Used 50% of the quota, mail me@example.com about 100% done',
    'Cloned https://github.com/me/a%20b.git by me, at 50% off',
    'See https://github.com/me/private/issues/5%40 and https://example.com/%2F@x',
]
TEXT_SIGNED_IN = {
    'Cloned https://me:TOKEN@github.com/me/private.git now': 'Cloned https://github.com/me/private.git now',
    'Cloned https://me:T%40K@github.com/me/private.git now': 'Cloned https://github.com/me/private.git now',
    'at https://me:TO%2FKEN%3Fx@github.com/me/private now': 'at https://github.com/me/private now',
    'at https://me:TOK%25EN@github.com/me/private now': 'at https://github.com/me/private now',
    'at https://me:TO/KEN@github.com/me/private.git now': 'at https://github.com/me/private.git now',
    'at https://TOKEN@github.com/me/private now': 'at https://github.com/me/private now',
    'at git://me:TOKEN@github.com/me/private now': 'at git://github.com/me/private now',
    'mail me@example.com at https://me:TOKEN@github.com/me/x now': (
        'mail me@example.com at https://github.com/me/x now'
    ),
}  # fmt: skip


@pytest.mark.parametrize('text', TEXT_AS_IT_IS)
def test_text_with_an_at_that_is_no_sign_in_stays_as_it_is(text: str) -> None:
    assert address_._without_sign_in(text) == text


@pytest.mark.parametrize('text, cleaned', TEXT_SIGNED_IN.items())
def test_a_sign_in_in_text_is_taken_out_by_its_form(text: str, cleaned: str) -> None:
    assert address_._without_sign_in(text) == cleaned


def test_a_sign_in_whose_rest_is_not_written_plainly_is_left_as_it_is() -> None:
    # Taken out, the rest would hold `..`, which is_plain refuses: so the text stays, and is not guessed at.
    text = 'at https://me:TOKEN@github.com/../x now'
    assert address_._without_sign_in(text) == text


def test_a_json_value_is_cleaned_inside_its_strings_only(tmp_path: Path) -> None:
    value = json.dumps({'prompt': f'Clone {SECRET} "now"', 'mail': 'me@example.com'})
    assert address_._taken_out(value, True) == json.dumps(
        {'prompt': f'Clone {CLEAN} "now"', 'mail': 'me@example.com'}
    )
    assert (
        address_._taken_out('not json at all https://me:TO@github.com/x', True)
        == 'not json at all https://github.com/x'
    )
    assert address_._taken_out(json.dumps({'mail': 'me@example.com'}), True) is None


def test_an_address_with_a_space_around_it_is_refused_and_the_words_say_so(store: Store) -> None:
    with pytest.raises(Refused, match='Take the spaces off the start and the end'):
        projects.create(store, OWNER, 'mine', 'Mine', '', '  https://github.com/me/demo.git  ')
    with pytest.raises(Refused, match='no password or token'):
        projects.create(store, OWNER, 'mine', 'Mine', '', 'https://github.com/me/demo one.git')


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


# What checks on main kept under a key with a sign-in: no address a project has now has that key, so it goes.
# The finding a check made stays known under the clean key, when that key is the one listing of the repo.

SLASH = 'https://me:SEC/RETTOK@github.com/me/ee'
MADE = 'me/sec/rettok@github.com/me/ee'  # the key main made of it
CLEAN_KEY = 'github.com/me/ee'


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


OLD_CHECKS = (
    'CREATE TABLE main_checks (project TEXT NOT NULL, repo TEXT NOT NULL, name TEXT NOT NULL,'
    ' data TEXT NOT NULL, PRIMARY KEY (project, repo, name))',
    'CREATE TABLE main_looks (project TEXT NOT NULL, repo TEXT NOT NULL, machine TEXT NOT NULL,'
    ' why TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (project, repo, machine))',
)


def held_old(folder: Path, repo: str = SECRET) -> Store:
    """A database as 662cc5c left it: the two tables of the checks of main are in it, to hold rows."""
    old = held(folder, repo)
    for sql in OLD_CHECKS:
        old.run(sql)
    return old


@pytest.mark.parametrize(
    ('kind', 'repo', 'cleaned'),
    [
        ('empty', SECRET, None),
        ('this_version', SECRET, CLEAN),
        ('662cc5c_with_rows', SLASH, 'https://github.com/me/ee'),
    ],
)
def test_a_database_without_the_checks_of_main_or_with_them_starts_twice_and_loses_the_sign_in(
    tmp_path: Path, kind: str, repo: str, cleaned: str | None
) -> None:
    # This version has no tables of the checks of main: their clean is skipped, so nothing fails on a start.
    if kind == 'empty':
        Store(tmp_path / 'data').close()
    elif kind == 'this_version':
        held(tmp_path / 'data', repo).close()
    else:
        old = held_old(tmp_path / 'data', repo)
        old.add('main_checks', project='mine', repo=MADE, name='ci.yml', data=known(ticket='T-9'))
        old.add('main_looks', project='mine', repo=MADE, machine='box', why='', at=1)
        old.close()
    for _ in range(2):
        new = Store(tmp_path / 'data')
        if cleaned is not None:
            assert projects.get(new, 'mine')['repo'] == cleaned
        new.close()
    assert not leaks(tmp_path / 'data', 'TOKEN') and not leaks(tmp_path / 'data', 'rettok')


def test_the_address_changed_before_opening_leaves_no_key_with_the_sign_in(tmp_path: Path) -> None:
    old = held_old(tmp_path / 'data', SLASH)
    old.set(
        'projects', {'id': 'mine'}, repo='https://github.com/me/ee'
    )  # the owner changed it, then it opened
    old.add('main_checks', project='mine', repo=MADE, name='ci.yml', data=known(seen=['1.1'], ticket='T-9'))
    old.add('main_looks', project='mine', repo=MADE, machine='box', why='', at=1)
    old.close()
    new = Store(tmp_path / 'data')
    assert new.all('SELECT repo, name, data FROM main_checks WHERE project = ?', 'mine') == [
        {'repo': CLEAN_KEY, 'name': 'ci.yml', 'data': known(ticket='T-9')}
    ]
    assert new.all('SELECT * FROM main_looks WHERE project = ?', 'mine') == []
    new.close()
    assert not leaks(tmp_path / 'data', 'rettok') and not leaks(tmp_path / 'data', 'to/ken')


def test_a_repository_listed_twice_keeps_no_ticket_under_the_key_both_listings_share(tmp_path: Path) -> None:
    old = held_old(tmp_path / 'data', SLASH)
    old.set('projects', {'id': 'mine'}, repos=[{'name': 'b', 'address': 'https://github.com/me/ee'}])
    old.add('main_checks', project='mine', repo=MADE, name='ci.yml', data=known(ticket='T-9'))
    old.add('main_looks', project='mine', repo=MADE, machine='box', why='', at=1)
    old.close()
    new = Store(tmp_path / 'data')
    assert new.all('SELECT * FROM main_checks') == []
    assert new.all('SELECT * FROM main_looks') == []
    new.close()
    assert not leaks(tmp_path / 'data', 'rettok')


def test_a_row_under_the_clean_key_stays_as_it_is_and_gets_no_ticket_of_the_old_one(tmp_path: Path) -> None:
    old = held_old(tmp_path / 'data', SLASH)
    there = known(seen=['2.1'], ticket='T-5')
    old.add('main_checks', project='mine', repo=MADE, name='ci.yml', data=known(ticket='T-9'))
    old.add('main_checks', project='mine', repo=CLEAN_KEY, name='ci.yml', data=there)
    old.close()
    new = Store(tmp_path / 'data')
    assert new.all('SELECT repo, data FROM main_checks WHERE project = ?', 'mine') == [
        {'repo': CLEAN_KEY, 'data': there}
    ]
    new.close()


def test_a_row_under_a_key_a_listing_still_has_is_kept_though_it_has_an_at(tmp_path: Path) -> None:
    # An @ in the path is no sign-in, and its key is the key of a listing that is still there: nothing goes.
    odd = 'git@github.com:me/pri@vate.git'
    old = held_old(tmp_path / 'data', odd)
    old.add(
        'main_checks', project='mine', repo='github.com/me/pri@vate', name='ci.yml', data=known(ticket='T-3')
    )
    old.close()
    new = Store(tmp_path / 'data')
    assert new.all('SELECT repo, data FROM main_checks WHERE project = ?', 'mine') == [
        {'repo': 'github.com/me/pri@vate', 'data': known(ticket='T-3')}
    ]
    assert projects.get(new, 'mine')['repo'] == odd
    new.close()


def test_a_second_start_after_the_rows_are_dropped_writes_nothing_in_those_tables(tmp_path: Path) -> None:
    old = held_old(tmp_path / 'data', SLASH)
    old.add('main_checks', project='mine', repo=MADE, name='ci.yml', data=known(ticket='T-9'))
    old.close()
    Store(tmp_path / 'data').close()
    db = sqlite3.connect(tmp_path / 'data' / 'kairos.sqlite', isolation_level=None)
    did: list[str] = []
    db.set_trace_callback(did.append)
    address_.clean(db)
    assert not [one for one in did if one.split()[0] in ('INSERT', 'UPDATE', 'DELETE', 'VACUUM')]
    db.close()


def test_a_start_stopped_half_way_changes_nothing_and_the_next_one_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = held_old(tmp_path / 'data', SLASH)
    old.add('activity', project='mine', kind='end', text=f'Cloned {SLASH}', words='', names={}, by='b', at=1)
    old.add('main_checks', project='mine', repo=MADE, name='ci.yml', data=known(ticket='T-9'))
    old.close()

    def stopped(db: sqlite3.Connection) -> None:  # stopped after the texts were cleaned, before the checks
        raise RuntimeError('stopped')

    monkeypatch.setattr(address_, '_clean_checks', stopped)
    with pytest.raises(RuntimeError, match='stopped'):
        Store(tmp_path / 'data')
    db = sqlite3.connect(tmp_path / 'data' / 'kairos.sqlite')
    assert db.execute('PRAGMA user_version').fetchone()[0] == 0
    assert db.execute("SELECT text FROM activity WHERE kind = 'end'").fetchone()[0] == f'Cloned {SLASH}'
    assert db.execute('SELECT COUNT(*) FROM main_checks').fetchone()[0] == 1
    db.close()
    monkeypatch.undo()
    new = Store(tmp_path / 'data')
    assert new.one("SELECT text FROM activity WHERE kind = 'end'") == {
        'text': 'Cloned https://github.com/me/ee'
    }
    assert new.all('SELECT repo FROM main_checks') == [{'repo': CLEAN_KEY}]
    new.close()
    assert not leaks(tmp_path / 'data', 'rettok') and not leaks(tmp_path / 'data', 'to/ken')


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
def test_a_runner_still_gets_an_address_it_can_clone_over_ssh(
    given: str, kept: str, hub: Hub, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It gives git the address just as the hub says it, and its ssh knows no name of its own. A runner must
    be of the hub's own version, so it says so when it starts."""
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
    hello = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'runner': kairos.__version__}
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
