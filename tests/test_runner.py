"""The whole way: a hub on a real port, a runner, git, and a program in Claude's place."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from conftest import Floor, git, until

from kairos import __version__, asks, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines as floor_machines
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.runner import config, workspace
from kairos.runner.run import FULL_AGAIN, Runner, plain
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store
from kairos.who import OWNER, make_key, who_has


def test_a_machine_shows_its_own_name_and_plan(go: Callable[..., Floor]) -> None:
    place = floor_machines.machines(go().store)[0]
    assert (place['id'], place['name'], place['kind'], place['on']) == ('box', 'Big Box', 'server', True)
    (line,) = place['report']['plan']
    assert {k: line[k] for k in ('title', 'percent', 'resets')} == {
        'title': 'Current week (all models)', 'percent': 78, 'resets': 'Dec 18, 2am (UTC)',
    }  # fmt: skip
    assert type(line['reset_at']) is int  # the year is the one nearest to the day the test runs
    assert place['report']['agents'] == ['claude-code']
    assert place['report']['signed_in_until'] == 1893456000


@pytest.mark.usefixtures('asked_before')
def test_a_ticket_is_built_in_a_folder_and_branch_of_its_own(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(
        it.store, OWNER, 'thing', 'Make it blue', key='T-1', body='All of it.', done_when='It is blue.'
    )
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1', words='Softly.')['id']
    assert tickets.get(it.store, 'thing', 'T-1')['session'] == id
    one = it.reaches(id, 'ended')

    folder = it.root / 'thing' / 'work' / 'story--T-1'
    assert (one['folder'], one['cost']) == (str(folder), 0.5)
    assert git(folder, 'branch', '--show-current') == 'story/T-1'
    for part in ('Make it blue', 'All of it.', 'Done when: It is blue.', 'Softly.'):
        assert part in one['said']
    assert 'Bash make check' in it.lines(id)

    seen = it.started()[0]
    assert seen['folder'] == str(folder)
    assert not {'ANTHROPIC_API_KEY', 'CLAUDECODE'} & set(seen['env'])
    args = seen['args']
    assert args[args.index('--session-id') + 1] == id
    assert args[args.index('--permission-mode') + 1] == 'auto'
    assert '--strict-mcp-config' in args
    assert not [a for a in args if 'dangerously' in a]

    # Its turn is over: the ticket is free for the next role, and its key is dead.
    assert tickets.get(it.store, 'thing', 'T-1')['session'] is None
    assert it.store.all('SELECT id FROM keys WHERE session = ? AND revoked = 0', id) == []


@pytest.mark.usefixtures('asked_before')
def test_the_owner_answers_a_permission_question(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'please ask', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    ask = until(lambda: asks.waiting(it.store, OWNER))[0]
    assert (ask['question'], ask['advice']) == ('May builder T-1 use Bash?', 'rm -r old')
    assert it.session(id)['state'] == 'waiting'
    asks.answer(it.store, OWNER, ask['id'], 'Deny')
    assert it.reaches(id, 'ended')['said'] == 'permission: deny'


@pytest.mark.usefixtures('asked_before')
def test_a_question_keeps_the_session_until_the_answer(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    ask = asks.add(it.store, OWNER, 'thing', 'Which blue?', session=id, ticket='T-1')
    assert it.reaches(id, 'waiting')['waiting'] == 'Which blue?'
    assert tickets.get(it.store, 'thing', 'T-1')['session'] == id
    asks.answer(it.store, OWNER, ask['id'], 'Navy')
    floor_orchestrator.say(it.store, OWNER, id, 'Navy')
    assert it.reaches(id, 'ended')['said'] == 'heard: Navy'
    assert len(it.started()) == 1


@pytest.mark.usefixtures('asked_before')
def test_a_session_that_stopped_goes_on_where_it_was(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(id, 'ended')
    floor_orchestrator.say(it.store, OWNER, id, 'One more coat')
    until(lambda: it.session(id)['said'] == 'heard: One more coat')
    first, second = it.started()
    assert first['folder'] == second['folder']
    assert second['args'][second['args'].index('--resume') + 1] == id
    assert it.reaches(id, 'ended')['cost'] == 1.0


def test_the_orchestrator_reads_only_and_stays_for_the_next_message(go: Callable[..., Floor]) -> None:
    it = go()
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'How are we doing?')
    until(lambda: len(floor_orchestrator.thread(it.store, OWNER, 'thing')) == 2)
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'Go on.')
    until(lambda: len(floor_orchestrator.thread(it.store, OWNER, 'thing')) == 4)
    said = [(m['who'], m['text']) for m in floor_orchestrator.thread(it.store, OWNER, 'thing')]
    assert [who for who, _ in said] == ['you', 'orchestrator'] * 2
    assert said[1][1].startswith('heard: Kairos | ') and said[1][1].endswith(':\nHow are we doing?')
    assert said[3][1].endswith(':\nGo on.')
    args = it.started()[0]['args']
    assert len(it.started()) == 1
    assert not {'Bash', 'Edit', 'Write'} & set(args[args.index('--tools') + 1].split(','))
    one = floor_orchestrator.orchestrator(it.store, 'thing')
    assert one is not None
    it.reaches(one['id'], 'idle')


def test_where_the_app_shows_a_session_reaches_the_hub(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'please show', key='T-1')
    one = it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    assert (one['address'], one['seen_as']) == ('https://app.example/s1', 'Thing - Builder - T-1')


def test_a_crash_is_told_on_the_ticket(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'please crash', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    assert 'out of memory' in it.reaches(id, 'failed')['waiting']
    ticket = tickets.full(it.store, OWNER, 'thing', 'T-1')
    assert ticket['session'] is None
    assert 'out of memory' in ticket['activity'][0]['text']


def test_a_machine_works_only_on_what_its_owner_allows(go: Callable[..., Floor]) -> None:
    it = go(repos=('github.com/me/*',))
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    with pytest.raises(Refused, match='Big Box does not take this project'):
        floor_sessions.start(it.store, OWNER, 'thing', 'T-1')
    with it.store.change():  # the runner keeps to it too, also when the hub does not know what it allows
        told = {**floor_machines.machines(it.store)[0]['report'], 'repos': None}
        it.store.set('machines', {'id': 'box'}, report=told)
        id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    assert 'may not work on' in it.reaches(id, 'failed')['waiting']
    assert it.started() == []
    assert not (it.root / 'thing').exists()


def test_stop_ends_the_program(go: Callable[..., Floor]) -> None:
    it = go()
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'Hello')
    id = until(lambda: floor_orchestrator.orchestrator(it.store, 'thing'))['id']
    it.reaches(id, 'idle')
    process = it.runner.running[id]._process
    floor_sessions.stop(it.store, OWNER, id)
    it.reaches(id, 'ended')
    assert process.poll() is not None


def test_a_full_machine_and_a_machine_that_is_off_take_nothing(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.add(store, OWNER, project, 'Two', key='T-2')
    with pytest.raises(Refused, match='No machine with claude-code is on'):
        floor_sessions.start(store, OWNER, project, 'T-1')
    floor_sessions.hello(store, 'box', {'name': 'Big Box', 'room': 1, 'agents': ['claude-code']})
    floor_sessions.start(store, OWNER, project, 'T-1')
    with pytest.raises(Refused, match='Big Box is full'):
        floor_sessions.start(store, OWNER, project, 'T-2')
    assert tickets.get(store, project, 'T-2')['state'] == 'idea'
    store.run('UPDATE machines SET seen = seen - 120')
    with pytest.raises(Refused, match='Big Box is off'):
        floor_sessions.start(store, OWNER, project, 'T-2', machine='box')


def test_after_a_restart_the_work_goes_on(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    about = {'agents': ['claude-code']}
    floor_sessions.hello(store, 'box', about)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    assert [j['kind'] for j in floor_jobs.take(store, 'box')] == ['start']
    assert floor_jobs.take(store, 'box') == []
    floor_sessions.hello(store, 'box', about)  # it went down before it said the job was done
    jobs = floor_jobs.take(store, 'box')
    assert [j['kind'] for j in jobs] == ['start']
    floor_jobs.finished(store, 'box', jobs[0]['id'])
    floor_sessions.heard(store, 'box', id, {'state': 'working'})
    floor_sessions.hello(store, 'box', about)
    assert [(j['kind'], j['text']) for j in floor_jobs.take(store, 'box')] == [('say', shared.RESTARTED)]


def test_one_machine_cannot_speak_for_another(store: Store, address: str, project: str) -> None:
    floor_sessions.hello(store, 'box', {'agents': ['claude-code']})
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    other = {'Authorization': f'Bearer {make_key(store, "machine", "other")}'}
    floor_machines.check_version(store, 'other', {'runner': __version__})
    for path in (f'sessions/{id}', f'sessions/{id}/key'):
        answer = httpx.post(f'{address}/api/runner/{path}', json={'state': 'ended'}, headers=other)
        assert answer.status_code == 403
    assert shared.session(store, id)['state'] == 'queued'


@pytest.mark.parametrize('has', ['0.1.0', __version__ + '1', ''])
def test_a_runner_with_another_version_gets_no_work(
    store: Store, address: str, project: str, has: str
) -> None:
    """The page still shows which version it has, and it does not count as on."""
    key = {'Authorization': f'Bearer {make_key(store, "machine", "box")}'}
    about = {'name': 'Box', 'agents': ['claude-code'], **({'runner': has} if has else {})}
    hello = httpx.post(f'{address}/api/runner/hello', json=about, headers=key)
    assert (
        hello.status_code == 409 and __version__ in hello.json()['said'] and 'uv tool upgrade' in hello.text
    )
    for path in ('report', 'take', 'jobs/x', 'sessions/x', 'sessions/x/key'):
        assert httpx.post(f'{address}/api/runner/{path}', json=about, headers=key).status_code == 409, path
    (box,) = floor_machines.machines(store)
    assert (box['on'], bool(box['refused']), box['report'].get('runner', '')) == (
        False,
        True,
        has,
    )  # refused, not on
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    with pytest.raises(Refused, match='No machine'):
        floor_sessions.start(store, OWNER, project, 'T-1')

    httpx.post(
        f'{address}/api/runner/hello', json={**about, 'runner': __version__}, headers=key
    ).raise_for_status()
    assert floor_sessions.start(store, OWNER, project, 'T-1')['machine'] == 'box'


def test_sessions_opened_by_hand_are_seen_and_go_again(store: Store) -> None:
    projects.create(store, OWNER, 'thing', 'Thing', '', 'git@github.com:me/thing.git')
    one = {'id': 'abc', 'name': 'mine', 'state': 'working', 'repo': 'github.com/me/thing', 'started': 5.0}
    floor_sessions.report(store, 'box', {'sessions': [one]})
    found = floor_sessions.sessions(store, OWNER, 'thing')
    assert [(s['name'], s['ours'], s['state']) for s in found] == [('mine', 0, 'working')]
    with pytest.raises(Refused, match='did not start that session'):
        floor_sessions.stop(store, OWNER, 'abc')
    floor_sessions.report(store, 'box', {'sessions': []})
    assert shared.session(store, 'abc')['state'] == 'ended'


def test_joining_writes_a_file_only_its_owner_reads(tmp_path: Path) -> None:
    path = tmp_path / 'deep' / 'runner.toml'
    key = 'kairos_machine_one'
    config.write(path, 'https://f.example.com/', key, ['github.com/Me/*'], {'X-Door': 'o"pen'})
    told = config.read(path)
    assert (told.address, told.key, told.headers) == ('https://f.example.com', key, {'X-Door': 'o"pen'})
    assert path.stat().st_mode & 0o77 == 0
    assert told.allows('git@github.com:me/thing.git')
    assert not told.allows('https://github.com/you/thing')
    assert not told.allows('ext::sh -c evil github.com/me/x')


def test_a_job_a_runner_over_does_not_start_is_reported_as_left(
    store: Store, address: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job that needs a program, on a runner that is over: nothing starts, and the hub is told (KAI-307)."""
    key = make_key(store, 'machine', 'box')
    told = config.Config(address, key, (), name='Box', kind='server', root=tmp_path, room='3')  # type: ignore[arg-type]
    runner = Runner(told, {})
    sent: list[tuple[str, Row]] = []
    monkeypatch.setattr(runner, 'post', lambda path, body, shaped=None: sent.append((path, body)))

    def wants_a_program(job: Row) -> None:
        runner._program(job['session'], lambda: pytest.fail('a program starts on a runner that is over'))

    runner._kinds['say'] = wants_a_program
    runner.over.set()
    runner.do({'id': 'job-1', 'kind': 'say', 'session': 'sess-1', 'text': 'Hello', 'taken': 5.5})
    assert sent == [('jobs/job-1', {'left': 5.5})]  # the stamp of the take it leaves


def test_the_log_says_why_the_factory_refuses_what_a_machine_says(
    store: Store, address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = make_key(store, 'machine', 'box')
    told = config.Config(address, key, (), name='Box', kind='server', root=tmp_path, room='3')  # type: ignore[arg-type]
    runner = Runner(told, {})
    thread = threading.Thread(target=runner.run)
    thread.start()
    said = ''
    try:

        def heard() -> bool:
            nonlocal said
            said += capsys.readouterr().out
            # Not just any line: a job that a runner of an earlier test still had in hand writes here too.
            return 'has the wrong type: room.' in said

        until(heard)
    finally:
        runner.over.set()
        thread.join(30)
    assert 'has the wrong type: room.' in said
    assert 'does not answer' not in said
    with pytest.raises(httpx.HTTPStatusError) as no:  # the same for a report later on
        runner.report()
    assert 'has the wrong type: room.' in plain(no.value)


def test_a_key_belongs_to_one_session(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', {'agents': ['claude-code']})
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    old = floor_sessions.new_key(store, 'box', id)
    new = floor_sessions.new_key(store, 'box', id)
    assert who_has(store, old) is None
    who = who_has(store, new)
    assert who is not None
    assert (who.project, who.session) == (project, id)


def test_the_owner_sees_what_is_on_a_branch(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    folder = it.root / 'thing' / 'work' / 'story--T-1'
    (folder / 'README.md').write_text('# Blue thing\n')
    git(folder, 'commit', '-q', '-a', '-m', 'Blue')
    (folder / 'README.md').write_text('# Navy thing\n')
    it.runner.report()
    branch = floor_machines.branches(it.store, OWNER, 'thing')[0]
    assert (branch['name'], branch['ticket'], branch['ahead'], branch['behind']) == ('story/T-1', 'T-1', 1, 0)
    assert branch['files'] == ['README.md']
    assert (branch['places'][0]['dirty'], branch['places'][0]['remote']) == (True, False)


def test_a_branch_without_shared_history_hides_no_other(repo: Path, tmp_path: Path) -> None:
    first = tmp_path / 'first'
    git(first, 'checkout', '-q', '-b', 'story/new')
    git(first, 'commit', '-q', '-m', 'New', '--allow-empty')
    git(first, 'checkout', '-q', '--orphan', 'old-start')
    git(first, 'commit', '-q', '-m', 'Another beginning', '--allow-empty')
    git(first, 'push', '-q', str(repo), 'story/new', 'old-start')
    spaces = Workspaces(tmp_path / 'work')
    spaces.refresh('thing', str(repo))
    found = {b['name']: b for b in spaces.branches('thing', 'main')}
    assert found['story/new']['ahead'] == 1
    assert found['old-start']['files'] == []


def test_a_machine_tells_the_subjects_of_a_branchs_own_commits(repo: Path, tmp_path: Path) -> None:
    first = tmp_path / 'first'
    git(first, 'checkout', '-q', '-b', 'group/T-1')
    for subject in ('T-1 One', 'T-2 Two'):
        git(first, 'commit', '-q', '-m', subject, '--allow-empty')
    git(first, 'push', '-q', str(repo), 'group/T-1')
    spaces = Workspaces(tmp_path / 'work')
    spaces.refresh('thing', str(repo))
    found = {b['name']: b for b in spaces.branches('thing', 'main')}
    assert found['group/T-1']['subjects'] == [
        'T-2 Two',
        'T-1 One',
    ]  # by these a group is seen named (KAI-319)


def test_a_machine_reaches_a_repository_its_own_way(repo: Path, tmp_path: Path) -> None:
    given = 'https://git.invalid/someone/thing.git'
    spaces = Workspaces(tmp_path / 'work', {'https://git.invalid/someone/': f'{repo.parent}/'})
    folder = spaces.for_branch('thing', given.replace('thing.git', repo.name), 'main', 'story/T-1')
    assert git(folder, 'config', 'remote.origin.url').startswith('https://git.invalid/')
    git(folder, 'commit', '-q', '-m', 'Work', '--allow-empty')
    git(folder, 'push', '-q', 'origin', 'story/T-1')  # as a session does, with plain git
    assert 'story/T-1' in git(repo, 'branch', '--list', 'story/T-1')


def test_the_push_check_asks_the_address_of_the_hub_not_the_clones_origin(
    go: Callable[..., Floor], repo: Path
) -> None:
    """The check asks the repository the hub gave. A session that changes the push address of the clone's
    `origin` changes nothing the check says, and the check sends nothing."""
    it = go()
    it.runner._fetched.clear()
    it.runner.report()
    it.runner.report()
    assert _setup(it)['thing'] == {'fetch': '', 'push': ''}
    git(it.root / 'thing' / 'main', 'remote', 'set-url', '--push', 'origin', str(repo.parent / 'nowhere.git'))
    it.runner._fetched.clear()
    it.runner.report()
    it.runner.report()
    assert _setup(it)['thing'] == {'fetch': '', 'push': ''}
    assert not git(repo, 'branch', '--list', 'kairos/try')  # trying sends nothing


def test_the_setup_check_tries_the_push_as_a_session_does(go: Callable[..., Floor], repo: Path) -> None:
    """What the settings page says a session can push is tried with what a session is given: here only the
    session's list breaks the push, so the page must say so."""
    broken = {
        'GIT_CONFIG_COUNT': '1',
        'GIT_CONFIG_KEY_0': f'url.{repo.parent}/nowhere-made-up/.pushInsteadOf',
        'GIT_CONFIG_VALUE_0': str(repo),
    }
    it = go(environment=broken)
    it.runner._fetched.clear()
    it.runner.report()
    it.runner.report()
    assert _setup(it)['thing']['push'] and not _setup(it)['thing']['fetch']


def _setup(it: Floor) -> Row:
    return next(m['report']['setup'] for m in floor_machines.machines(it.store) if m['report'].get('setup'))


def test_a_finished_folder_goes_only_when_nothing_is_lost(
    go: Callable[..., Floor], repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)  # its folder was handed out long ago
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    folder = it.root / 'thing' / 'work' / 'story--T-1'
    spaces = it.runner.spaces
    (folder / 'README.md').write_text('# Blue thing\n')
    assert spaces.tidy('thing', ['story/T-1']) == []  # not committed
    git(folder, 'commit', '-q', '-a', '-m', 'Blue')
    assert spaces.tidy('thing', ['story/T-1']) == []  # not in the repository yet
    git(folder, 'push', '-q', 'origin', 'story/T-1')
    assert spaces.tidy('thing', ['story/T-1']) == []  # pushed, but the runner has not fetched since
    spaces.refresh('thing', str(repo))  # what every round of the runner does before it tidies
    assert spaces.tidy('thing', []) == []  # the ticket is still open
    assert folder.exists()
    assert spaces.tidy('thing', ['story/T-1']) == ['story/T-1']
    assert not folder.exists()


def test_a_report_too_large_for_the_factory_goes_without_its_files(
    store: Store,
    address: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Thousands of branches, each with its files, can be more than the factory takes. The machine still
    reports without the files, and says why once; a report too large even so is refused in one sentence."""
    key = make_key(store, 'machine', 'box')
    told = config.Config(address, key, (), name='Box', kind='server', root=tmp_path, room='3')  # type: ignore[arg-type]
    runner = Runner(told, {})
    monkeypatch.setattr(runner, '_branches', lambda: {'thing': [{'name': 'story/T-1', 'files': ['a.py']}]})
    sent: list[Row] = []
    limit = {'files': True, 'all': False}

    def factory(path: str, told: Row, shaped: Callable[[object], bool]) -> Row:
        sent.append(told)
        files = [b.get('files') for rows in told['branches'].values() for b in rows]
        if limit['all'] or (limit['files'] and files != [None]):
            too = httpx.Response(
                413, json={'said': 'That is too large'}, request=httpx.Request('POST', address)
            )
            raise httpx.HTTPStatusError('too large', request=too.request, response=too)
        return {'repos': []}

    monkeypatch.setattr(runner, 'post', factory)
    runner.report()  # the full one is refused: the report goes without its files, and that is said
    assert [b.get('files', 'left out') for b in sent[1]['branches']['thing']] == ['left out']  # not as none
    assert 'too large for the factory' in capsys.readouterr().out
    runner.report()  # within the while the full one is not tried again
    later = [b.get('files', 'left out') for told in sent[2:] for b in told['branches']['thing']]
    assert later == ['left out']
    assert len(sent) == 3
    runner._lean_since = time.monotonic() - FULL_AGAIN - 1  # the while is over: the full one is tried again
    limit['files'] = False
    runner.report()
    assert sent[-1]['branches']['thing'][0]['files'] == ['a.py']
    limit['all'] = True  # too large even without the files
    runner._lean_since = None
    with pytest.raises(Refused, match='too large for the factory, even without its files'):
        runner.report()
