"""A builder's session does not push to the project's main branch from the folder Kairos gives it (KAI-215).

The guard is a `pre-push` hook that git finds through the settings of that one worktree. It stops an accident:
`--no-verify` goes past it. Each push here is made by the session's own git, as a session makes it, to a
made-up server in the test's own folder. The landing is the real scripts/land.py, in the folder of a reviewer.
"""

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor
from test_git_folders import IDENTITY, PROJECT, git, made_project
from test_land import LAND_SOURCE, MAKEFILE

from kairos import crew, projects, tickets, tickets_write
from kairos.floor import jobs
from kairos.floor import sessions as floor_sessions
from kairos.runner.workspace import Workspaces
from kairos.store import Store
from kairos.who import OWNER

type Made = tuple[Workspaces, str, Path]


@pytest.fixture
def made(tmp_path: Path) -> Made:
    root, remote = made_project(tmp_path)
    return Workspaces(root), remote, tmp_path


def folder_of(made: Made, *, builds: bool, base: str = 'main', branch: str = 'story/T-1') -> Path:
    spaces, remote, _ = made
    folder = spaces.for_branch(PROJECT, remote, base, branch)
    spaces.guard_main(folder, base, builds)
    return folder


def push(folder: Path, *words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['git', 'push', *words],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **IDENTITY},
    )


def commit(folder: Path, name: str = 'work') -> str:
    (folder / name).write_text('made up\n')
    git(folder, 'add', name)
    git(folder, 'commit', '-q', '-m', name)
    return git(folder, 'rev-parse', 'HEAD')


def hook(path: Path, mark: Path, code: int = 0) -> None:
    """A hook of the project: it notes its arguments and what it is given to read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\necho "$@" >> {mark}\ncat >> {mark}\nexit {code}\n')
    path.chmod(0o755)


@pytest.mark.parametrize(
    'words',
    [
        ('origin', 'HEAD:main'),
        ('origin', 'HEAD:refs/heads/main'),
        ('origin', 'story/T-1', 'HEAD:main'),  # beside its own branch
        ('origin', '+HEAD:main'),
        ('origin', ':main'),  # taking main away
    ],
)
def test_a_builders_push_to_main_is_refused_with_the_reason(made: Made, words: tuple[str, ...]) -> None:
    folder = folder_of(made, builds=True)
    before = git(Path(made[1]), 'rev-parse', 'main')
    commit(folder)

    refused = push(folder, *words)

    assert refused.returncode != 0
    assert 'A builder does not push to main' in refused.stderr
    assert 'Push your own branch' in refused.stderr
    assert (
        git(Path(made[1]), 'for-each-ref', '--format=%(refname) %(objectname)') == f'refs/heads/main {before}'
    )


def test_a_push_to_main_by_its_address_is_refused_too(made: Made) -> None:
    folder = folder_of(made, builds=True)
    commit(folder)
    assert 'A builder does not push to main' in push(folder, made[1], 'HEAD:main').stderr


def test_a_builder_pushes_its_own_branch(made: Made) -> None:
    folder = folder_of(made, builds=True)
    head = commit(folder)
    assert push(folder, 'origin', 'HEAD').returncode == 0
    assert git(Path(made[1]), 'rev-parse', 'story/T-1') == head


def test_the_main_branch_is_the_one_of_the_project(made: Made) -> None:
    """Its name is a setting. A branch whose name only ends like it is no main branch."""
    git(Path(made[1]), 'branch', 'trunk', 'main')
    folder = folder_of(made, builds=True, base='trunk')
    commit(folder)
    assert 'A builder does not push to trunk' in push(folder, 'origin', 'HEAD:trunk').stderr
    assert push(folder, 'origin', 'HEAD:story/trunk').returncode == 0


def test_only_the_folder_of_the_builder_is_guarded(made: Made) -> None:
    """Not the clone, not the folder of another branch, and not a repository that the builder's tests make."""
    folder_of(made, builds=True)
    other = folder_of(made, builds=False, branch='story/T-2')
    commit(other)
    assert push(other, 'origin', 'HEAD:main').returncode == 0
    clone = made[0].clone(PROJECT)
    assert subprocess.run(['git', 'config', 'core.hooksPath'], cwd=clone, check=False).returncode == 1


def test_a_reviewer_lands_with_make_land_from_the_folder_the_builder_had(made: Made) -> None:
    """The same branch has the same folder: the guard of the builder is gone for the reviewer, and is back
    when the ticket goes back to a builder."""
    spaces, remote, tmp = made
    seed = tmp / 'seed'
    (seed / 'scripts').mkdir()
    shutil.copy(LAND_SOURCE, seed / 'scripts' / 'land.py')
    (seed / 'Makefile').write_text(MAKEFILE)
    (seed / 'check.py').write_text('')
    git(seed, 'add', '-A')
    git(seed, 'commit', '-q', '-m', 'land')
    git(seed, 'push', '-q', remote, 'main')
    folder = folder_of(made, builds=True)
    work = commit(folder)
    assert push(folder, 'origin', 'HEAD').returncode == 0

    def land() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ['make', 'land', 'BRANCHES=story/T-1'],
            cwd=folder,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, **IDENTITY},
        )

    by_builder = land()
    assert by_builder.returncode != 0
    assert 'A builder does not push to main' in by_builder.stderr

    folder_of(made, builds=False)
    by_reviewer = land()
    assert by_reviewer.returncode == 0, by_reviewer.stderr
    git(Path(remote), 'merge-base', '--is-ancestor', work, 'main')  # raises when it is not

    folder_of(made, builds=True)
    commit(folder, 'more')
    assert push(folder, 'origin', 'HEAD:main').returncode != 0
    assert spaces.commit_of(folder) == git(folder, 'rev-parse', 'HEAD')


@pytest.mark.parametrize('builds', [True, False])
@pytest.mark.parametrize('where', ['hooks', 'hooksPath'])
def test_the_hooks_of_the_project_still_run(made: Made, where: str, builds: bool) -> None:
    """Those in the clone, and those a project names in `core.hooksPath`, also when it does so later."""
    folder = folder_of(made, builds=True)
    folder_of(made, builds=builds)
    clone, mark = made[0].clone(PROJECT), made[2] / 'mark'
    own = clone / '.git' / 'hooks'
    if where == 'hooksPath':
        own = folder / '.made-up-hooks'
        git(folder, 'config', 'core.hooksPath', '.made-up-hooks')
    hook(own / 'commit-msg', mark)
    hook(own / 'pre-push', mark)
    head = commit(folder)
    assert 'COMMIT_EDITMSG' in mark.read_text()

    assert push(folder, 'origin', 'HEAD').returncode == 0
    assert f'origin {made[1]}' in mark.read_text()
    assert f'{head} refs/heads/story/T-1' in mark.read_text()  # and what git gives it to read

    hook(own / 'pre-push', mark, code=1)
    commit(folder, 'more')
    assert push(folder, 'origin', 'HEAD').returncode != 0  # its refusal stands


def test_the_runner_guards_the_folder_of_a_builder_it_starts(go: Callable[..., Floor], repo: Path) -> None:
    """Through the hub and the runner, as every session starts."""
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    folder = it.root / 'thing' / 'work' / 'story--T-1'
    commit(folder)
    assert 'A builder does not push to main' in push(folder, 'origin', 'HEAD:main').stderr
    assert push(folder, 'origin', 'HEAD').returncode == 0

    tickets_write.add(it.store, OWNER, 'thing', 'Look', key='T-2')
    it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-2', role='reviewer')['id'], 'ended')
    other = it.root / 'thing' / 'work' / 'story--T-2'
    commit(other)
    assert push(other, 'origin', 'HEAD:main').returncode == 0


def test_the_hub_says_who_builds(store: Store, project: str) -> None:
    """By the project's own workers, whatever they are called. One agent that builds and reviews may land
    where it reviews."""
    settings = projects.get(store, project)['settings']
    ready, built = {'state': 'ready'}, {'state': 'built'}
    assert jobs._builds(settings, 'builder', ready) and jobs._builds(settings, 'builder', built)
    assert not jobs._builds(settings, 'reviewer', built)
    assert not jobs._builds(settings, 'orchestrator', None)

    alone = {**settings, 'workers': {'ready': 'maker', 'building': 'maker', 'built': 'maker'}}
    assert tickets.builder_roles(alone) == {'maker'} and crew.by_state(alone, built) == 'maker'
    assert jobs._builds(alone, 'maker', ready)
    assert not jobs._builds(alone, 'maker', built)
