"""How the runner's git is given its own settings, and what it does not run.

The runner's settings for git (no hook of a folder, the credential helpers of the user's `~/.gitconfig`,
the addresses the owner rewrites) go to git through its environment, as GIT_CONFIG_COUNT, KEY_n and VALUE_n,
and never on a command line, where other users of the machine can read them. Two roads below:

- a hook a session wrote in a clone's or a worktree's git folder, or a `core.hooksPath` it wrote in a clone's
  config, runs on none of the runner's checkouts: the stand-in hook writes a mark when git runs it;
- the owner's helper is handed to git in the environment only: the spy on every program the runner starts
  sees its text in no argument, and no session is given it, nor any setting of the runner.

A scheduled copy's no-push hook is for the session's own git, which the runner's settings do not reach: it
still refuses a push from there.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
from test_git_folders import PROJECT, git, made_project

from kairos.runner import config
from kairos.runner.workspace import Workspaces

HELPER = '/usr/bin/made-up-secret-helper-for-the-test'
GIT_SETTING = re.compile(r'GIT_CONFIG_(COUNT|KEY_\d+|VALUE_\d+)')


@pytest.fixture
def ws(tmp_path: Path) -> tuple[Workspaces, str, Path]:
    root, remote = made_project(tmp_path)
    runner = Workspaces(root)
    runner.refresh(PROJECT, remote)
    return runner, remote, tmp_path


def plant_hook(where: Path, name: str, mark: Path) -> None:
    hook = where / name
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f'#!/bin/sh\ntouch {mark}\nexit 0\n')
    hook.chmod(0o755)


def test_a_hook_of_the_clone_runs_on_none_of_the_runners_checkouts(ws: tuple[Workspaces, str, Path]) -> None:
    """A hook in the clone's git folder (shared by its worktrees) is named for each checkout. The runner's
    checkouts run it through its environment, which names no hook folder: the mark is never written."""
    runner, remote, tmp = ws
    mark = tmp / 'marks' / 'post-checkout'
    plant_hook(runner.clone(PROJECT) / '.git' / 'hooks' / 'post-checkout', 'post-checkout', mark)

    runner.for_reading(PROJECT, remote, 'main')  # a checkout of the clone
    runner.for_branch(PROJECT, remote, 'main', 'story/T-40')  # a worktree, made with a checkout of its own

    assert not mark.exists()


def test_a_core_hooks_path_in_the_clone_config_is_not_followed(ws: tuple[Workspaces, str, Path]) -> None:
    """A session that wrote `core.hooksPath` in the clone's config, naming a folder of its own with a hook,
    does not make the runner's checkout run it: the runner's environment names a folder with no hook."""
    runner, remote, tmp = ws
    mark = tmp / 'marks' / 'planted-hooks-path'
    planted = tmp / 'planted-hooks'
    plant_hook(planted / 'post-checkout', 'post-checkout', mark)
    git(runner.clone(PROJECT), 'config', 'core.hooksPath', str(planted))

    runner.for_reading(PROJECT, remote, 'main')

    assert not mark.exists()


def test_the_no_push_hook_of_a_scheduled_copy_still_refuses_its_own_git(
    ws: tuple[Workspaces, str, Path],
) -> None:
    """The copy on a schedule gets its no-push hook through its own configuration, for the session's own git.
    The runner's settings do not change that: the hook still refuses a push made in the copy."""
    runner, remote, _tmp = ws
    copy = runner.for_once(PROJECT, remote, 'main', 'S-40')
    hooks = Path(git(copy, 'config', '--get', 'core.hooksPath'))

    refused = subprocess.run(
        ['git', 'hook', 'run', '--ignore-missing', 'pre-push'],
        cwd=copy,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ},
    )

    assert hooks.name == 'hooks' and (hooks / 'pre-push').is_file()
    assert refused.returncode != 0
    assert 'does not push' in refused.stderr


def test_the_helper_is_given_in_the_environment_and_on_no_command_line(
    ws: tuple[Workspaces, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The user's helper for an https address is given to every git call the runner makes, in its environment.
    The spy sees every program the runner starts: the helper's text is in no argument of any of them, and it
    is in the environment of the git calls. Nothing else of the runner's settings reaches a session."""
    runner, remote, tmp = ws
    home = Path(os.environ['HOME'])
    (home / '.gitconfig').write_text(f'[credential "https://made-up.example"]\n\thelper = {HELPER}\n')
    seen: list[tuple[list[str], dict[str, str] | None]] = []
    real = subprocess.run

    def spy(argv, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append((list(argv), kwargs.get('env')))
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'run', spy)
    runner._tips.clear()  # the runner's calls below are all made fresh
    runner.refresh(PROJECT, remote)
    folder = runner.for_branch(PROJECT, remote, 'main', 'story/T-41')
    runner.branches(PROJECT, 'main')
    runner.tidy(PROJECT, 'main', [])
    monkeypatch.undo()

    git_calls = [(argv, env) for argv, env in seen if argv and argv[0] == 'git']
    assert git_calls and folder.is_dir()
    for argv, env in git_calls:
        assert '-c' not in argv, argv
        assert not any(HELPER in part for part in argv), argv
        assert env is not None and env.get('GIT_CONFIG_COUNT'), argv
    assert any(HELPER in env.get('GIT_CONFIG_VALUE_1', '') for _argv, env in git_calls if env), (
        'no helper given'
    )
    assert not any(HELPER in part for argv, _env in seen for part in argv), 'a helper on a command line'

    # no session is given it: the environment of a session is built from its own list, and the runner's
    # settings are never put in the runner's own environment
    session = config.Config('http://127.0.0.1:1', 'kairos_made_up', ('example.invalid/*',), root=tmp / 'root')
    given = session.session_environment()
    assert not any(name.startswith('GIT_CONFIG') for name in given)
    assert HELPER not in ' '.join(given.values())
    # the runner's own settings (count, keys and values) are in no environment of the runner itself
    assert not any(GIT_SETTING.fullmatch(name) for name in os.environ)
