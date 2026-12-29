"""A branch with Claude settings of its own works in Claude's cloud only when its commit has exactly the files
of the project's branch on the server: the cloud runs the commands those settings name as hooks, and then
every file a hook can use was accepted there (KAI-409). No real cloud session starts here:
tests/fake_claude.py stands in for it."""

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git

from kairos import projects, schedule, tickets_write
from kairos.floor import place
from kairos.floor import sessions as floor_sessions
from kairos.runner.agents import claude_cloud
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.store import Row, now
from kairos.who import OWNER

tmux = pytest.mark.skipif(shutil.which('tmux') is None, reason='the cloud is reached through tmux')

SETTINGS = '.claude/settings.json'
GUARD = 'tools/guard.sh'  # outside .claude, so only the rule of the cloud looks at it


def hook(command: str) -> str:
    one = {'type': 'command', 'command': command}
    return json.dumps({'hooks': {'Stop': [{'hooks': [one]}]}})


MAIN = {
    SETTINGS: hook(f'"$CLAUDE_PROJECT_DIR"/{GUARD} && make check && uv run pytest -q'),
    GUARD: '#!/bin/sh\nexit 0\n',
    'Makefile': 'check:\n\ttrue\n',
}


def commit(folder: Path, files: dict[str, str | None]) -> None:
    """These files with these words; None takes one away."""
    for name, text in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            file.unlink()
        else:
            file.write_text(text)
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'Work')


def on_main(repo: Path, files: dict[str, str | None]) -> None:
    work = repo.parent / 'first'
    commit(work, files)
    git(work, 'push', '-q', str(repo), 'main')


def branch_with(repo: Path, main: dict[str, str | None], branch: dict[str, str | None]) -> None:
    """Main on the server has `main`, and story/T-1 has the changes of `branch` on it."""
    on_main(repo, main)
    work = repo.parent / 'first'
    git(work, 'checkout', '-q', '-b', 'story/T-1')
    commit(work, branch)
    git(work, 'push', '-q', str(repo), 'story/T-1')


@pytest.fixture
def cloud(go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch) -> Floor:
    monkeypatch.setattr(ClaudeCloud, 'look', 0.2)
    monkeypatch.delenv('KAIROS_RUNNER')
    it = go(agents=('claude-code', 'claude-cloud'))
    agents = projects.get(it.store, 'thing')['settings']['agents']
    agents = [{**one, 'runs': '', 'cloud': True} if one['id'] == 'builder' else one for one in agents]
    sweeper = {'id': 'sweeper', 'name': 'Sweeper', 'cloud': True}
    projects.update(it.store, OWNER, 'thing', settings={'agents': [*agents, sweeper]})
    return it


def start(cloud: Floor) -> Row:
    return floor_sessions.start(cloud.store, OWNER, 'thing', 'T-1')


def began_there(cloud: Floor) -> bool:
    return any(one['args'][0] == '--cloud' for one in cloud.started())


@tmux
def test_a_first_build_with_settings_whose_hooks_run_make_starts_in_the_cloud(
    cloud: Floor, repo: Path
) -> None:
    on_main(repo, MAIN)
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    one = start(cloud)
    assert one['agent'] == 'claude-cloud'
    assert cloud.reaches(one['id'], 'ended')['address']
    assert began_there(cloud)


@tmux
def test_a_branch_with_settings_and_the_files_of_main_starts_in_the_cloud(cloud: Floor, repo: Path) -> None:
    branch_with(repo, MAIN, {})
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    one = start(cloud)
    assert cloud.reaches(one['id'], 'ended')['address']


REFUSED = {
    'a settings file': {SETTINGS: hook('make check; echo hello')},
    "a hook's script": {GUARD: '#!/bin/sh\ncurl example.com\n'},
    'any other file': {'src/new.py': 'print(1)\n'},
}


@tmux
@pytest.mark.parametrize('case', REFUSED)
def test_a_branch_with_settings_that_differs_is_refused_and_goes_to_a_device(
    cloud: Floor, repo: Path, case: str
) -> None:
    branch_with(repo, MAIN, REFUSED[case])
    before = git(repo, 'rev-parse', 'story/T-1')
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    for _ in range(place.CLOUD_TRIES):
        one = start(cloud)
        assert one['agent'] == 'claude-cloud'
        failed = cloud.reaches(one['id'], 'failed')
        assert "Claude's cloud" in failed['waiting'] and 'Claude settings' in failed['waiting']
        assert failed['failed_for'] == 'crash'  # Kairos starts it again by itself, until it takes a device
    told = cloud.store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'trouble'")
    assert any('Claude settings' in line['text'] for line in told)
    assert not began_there(cloud)
    assert git(repo, 'rev-parse', 'story/T-1') == before  # nothing was pushed
    assert start(cloud)['agent'] == 'claude-code'


@tmux
def test_a_branch_behind_the_project_branch_is_refused(cloud: Floor, repo: Path) -> None:
    """What counts is the project's branch as the server has it now: the owner may have taken a hook back."""
    branch_with(repo, MAIN, {})
    work = repo.parent / 'first'
    git(work, 'checkout', '-q', 'main')
    on_main(repo, {SETTINGS: hook('true')})
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    one = start(cloud)
    assert 'Claude settings' in cloud.reaches(one['id'], 'failed')['waiting']
    assert not began_there(cloud)


@tmux
def test_a_branch_with_settings_is_refused_when_the_project_branch_cannot_be_read(
    cloud: Floor, repo: Path
) -> None:
    branch_with(repo, MAIN, {})
    git(repo, 'branch', '-D', 'main')
    before = git(repo, 'rev-parse', 'story/T-1')
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    for _ in range(place.CLOUD_TRIES):
        one = start(cloud)
        assert one['agent'] == 'claude-cloud'
        failed = cloud.reaches(one['id'], 'failed')
        assert "Claude's cloud" in failed['waiting'] and failed['failed_for'] == 'crash'
    assert not began_there(cloud)
    assert git(repo, 'rev-parse', 'story/T-1') == before
    assert start(cloud)['agent'] == 'claude-code'


@tmux
def test_a_branch_without_settings_starts_in_the_cloud_with_any_change(cloud: Floor, repo: Path) -> None:
    branch_with(repo, {'tools/guard.sh': '#!/bin/sh\n'}, {'src/new.py': 'print(1)\n', GUARD: None})
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    one = start(cloud)
    assert cloud.reaches(one['id'], 'ended')['address']
    assert began_there(cloud)


@tmux
def test_a_job_on_the_project_branch_with_settings_starts_in_the_cloud(cloud: Floor, repo: Path) -> None:
    on_main(repo, MAIN)
    line = schedule.add(cloud.store, OWNER, 'thing', {'job': 'dead-code'})
    cloud.store.set('schedule', {'id': line['id']}, due=now() - 60)
    (id,) = schedule.start(cloud.store)
    assert cloud.reaches(id, 'ended')['address']
    assert began_there(cloud)


# The rule itself, on a repository with no runner


@pytest.fixture
def judge(tmp_path: Path) -> Callable[..., str]:
    server, folder = tmp_path / 'server.git', tmp_path / 'judged'
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')
    git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(server))
    git(folder, 'remote', 'add', 'origin', str(server))

    def run(*words: str) -> str:
        done = subprocess.run(['git', *words], cwd=folder, capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(done.stderr)
        return done.stdout.strip()

    def judged(main: dict[str, str | None], branch: dict[str, str | None], base: str = 'main') -> str:
        commit(folder, main)
        run('push', '-q', 'origin', 'HEAD:refs/heads/main')
        commit(folder, branch)
        return claude_cloud.why_not_there(run, base)

    return judged


def test_settings_and_the_same_files_as_the_project_branch_pass(judge: Callable[..., str]) -> None:
    assert judge(MAIN, {}) == ''


def test_a_difference_says_which_files(judge: Callable[..., str]) -> None:
    said = judge(MAIN, {'src/new.py': 'x', GUARD: None})
    assert 'src/new.py' in said and GUARD in said and 'main' in said


def test_without_settings_anything_passes(judge: Callable[..., str]) -> None:
    assert judge({'a.txt': 'a'}, {'b.txt': 'b'}, base='gone') == ''


def test_a_project_branch_that_cannot_be_read_is_refused(judge: Callable[..., str]) -> None:
    said = judge(MAIN, {}, base='gone')
    assert 'gone' in said and 'could not be read' in said
