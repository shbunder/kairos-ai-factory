"""A line of the schedule that is a command (KAI-282): a stand-in project of two branches and one machine.
A line starts at its time, or when its branch has something new that passed; it runs its commands in a fresh
copy of the branch it names, from top to bottom, stopping at the first that fails; it holds its place on its
machine for its minutes; a failure is one finding with the last lines of its output; a missed line runs once;
three failures in a row wait for somebody; only the owner names a branch a line may move, and one that moved
to another commit is reported. Each rule is held by a test that fails without it."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import AGENT, REPO, Hub, git
from test_git_folders import made_project

from kairos import PROTOCOL, projects, schedule
from kairos.errors import Refused
from kairos.floor import commands, jobs, looks, sessions
from kairos.floor import scene as floor_scene
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store, now
from kairos.who import OWNER

ALLOWS = ['github.com/someone/*']
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
STEPS = 'make prove\nmake promote'


def _box(store: Store, **more: object) -> None:
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS, **more})


def _heads(store: Store, branch: str, commit: str) -> None:
    """What the machine 'box' tells of a branch: its commit, which is the server's too."""
    told: dict[str, Any] = {
        'name': 'Box',
        'agents': ['claude-code'],
        'room': 9,
        'setup': {'thing': {}},
        'branches': {
            'thing': [
                {
                    'name': branch,
                    'commit': commit,
                    'at': 1,
                    'ahead': 0,
                    'behind': 0,
                    'files': [],
                    'remote': True,
                    'pushed': True,
                    'there': None,
                    'dirty': False,
                }
            ]
        },
    }
    sessions.report(store, 'box', {**told, 'repos': ALLOWS, 'protocol': PROTOCOL})


def _line(store: Store, name: str = 'Marcel', due: float = -60, **more: object) -> Row:
    """A command line whose time has come."""
    given = {'name': name, 'commands': STEPS, 'branch': 'next', 'minutes': 60, **more}
    one = schedule.add(store, OWNER, 'thing', given)
    store.set('schedule', {'id': one['id']}, due=now() + due)
    return schedule.get(store, 'thing', one['id'])


def _run(store: Store, line: Row) -> Row | None:
    """Starts the lines that are due; returns the job of the first one started, if any."""
    started = schedule.start(store)
    return store.one('SELECT * FROM jobs WHERE id = ?', started[0]) if started else None


def _latest(store: Store) -> Row:
    return store.one("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid DESC LIMIT 1")


def _finish(
    store: Store, outcome: str, output: str = '', commit: str = 'aaa', server: Row | None = None
) -> Row:
    """The machine takes the newest command and hands in what it came to, and what it saw on the server."""
    jobs.take(store, 'box')
    job = _latest(store)
    said = {
        'success': 'The command exited with code 0.',
        'failed': 'The command exited with code 1.',
        'could not run': 'The command asked to be tried again, so it could not run.',
    }[outcome]
    jobs.finished(
        store,
        'box',
        job['id'],
        result={'outcome': outcome, 'sentence': said, 'output': output, 'commit': commit},
        server=server,
    )
    return _latest(store)


def _findings(store: Store) -> list[Row]:
    return store.all("SELECT key, state, body FROM tickets WHERE project = 'thing' AND type = 'finding'")


def _notes(store: Store, kind: str) -> list[str]:
    rows = store.all('SELECT text FROM activity WHERE kind = ? AND ticket IS NULL ORDER BY id', kind)
    return [row['text'] for row in rows]


def _the_line(store: Store) -> Row:
    (line,) = schedule.every(store, OWNER, 'thing')['lines'][:1]
    return line


def test_a_line_of_commands_takes_no_role_and_its_commands_are_checked(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='either a role or commands'):
        schedule.add(store, OWNER, 'thing', {'name': 'Both', 'role': 'docs-check', 'commands': 'make prove'})
    for wrong in (
        {'commands': '  \n '},
        {'commands': '\n'.join(f'echo {n}' for n in range(6))},
        {'commands': 'echo a\x07'},
        {'branch': '../escape'},
        {'moves': 'a..b'},
        {'starts': 'soon'},
        {'look': 'Anything'},
    ):
        with pytest.raises(Refused):
            schedule.add(store, OWNER, 'thing', {'name': 'Wrong', 'commands': 'make prove', **wrong})
    with pytest.raises(Refused, match='names a branch'):
        schedule.add(store, OWNER, 'thing', {'name': 'Role', 'role': 'docs-check', 'branch': 'next'})


def test_a_timed_line_starts_its_commands_on_its_machine_with_no_session(store: Store, project: str) -> None:
    _box(store)
    line = _line(store)
    job = _run(store, line)
    assert job is not None and job['kind'] == 'command' and job['machine'] == 'box'
    assert store.all('SELECT id FROM sessions') == []  # no Claude session
    payload = job['payload']
    assert payload['ref'] == 'next' and payload['base'] == 'main'  # a fresh copy of the branch the line names
    assert payload['minutes'] == 60 and payload['line'] == line['id']
    script = payload['command']
    assert script.index('make prove') < script.index('make promote')
    assert schedule.get(store, 'thing', line['id'])['due'] > now()  # the next time, not this one again


def test_a_line_with_no_branch_runs_in_the_projects_branch(store: Store, project: str) -> None:
    _box(store)
    job = _run(store, _line(store, branch=''))
    assert job is not None and job['payload']['ref'] == 'main'


def test_the_setup_runs_first_and_a_failing_command_stops_the_ones_after_it(
    tmp_path: Path, store: Store, project: str
) -> None:
    """The script of a line runs as it is: its second command is not run after a failure of the first."""
    projects.update(store, OWNER, 'thing', settings={'setup': 'touch setup'})
    _box(store)
    job = _run(store, _line(store, commands='touch one\nfalse\ntouch two'))
    script = tmp_path / 'command.sh'
    script.write_text(job['payload']['command'])
    done = subprocess.run(['sh', str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode != 0
    assert (tmp_path / 'setup').exists() and (tmp_path / 'one').exists()
    assert not (tmp_path / 'two').exists()


def test_two_commands_both_run_in_order_when_neither_fails(
    tmp_path: Path, store: Store, project: str
) -> None:
    _box(store)
    job = _run(store, _line(store, commands='echo first >> log\necho second >> log'))
    script = tmp_path / 'command.sh'
    script.write_text(job['payload']['command'])
    subprocess.run(['sh', str(script)], cwd=tmp_path, check=True, capture_output=True)
    assert (tmp_path / 'log').read_text().split() == ['first', 'second']


def test_a_line_that_starts_with_its_branch_runs_only_when_the_branch_has_something_new(
    store: Store, project: str
) -> None:
    _box(store)
    line = _line(store, starts='new', due=0)
    assert schedule.start(store) == []  # no machine has reported the branch yet
    _heads(store, 'next', 'aaa')
    job = _run(store, line)
    assert job is not None and job['payload']['ref'] == 'next'
    _finish(store, 'success', commit='aaa')
    assert schedule.start(store) == []  # the same commit: it passed already
    assert schedule.get(store, 'thing', line['id'])['ran'] == 'aaa'
    _heads(store, 'next', 'bbb')
    assert _run(store, line) is not None  # something new on the branch


def test_while_its_hour_runs_its_place_is_taken_and_a_second_line_says_why(
    store: Store, project: str
) -> None:
    _box(store, room=1)
    _run(store, _line(store, name='First'))
    assert floor_scene._places_taken(store, 'box')  # the one place is kept for the first line
    second = _line(store, name='Second')
    why = commands.why_no_line(store, second)
    assert why is not None and why.rule == 'places' and 'no free place' in why.text
    _finish(store, 'success')
    assert floor_scene._places_taken(store, 'box') == ''  # its hour is over: the place is free again


def test_a_failing_command_is_one_finding_with_its_last_lines_and_a_second_failure_comments_on_it(
    store: Store, project: str
) -> None:
    _box(store)
    line = _line(store)
    _run(store, line)
    _finish(store, 'failed', output='fine\nmake: *** boom: the tests failed\n', commit='aaa')
    (found,) = _findings(store)
    assert 'make: *** boom: the tests failed' in found['body']
    assert schedule.get(store, 'thing', line['id'])['finding'] == found['key']
    store.set('schedule', {'id': line['id']}, due=now() - 60)
    assert _run(store, schedule.get(store, 'thing', line['id'])) is not None
    _finish(store, 'failed', output='boom again\n', commit='bbb')
    assert [row['key'] for row in _findings(store)] == [found['key']]  # no second finding
    comments = store.all("SELECT text FROM activity WHERE ticket = ? AND kind = 'comment'", found['key'])
    assert any('failed again' in row['text'] and 'boom again' in row['text'] for row in comments)


def test_a_passing_run_shows_its_time_and_what_came_of_it_on_the_line(store: Store, project: str) -> None:
    _box(store)
    _run(store, _line(store))
    _finish(store, 'success', output='all good\n', commit='aaa')
    (text,) = [t for t in _notes(store, 'run') if 'passed' in t and 'Marcel' in t]
    assert 'passed on Box, after' in text
    last = _the_line(store)['last']
    assert last['command'] is True and last['outcome'] == 'success' and last['seconds'] >= 0
    assert last['machine'] == 'Box' and last['output'] == ['all good']


def test_a_missed_line_runs_once_however_late(store: Store, project: str) -> None:
    _box(store)
    line = _line(store, due=-3 * 86400)
    assert _run(store, line) is not None
    _finish(store, 'success')  # the run is over, so only the time can start it again
    assert schedule.start(store) == []  # the missed time was done once; the next one is in the future
    assert schedule.get(store, 'thing', line['id'])['due'] > now()
    assert len(store.all("SELECT id FROM jobs WHERE kind = 'command'")) == 1


def test_a_line_with_no_machine_that_can_run_it_says_so(store: Store, project: str) -> None:
    line = _line(store)  # no machine has reported
    why = commands.why_no_line(store, line)
    assert why is not None and why.rule == 'no_machine'
    with pytest.raises(Refused, match='No machine can run it now'):
        commands.start_line(store, line)


def test_three_failures_in_a_row_wait_for_try_again(store: Store, project: str) -> None:
    _box(store)
    line = _line(store)
    for commit in ('a1', 'a2', 'a3'):
        store.set('schedule', {'id': line['id']}, due=now() - 60)
        assert _run(store, schedule.get(store, 'thing', line['id'])) is not None
        _finish(store, 'failed', output='no\n', commit=commit)
    store.set('schedule', {'id': line['id']}, due=now() - 60)
    assert schedule.start(store) == []  # three in a row: it waits
    shown = _the_line(store)
    assert 'failed 3 times in a row' in shown['why'] and shown['stuck']
    schedule.again(store, OWNER, 'thing', line['id'])
    assert _run(store, schedule.get(store, 'thing', line['id'])) is not None  # and only then it runs


def test_only_the_owner_names_a_branch_a_line_may_move(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='Only the owner names'):
        schedule._check_owner_moves(AGENT, {'moves': 'main'}, schedule.START)
    line = _line(store)
    with pytest.raises(Refused, match='Only the owner names'):
        schedule._check_owner_moves(AGENT, line, line, {'moves': 'main'})
    moving = _line(store, name='Promote', moves='main')
    with pytest.raises(Refused, match='Only the owner changes'):
        schedule._check_owner_moves(AGENT, moving, moving, {'commands': 'make evil'})
    changed = schedule.change(store, OWNER, 'thing', moving['id'], {'commands': 'make promote'})
    assert changed['commands'] == 'make promote' and changed['moves'] == 'main'


def _moved(store: Store, server: Row | None = None) -> Row:
    """A line that moves main ran on 'aaa' and exited with 0, 200 seconds ago: longer than a machine once had
    to see it. Every machine fetched before that, and saw main at 'zzz'. `server`: what its machine saw
    on the server just after it, when it could look."""
    _box(store)
    _heads(store, 'main', 'zzz')
    line = _line(store, commands='make promote', moves='main')
    _run(store, line)
    _finish(store, 'success', commit='aaa', server=server)
    store.set('jobs', {'id': _latest(store)['id']}, finished=now() - 200)
    return line


def _looked(landed: bool, ahead: int = 0, commit: str = 'aaa') -> Row:
    return {'branch': '', 'to': 'main', 'commit': commit, 'ahead': ahead, 'landed': landed}


def _look(store: Store, server: Row | None) -> None:
    """The machine answers the one question it was asked: look at the server now."""
    (asked,) = [one for one in jobs.take(store, 'box') if one['kind'] == 'see']
    assert (asked['branches'], asked['to'], asked['head']) == ('', 'main', 'aaa')
    jobs.finished(store, 'box', asked['id'], error='' if server else 'It is away.', server=server)


def test_a_run_its_machine_saw_on_the_server_passes_though_every_fetch_was_before_the_push(
    store: Store, project: str
) -> None:
    line = _moved(store, _looked(landed=True))
    commands.settle_moves(store)
    commands.settle_moves(store)
    assert _latest(store)['state'] == 'done' and _latest(store)['payload']['verdict'] == 'judged'
    assert schedule.get(store, 'thing', line['id'])['ran'] == 'aaa'
    assert _findings(store) == [] and _notes(store, 'run_trouble') == []


def test_a_run_whose_commit_is_not_on_the_server_fails_with_the_reason(store: Store, project: str) -> None:
    _moved(store, _looked(landed=False, ahead=2))
    commands.settle_moves(store)
    job = _latest(store)
    assert job['state'] == 'failed' and job['error'] == (
        'The command exited with code 0, but its commit aaa is not on main: 2 commits of the run not on main'
        ' on the server, as Box saw it after the command ended.'
    )
    assert _notes(store, 'run_trouble') == [job['error']]
    assert len(_findings(store)) == 1


def test_a_run_whose_commit_no_machine_can_find_on_the_server_fails(store: Store, project: str) -> None:
    _moved(store, _looked(landed=False, commit=''))
    commands.settle_moves(store)
    assert 'The commit of the run is not on the server, as Box saw it' in _latest(store)['error']


@pytest.mark.parametrize('landed', [True, False])
def test_a_run_its_machine_could_not_look_at_waits_for_a_look_after_it(
    store: Store, project: str, landed: bool
) -> None:
    line = _moved(store)
    commands.settle_moves(store)
    commands.settle_moves(store)
    assert _latest(store)['payload']['verdict'] == 'pending' and _findings(store) == []
    _look(store, None)  # the server is away: asked again, but not at once
    commands.settle_moves(store)
    assert _latest(store)['payload']['verdict'] == 'pending'
    store.run("UPDATE jobs SET created = created - ? WHERE kind = 'see'", looks.LOOK_AGAIN)
    commands.settle_moves(store)
    _look(store, _looked(landed=landed, ahead=0 if landed else 1))
    commands.settle_moves(store)
    assert _latest(store)['state'] == ('done' if landed else 'failed')
    assert schedule.get(store, 'thing', line['id'])['ran'] == ('aaa' if landed else '')


def test_a_line_does_not_start_again_while_its_run_waits_for_its_verdict(store: Store, project: str) -> None:
    line = _moved(store)
    why = commands.why_no_line(store, line)
    assert why is not None and why.rule == 'before' and 'looked at the server' in why.text


def test_the_page_shows_the_hours_the_command_lines_keep_on_their_machine(store: Store, project: str) -> None:
    _box(store)
    _run(store, _line(store))
    (kept,) = schedule.every(store, OWNER, 'thing')['kept']
    assert kept['machine'] == 'Box' and kept['minutes'] == 60 and kept['open'] is True


def test_the_overview_shows_on_each_machine_the_hours_kept_by_every_project_on_it(
    hub: Hub, store: Store, project: str
) -> None:
    """The machines of the page say which hours they keep, for the lines of every project: a machine that runs
    a line of one project and of another shows both, each with its project's name."""
    projects.create(
        store, OWNER, 'other', 'Other', 'Does other things.', REPO.replace('thing', 'other'), {'prefix': 'O'}
    )
    _box(store)
    _line(store, name='Marcel')  # due now: a line of 'thing'
    other = schedule.add(store, OWNER, 'other', {'name': 'Nightly', 'commands': 'make check', 'minutes': 30})
    store.set('schedule', {'id': other['id']}, due=now() - 60)
    assert len(schedule.start(store)) == 2  # both lines start, each on the box, each keeping its own hour
    (box,) = [one for one in hub.web.get('/api/overview').json()['machines'] if one['id'] == 'box']
    assert sorted((k['project_name'], k['line'], k['open']) for k in box['kept']) == [
        ('Other', 'Nightly', True),
        ('Thing', 'Marcel', True),
    ]


def test_the_fresh_copy_is_the_branch_the_line_names_on_real_git(tmp_path: Path) -> None:
    """A stand-in project with two branches: the copy made for a line that names `next` has what `next`
    has."""
    root, remote = made_project(tmp_path)
    seed = tmp_path / 'seed'
    git(seed, 'checkout', '-q', '-b', 'next')
    (seed / 'NEXT').write_text('only on next\n')
    git(seed, 'add', '-A')
    git(seed, 'commit', '-q', '-m', 'next')
    git(seed, 'push', '-q', remote, 'next')
    workspaces = Workspaces(root)
    checkout = workspaces.for_once('thing', remote, 'next', 'cmd-check')
    try:
        assert (checkout / 'NEXT').read_text() == 'only on next\n'
    finally:
        workspaces.throw_away(checkout)
