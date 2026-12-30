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


@pytest.mark.parametrize('inside', ['.claude/worktrees/sub', '.claude/worktrees/main', 'work/sub'])
def test_a_worktree_in_a_tickets_folder_is_left_out_and_every_branch_is_still_told(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str], inside: str
) -> None:
    """KAI-439: one such folder made the runner tell no branch of the project at all. Its name does not make
    it one of the runner's: `main` and `work` are what the runner calls its own."""
    repos = (str(repo).lower().removesuffix('.git'),)
    runner = Runner(Config('http://127.0.0.1:9', 'k', repos, root=tmp_path / 'A'), {})
    folder = runner.spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    other = runner.spaces.for_branch('thing', str(repo), 'main', 'story/T-2')
    (other / 'new').write_text('not committed')
    runner._projects = [{'id': 'thing', 'repo': str(repo), 'branch': 'main', 'closed': []}]
    before = {one['name']: one for one in runner._branches()['thing']}
    assert before['story/T-2']['folder'] == str(other) and before['story/T-2']['dirty']

    nested = folder / inside
    git(folder, 'worktree', 'add', '-q', '-b', 'sub', str(nested))
    capsys.readouterr()
    for _ in range(2):
        told = {one['name']: one for one in runner._branches()['thing']}
    assert told['story/T-2'] == before['story/T-2']
    assert told['story/T-1']['folder'] == str(folder)
    assert str(nested) not in [one['folder'] for one in told.values()]
    assert told['sub']['folder'] == ''  # the branch is in the clone: untold, the hub would take it for gone
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and str(nested) in lines[0] and 'not a folder the runner keeps' in lines[0]
