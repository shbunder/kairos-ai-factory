"""Where a command may push (KAI-358). A command whose step names the branch it moves pushes to that branch of
the project's repository, and nowhere else; every other command, and every session on a schedule, pushes
nowhere. Each test has a real git repository as origin and the real runner. The landing is the real
scripts/land.py, with a stand-in for the project's check. Each rule is held by a test that fails without it.

The tests of KAI-321 did not see that a landing could not push: they handed in a made-up outcome for the
command, so no command ran in the runner's checkout, and nothing pushed from there."""

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git, until

from kairos import projects, schedule, tickets, tickets_write
from kairos.floor import commands, phases
from kairos.runner import command
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store
from kairos.who import OWNER, make_key

LAND = Path(__file__).resolve().parent.parent / 'scripts' / 'land.py'
MAKEFILE = 'check:\n\tpython3 check.py\nland:\n\tpython3 scripts/land.py $(BRANCHES)\n'
WHO = {
    'GIT_AUTHOR_NAME': 'T',
    'GIT_AUTHOR_EMAIL': 't@example.com',
    'GIT_COMMITTER_NAME': 'T',
    'GIT_COMMITTER_EMAIL': 't@example.com',
}
STATES = [
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'landing', 'title': 'Landing', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
LANDING = {
    'command': 'make land',
    'minutes': 5,
    'where': 'fresh',
    'branch': 'main',
    'to': 'main',
    'back': 'building',
    'one_at_a_time': True,
}
NEW = 'git commit -q --allow-empty -m new && '  # a commit of the command's own, that no server has


def _project(server: Path, tmp: Path) -> str:
    """Puts a project that lands with the real scripts/land.py on `server`'s main, and a reviewed branch
    story/T-1 beside it. Returns the commit of that branch."""
    work = tmp / 'author'
    git(tmp, 'clone', '-q', str(server), str(work))
    (work / 'scripts').mkdir()
    shutil.copy(LAND, work / 'scripts' / 'land.py')
    (work / 'Makefile').write_text(MAKEFILE)
    (work / 'check.py').write_text('print("checked")\n')  # the stand-in for the project's check
    git(work, 'add', '-A')
    git(work, 'commit', '-q', '-m', 'A project that lands')
    git(work, 'push', '-q', 'origin', 'main')
    git(work, 'checkout', '-q', '-b', 'story/T-1')
    (work / 'WORK').write_text('the work of T-1\n')
    git(work, 'add', '-A')
    git(work, 'commit', '-q', '-m', 'T-1')
    git(work, 'push', '-q', 'origin', 'story/T-1')
    return git(work, 'rev-parse', 'HEAD')


def _holds(server: Path, branch: str, commit: str) -> bool:
    """Whether `branch` of the server has `commit`."""
    done = subprocess.run(
        ['git', '-C', str(server), 'merge-base', '--is-ancestor', commit, f'refs/heads/{branch}'],
        capture_output=True,
        check=False,
    )
    return done.returncode == 0


def _branches(server: Path) -> list[str]:
    return git(server, 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split()


@pytest.fixture
def server(tmp_path: Path) -> Path:
    """A repository's server, with one commit on main."""
    bare, work = tmp_path / 'server.git', tmp_path / 'first'
    work.mkdir()
    git(work, 'init', '-q', '-b', 'main')
    (work / 'README.md').write_text('# Thing\n')
    git(work, 'add', 'README.md')
    git(work, 'commit', '-q', '-m', 'First')
    git(tmp_path, 'clone', '-q', '--bare', str(work), str(bare))
    return bare


def _runner(
    store: Store, address: str, root: Path, repo: str, rewrite: dict[str, str] | None = None
) -> Runner:
    """The real runner of a machine that works on `repo`, which it reaches as `rewrite` says."""
    key = make_key(store, 'machine', 'box')
    told = Config(
        address, key, (repo,), name='Box', kind='server', root=root, rewrite=rewrite or {}, environment=WHO
    )
    runner = Runner(told, {})
    runner._projects = [{'id': 'thing', 'repo': repo}]
    runner._listed.set()  # as the first report would
    return runner


def _run(runner: Runner, job: str, line: str, to: str = '') -> Row:
    """The runner runs `line` as a command of the project, in its own checkout of main: its outcome, with the
    command's output."""
    runner._command(
        {
            'id': job,
            'kind': 'command',
            'project': 'thing',
            'base': 'main',
            'ref': 'main',
            'command': line,
            'minutes': 5,
            'commit': '',
            'branches': 'story/T-1',
            'to': to,
        }
    )
    return {**runner._results[job], 'log': (command.folder_of(runner.config.root, job) / 'log').read_text()}


def test_a_landing_phase_pushes_the_work_to_its_branch_and_the_ticket_goes_on(
    go: Callable[..., Floor], repo: Path, tmp_path: Path
) -> None:
    """Through the hub and the runner, as every phase runs: `make land` merges the branch, checks it, and
    pushes it to main from the runner's checkout."""
    work = _project(repo, tmp_path)
    it = go(environment=WHO)
    projects.update(
        it.store,
        OWNER,
        'thing',
        settings={'states': STATES, 'coordinator': True, 'phases': {'landing': LANDING}},
    )
    tickets_write.add(it.store, OWNER, 'thing', 'Land it', key='T-1', state='landing')
    it.store.set('tickets', {'project': 'thing', 'key': 'T-1'}, branch='story/T-1')
    phases.tick(it.store)
    (job,) = it.store.all("SELECT id FROM jobs WHERE kind = 'command'")
    told = until(
        lambda: (
            (one := it.store.one('SELECT * FROM jobs WHERE id = ?', job['id']))['state'] in ('done', 'failed')
            and one
        ),
        60,
    )
    assert told['state'] == 'done', told['payload'].get('result')
    assert _holds(repo, 'main', work)
    # Its machine looked at the server as soon as the command ended, and said so with its result (KAI-382):
    # it is judged on that, with no report of a later fetch.
    assert told['payload']['server'] == {
        'branch': 'story/T-1', 'to': 'main', 'commit': work, 'ahead': 0, 'landed': True,
        'tip': git(repo, 'rev-parse', 'main'),  # where main is now (KAI-320)
    }  # fmt: skip
    phases.settle(it.store)
    assert tickets.get(it.store, 'thing', 'T-1')['state'] == 'done'


@pytest.mark.parametrize('pushes', [True, False])
def test_a_line_of_the_schedule_is_judged_on_what_its_machine_saw_just_after_it(
    go: Callable[..., Floor], repo: Path, tmp_path: Path, pushes: bool
) -> None:
    """Through hub, runner and git: a line runs on `story/T-1` and moves main to it, or only says so."""
    work = _project(repo, tmp_path)
    it = go(environment=WHO)
    does = 'git push -q origin HEAD:refs/heads/main' if pushes else 'true'
    given = {'name': 'Promote', 'commands': does, 'branch': 'story/T-1', 'minutes': 5, 'moves': 'main'}
    line = schedule.add(it.store, OWNER, 'thing', given)
    id = commands.start_line(it.store, schedule.get(it.store, 'thing', line['id']))

    def over() -> Row | None:
        one = it.store.one('SELECT * FROM jobs WHERE id = ?', id)
        return one if one['state'] in ('done', 'failed') else None

    told = until(over, 60)
    assert told['state'] == 'done', told['payload'].get('result')
    assert told['payload']['server'] == {
        'branch': '', 'to': 'main', 'commit': work, 'ahead': 0 if pushes else 1, 'landed': pushes,
        'tip': git(repo, 'rev-parse', 'main'),  # where main is now: `work` when it was pushed (KAI-320)
    }  # fmt: skip
    assert (told['payload']['server']['tip'] == work) is pushes
    commands.settle_moves(it.store)
    assert it.store.one('SELECT state FROM jobs WHERE id = ?', id)['state'] == (
        'done' if pushes else 'failed'
    )


def test_a_command_that_moves_a_branch_pushes_to_no_other(
    store: Store, address: str, server: Path, tmp_path: Path
) -> None:
    work = _project(server, tmp_path)
    runner = _runner(store, address, tmp_path / 'kairos', str(server))
    other = _run(runner, 'job-1', NEW + 'git push origin HEAD:refs/heads/elsewhere', to='main')
    assert other['outcome'] == 'failed'
    assert 'pushes to main only' in other['log']
    removal = _run(runner, 'job-2', 'git push origin :refs/heads/main', to='main')
    assert removal['outcome'] == 'failed'
    by_address = _run(runner, 'job-3', NEW + f'git push --no-verify {server} HEAD:refs/heads/x', to='main')
    assert by_address['outcome'] == 'failed'
    assert sorted(_branches(server)) == ['main', 'story/T-1']
    assert not _holds(server, 'main', work)


def test_a_command_that_moves_a_branch_runs_land_in_its_checkout_and_pushes_it(
    store: Store, address: str, server: Path, tmp_path: Path
) -> None:
    work = _project(server, tmp_path)
    runner = _runner(store, address, tmp_path / 'kairos', str(server))
    landed = _run(runner, 'job-1', 'make land', to='main')
    assert landed['outcome'] == 'success', landed['log']
    assert _holds(server, 'main', work)


@pytest.mark.parametrize('line', ['make land', NEW + 'git push origin HEAD:refs/heads/main',
                                  NEW + 'git push --no-verify origin HEAD:refs/heads/main'])  # fmt: skip
def test_a_command_that_moves_no_branch_pushes_nowhere(
    store: Store, address: str, server: Path, tmp_path: Path, line: str
) -> None:
    work = _project(server, tmp_path)
    runner = _runner(store, address, tmp_path / 'kairos', str(server))
    before = git(server, 'rev-parse', 'main')
    done = _run(runner, 'job-1', line)
    assert done['outcome'] != 'success'
    assert 'a-session-on-a-schedule-does-not-push' in done['log'] or 'does not push' in done['log'], done
    assert git(server, 'rev-parse', 'main') == before
    assert not _holds(server, 'main', work)


@pytest.mark.parametrize('skip', [False, True])
def test_a_session_on_a_schedule_pushes_nowhere(server: Path, tmp_path: Path, skip: bool) -> None:
    """Its copy is made as the runner makes it for a session on a schedule (`Runner._place`)."""
    work = _project(server, tmp_path)
    spaces = Workspaces(tmp_path / 'kairos')
    folder = spaces.for_once('thing', str(server), 'main', 'S-1')
    git(folder, 'fetch', '-q', 'origin', 'story/T-1')
    words = ['push', *(['--no-verify'] if skip else []), 'origin', 'FETCH_HEAD:refs/heads/main']
    done = subprocess.run(['git', '-C', str(folder), *words], capture_output=True, text=True, check=False)
    assert done.returncode != 0
    assert 'a-session-on-a-schedule-does-not-push' in done.stderr or 'does not push' in done.stderr
    assert not _holds(server, 'main', work)


def test_a_machine_that_rewrites_the_address_lands_through_the_rewritten_one(
    store: Store, address: str, server: Path, tmp_path: Path
) -> None:
    """The project's address is one this machine cannot reach: its runner.toml rewrites it to the server."""
    work = _project(server, tmp_path)
    given = 'https://example.invalid/someone/thing.git'
    runner = _runner(store, address, tmp_path / 'kairos', given, rewrite={given: str(server)})
    landed = _run(runner, 'job-1', 'make land', to='main')
    assert landed['outcome'] == 'success', landed['log']
    assert _holds(server, 'main', work)
    other = _run(runner, 'job-2', NEW + 'git push origin HEAD:refs/heads/elsewhere', to='main')
    assert other['outcome'] == 'failed'
    assert 'elsewhere' not in _branches(server)
