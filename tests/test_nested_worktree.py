"""The folder of a finished branch that holds a git worktree of its own is kept: git's check of that folder
does not look into it, so work there that was never committed would go with it."""

from pathlib import Path

import pytest
from conftest import git

from kairos.runner import workspace
from kairos.runner.config import Config
from kairos.runner.run import Runner


def test_a_folder_with_a_worktree_in_it_is_kept_and_the_reason_is_said_once(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repos = (str(repo).lower().removesuffix('.git'),)
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)  # its folder was handed out long ago
    runner = Runner(Config('http://127.0.0.1:9', 'k', repos, root=tmp_path / 'A'), {})
    folder = runner.spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.gitignore').write_text('.claude/worktrees/\n')
    git(folder, 'add', '.gitignore')
    git(folder, 'commit', '-qm', 'ignore')
    git(folder, 'push', '-q', 'origin', 'story/T-1')
    nested = folder / '.claude' / 'worktrees' / 'sub'
    git(folder, 'worktree', 'add', '-q', '-b', 'sub', str(nested))
    (nested / 'precious').write_text('never committed')
    runner._projects = [{'id': 'thing', 'repo': str(repo), 'branch': 'main', 'closed': ['story/T-1']}]
    runner._listed.set()  # as the first report would

    for _ in range(2):
        runner._fetched.clear()  # each round looks at the server again
        runner._tidy(runner._branches(), [])
    assert (nested / 'precious').read_text() == 'never committed'
    out = capsys.readouterr().out
    assert out.count('kept the folder of the finished branch story/T-1') == 1 and 'a git worktree' in out

    git(folder, 'worktree', 'remove', '--force', str(nested))
    runner._fetched.clear()
    runner._tidy(runner._branches(), [])
    assert not folder.exists()  # nothing in the way any more
