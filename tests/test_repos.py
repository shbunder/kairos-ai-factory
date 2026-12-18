"""A project with several repositories: each ticket is for one of them, and each has folders of its own."""

from pathlib import Path

import pytest

from kairos import floor, hub, projects, tickets
from kairos.errors import Refused
from kairos.runner.workspace import Workspaces
from kairos.store import Store
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
AGENT = Who('agent', 'a laptop')
KIT = 'https://github.com/someone/thing-kit.git'


def two(store: Store) -> None:
    more = [{'name': 'kit', 'address': KIT, 'branch': 'trunk'}]
    projects.update(store, OWNER, 'thing', repos=more)


def test_only_the_owner_adds_a_repository_and_no_two_projects_share_one(store: Store, project: str) -> None:
    more = [{'name': 'kit', 'address': KIT}]
    with pytest.raises(Refused, match='owner'):
        projects.update(store, AGENT, 'thing', repos=more)
    projects.update(store, OWNER, 'thing', repos=more)
    projects.update(store, AGENT, 'thing', about='Still does things.', repos=more)  # the same: no change
    projects.create(store, OWNER, 'other', 'Other', '', 'https://github.com/someone/other', {'prefix': 'O'})
    with pytest.raises(Refused, match='already in use'):
        projects.update(
            store, OWNER, 'other', repos=[{'name': 'kit', 'address': 'git@github.com:someone/thing-kit'}]
        )
    with pytest.raises(Refused, match='already in use'):
        projects.update(
            store, OWNER, 'other', repos=[{'name': 'x', 'address': 'https://github.com/someone/other'}]
        )
    for bad in (
        [{'name': 'Kit!', 'address': KIT}],
        [{'name': 'a', 'address': KIT}] * 2,
        [{'name': 'a'}],
        'kit',
    ):
        with pytest.raises(Refused):
            projects.update(store, OWNER, 'thing', repos=bad)


def test_a_project_is_found_by_each_of_its_repositories(store: Store, project: str) -> None:
    two(store)
    found = projects.by_repo(store, 'git@github.com:Someone/thing-kit.git')
    assert found is not None and found['id'] == 'thing'


def test_a_ticket_is_for_a_repository_the_project_has(store: Store, project: str) -> None:
    two(store)
    with pytest.raises(Refused, match='no repository called tools'):
        tickets.add(store, OWNER, 'thing', 'Something', repo='tools')
    key = tickets.add(store, OWNER, 'thing', 'Something', repo='kit')['key']
    with pytest.raises(Refused, match='no repository called tools'):
        tickets.edit(store, OWNER, 'thing', key, repo='tools')
    assert tickets.get(store, 'thing', key)['repo'] == 'kit'


def test_a_session_works_in_the_repository_of_its_ticket(store: Store, project: str) -> None:
    two(store)
    tickets.add(store, OWNER, 'thing', 'In the first', key='T-1', state='ready')
    tickets.add(store, OWNER, 'thing', 'In the kit', key='T-2', state='ready', repo='kit')
    floor.hello(store, 'box', BOX)
    floor.start(store, OWNER, 'thing', 'T-1', '')
    floor.start(store, OWNER, 'thing', 'T-2', '')
    first, kit = sorted(floor.take(store, 'box'), key=lambda job: job['space'])
    assert (first['space'], first['base']) == ('thing', 'main') and 'thing-kit' not in first['repo']
    assert (kit['space'], kit['repo'], kit['base']) == ('thing.kit', KIT, 'trunk')
    assert 'the main branch is trunk' in kit['prompt'] and f'the repository kit: {KIT}' in kit['prompt']
    assert 'the repository' not in first['prompt']


def test_a_machine_is_told_every_repository_and_which_branches_are_done(store: Store, project: str) -> None:
    two(store)
    tickets.add(store, OWNER, 'thing', 'In the kit', key='T-2', repo='kit')
    tickets.edit(store, OWNER, 'thing', 'T-2', branch='story/T-2')
    tickets.move(store, OWNER, 'thing', 'T-2', 'done')
    told = {one['id']: one for one in hub._repos(store)}
    assert told['thing.kit'] == {'id': 'thing.kit', 'repo': KIT, 'branch': 'trunk', 'closed': ['story/T-2']}
    assert told['thing']['closed'] == []


def test_branches_of_two_repositories_are_never_taken_for_one(store: Store, project: str) -> None:
    two(store)
    tickets.add(store, OWNER, 'thing', 'In the first', key='T-1')
    tickets.add(store, OWNER, 'thing', 'In the kit', key='T-2', repo='kit')
    for key in ('T-1', 'T-2'):
        tickets.edit(store, OWNER, 'thing', key, branch='story/x')
    seen = {'name': 'story/x', 'at': 1, 'ahead': 1, 'behind': 0, 'files': []}
    floor.hello(store, 'box', BOX)
    floor.report(store, 'box', {**BOX, 'branches': {'thing': [seen], 'thing.kit': [seen]}})
    found = {b['name']: b['ticket'] for b in floor.branches(store, OWNER, 'thing')}
    assert found == {'story/x': 'T-1', 'kit:story/x': 'T-2'}
    floor.report(store, 'box', {**BOX, 'branches': {'thing': [seen], 'thing.kit': []}})
    assert [b['name'] for b in floor.branches(store, OWNER, 'thing')] == ['story/x']
    floor.report(store, 'box', {**BOX, 'branches': {'thing': [], 'thing.kit': [seen]}})
    assert [b['name'] for b in floor.branches(store, OWNER, 'thing')] == ['kit:story/x']


def test_what_a_branch_changes_is_asked_of_its_own_repository(store: Store, project: str) -> None:
    two(store)
    seen = {'name': 'story/x', 'at': 1, 'ahead': 1, 'behind': 0, 'files': []}
    floor.hello(store, 'box', BOX)
    floor.report(store, 'box', {**BOX, 'branches': {'thing.kit': [seen]}})
    floor.changes(store, OWNER, 'thing', 'kit:story/x')
    job = floor.take(store, 'box')[0]
    assert (job['space'], job['ref'], job['base'], job['branch']) == (
        'thing.kit',
        'story/x',
        'trunk',
        'kit:story/x',
    )


def test_each_repository_has_folders_of_its_own_on_a_machine(repo: Path, tmp_path: Path) -> None:
    spaces = Workspaces(tmp_path / 'work')
    first = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    kit = spaces.for_branch('thing.kit', str(repo), 'main', 'story/T-1')
    assert first != kit and (kit / 'README.md').exists()
    with pytest.raises(Refused, match='not a project id'):
        spaces.for_reading('thing/../x', str(repo), 'main')
