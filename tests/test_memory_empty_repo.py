"""The orchestrator starts for a project whose repository has no commit yet (KAI-193): its folder is the empty
clone, there are no settings of main to compare with, and main gives no memory."""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git, until

from kairos.errors import Refused
from kairos.floor import orchestrator as floor_orchestrator
from kairos.runner.workspace import Workspaces
from kairos.who import OWNER


def emptied(repo: Path) -> None:
    """The same address, with no commit and no branch."""
    shutil.rmtree(repo)
    git(repo.parent, 'init', '-q', '--bare', '-b', 'main', str(repo))


def first_commit(repo: Path, tmp_path: Path, branch: str = 'main') -> None:
    git(tmp_path / 'first', 'push', '-q', str(repo), f'HEAD:refs/heads/{branch}')


def test_the_orchestrator_starts_and_answers_for_an_empty_repository(
    go: Callable[..., Floor], repo: Path
) -> None:
    emptied(repo)
    it = go()
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'How are we doing?')
    until(lambda: len(floor_orchestrator.thread(it.store, OWNER, 'thing')) == 2)
    said = floor_orchestrator.thread(it.store, OWNER, 'thing')[-1]
    assert said['who'] == 'orchestrator' and said['text'].endswith(':\nHow are we doing?')
    one = floor_orchestrator.orchestrator(it.store, 'thing') or pytest.fail('it is not there')
    it.reaches(one['id'], 'idle')


def test_its_folder_follows_main_once_there_is_a_commit(repo: Path, tmp_path: Path) -> None:
    emptied(repo)
    spaces = Workspaces(tmp_path / 'kairos')
    folder = spaces.for_reading('thing', str(repo), 'main')
    spaces.same_settings('thing', 'main', folder)
    first_commit(repo, tmp_path)
    assert spaces.for_reading('thing', str(repo), 'main') == folder
    assert (folder / 'README.md').is_file()
    spaces.same_settings('thing', 'main', folder)


def test_settings_in_the_folder_of_an_empty_repository_still_stop_the_start(
    repo: Path, tmp_path: Path
) -> None:
    emptied(repo)
    spaces = Workspaces(tmp_path / 'kairos')
    folder = spaces.for_reading('thing', str(repo), 'main')
    (folder / '.claude').mkdir()
    (folder / '.claude' / 'settings.json').write_text('{}')
    with pytest.raises(Refused, match=r'settings\.json'):
        spaces.same_settings('thing', 'main', folder)


def test_a_repository_with_commits_but_no_main_is_not_empty(repo: Path, tmp_path: Path) -> None:
    emptied(repo)
    first_commit(repo, tmp_path, 'other')
    with pytest.raises(Refused, match='could not be read'):
        Workspaces(tmp_path / 'kairos').for_reading('thing', str(repo), 'main')


def test_a_repository_that_lost_its_branches_is_not_taken_for_a_new_one(repo: Path, tmp_path: Path) -> None:
    spaces = Workspaces(tmp_path / 'kairos')
    folder = spaces.for_reading('thing', str(repo), 'main')
    emptied(repo)
    with pytest.raises(Refused, match='could not be read'):  # its folder has the files from before
        spaces.for_reading('thing', str(repo), 'main')
    with pytest.raises(Refused):
        spaces.same_settings('thing', 'main', folder)
