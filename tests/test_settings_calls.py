"""The runner compares a folder's `.claude` with main's by git's object ids, and only where main has a file.
What main does not have is named, and not read: a folder of hundreds of files that main does not have costs
no git call, and a session starts or is refused as before.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from test_branch_settings import MAIN, RULE, _seed

from kairos.errors import Refused
from kairos.runner import workspace
from kairos.runner.workspace import Workspaces


@pytest.fixture
def counted(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Every git call the runner makes from here on, by its words."""
    calls: list[tuple[str, ...]] = []
    real = workspace._git_run

    def counting(start: Any, folder: Path, words: tuple[str, ...], *rest: Any) -> str:
        calls.append(words)
        return real(start, folder, words, *rest)

    monkeypatch.setattr(workspace, '_git_run', counting)
    return calls


def hashed(calls: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    return [words for words in calls if words and words[0] == 'hash-object']


def test_a_folder_main_does_not_have_is_named_once_and_not_read(
    tmp_path: Path, repo: Path, counted: list[tuple[str, ...]]
) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    memory = folder / '.claude' / 'projects' / 'memory'
    memory.mkdir(parents=True)
    for n in range(400):
        (memory / f'note-{n}.md').write_text(f'note {n}')
    counted.clear()

    with pytest.raises(
        Refused, match=re.escape('.claude/projects is a folder here, and main does not have it')
    ):
        ws.same_settings('thing', 'main', folder)
    assert len(hashed(counted)) == 1  # the one file main has as a file: .claude/settings.json, and no other


def test_a_file_main_has_is_still_compared_by_what_git_stores(
    tmp_path: Path, repo: Path, counted: list[tuple[str, ...]]
) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    counted.clear()
    ws.same_settings('thing', 'main', folder)  # the same as main: it starts
    assert len(hashed(counted)) == 1

    (folder / '.claude' / 'settings.json').write_text('{"hooks": {"Stop": []}}')
    with pytest.raises(Refused, match=r'settings\.json differs'):
        ws.same_settings('thing', 'main', folder)
