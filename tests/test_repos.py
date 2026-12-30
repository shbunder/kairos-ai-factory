"""A project has one repository: no other project has the same, and a machine is told what to keep of it."""

from pathlib import Path

import pytest

from kairos import projects, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.hub_runner import _repos
from kairos.runner.workspace import Workspaces
from kairos.store import Store
from kairos.who import OWNER


def test_no_two_projects_share_a_repository(store: Store, project: str) -> None:
    projects.create(store, OWNER, 'other', 'Other', '', 'https://github.com/someone/other', {'prefix': 'O'})
    with pytest.raises(Refused, match='already belongs to the project thing'):
        projects.update(store, OWNER, 'other', repo='git@github.com:Someone/thing.git')


def test_a_project_is_found_by_its_repository_however_it_is_written(store: Store, project: str) -> None:
    found = projects.by_repo(store, 'git@github.com:Someone/thing.git')
    assert found is not None and found['id'] == 'thing'
    assert projects.by_repo(store, 'https://github.com/someone/else') is None


def test_a_machine_is_told_the_repository_and_which_branches_are_done(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Work', key='T-2')
    tickets_write.edit(store, OWNER, 'thing', 'T-2', branch='story/T-2')
    tickets_move.move(store, OWNER, 'thing', 'T-2', 'done')
    (told,) = _repos(store)
    assert told == {'id': 'thing', 'repo': projects.get(store, 'thing')['repo'], 'branch': 'main'} | {
        'closed': ['story/T-2'],
        'finished': [],  # no machine sees it, so nothing says that its work is on main
        'branches': [],  # a project with one branch lists none (KAI-320)
    }


def test_the_folders_on_a_machine_go_by_the_project(repo: Path, tmp_path: Path) -> None:
    spaces = Workspaces(tmp_path / 'work')
    assert (spaces.for_branch('thing', str(repo), 'main', 'story/T-1') / 'README.md').exists()
    for bad in ('thing/../x', 'thing.kit'):
        with pytest.raises(Refused, match='not a project id'):
            spaces.for_reading(bad, str(repo), 'main')
