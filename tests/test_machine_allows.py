"""A machine says which projects its runner.toml allows, by the repositories it reports, so the settings page
of a project can say so before the machine has fetched it."""

import pytest

from kairos import projects
from kairos.floor import machines, sessions
from kairos.store import Store
from kairos.who import GUEST, MEMBER, OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}


def _box(store: Store) -> dict:
    (box,) = machines.machines_for(store, OWNER)
    return box


def test_a_machine_that_allows_a_project_names_it(store: Store, project: str) -> None:
    sessions.hello(store, 'box', {**BOX, 'repos': ['github.com/someone/*']})
    assert _box(store)['report']['allows'] == ['thing']


def test_a_machine_that_does_not_allow_a_project_names_none(store: Store, project: str) -> None:
    sessions.hello(store, 'box', {**BOX, 'repos': ['github.com/other/*']})
    assert _box(store)['report']['allows'] == []


def test_a_machine_with_an_older_runner_says_nothing_of_what_it_allows(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    assert 'allows' not in _box(store)['report']


@pytest.mark.parametrize('role', [MEMBER, GUEST])
def test_a_member_or_guest_is_told_only_of_the_projects_they_see(
    store: Store, project: str, role: str
) -> None:
    projects.create(
        store,
        OWNER,
        'other',
        'Other',
        'Does other things.',
        'https://github.com/someone/other.git',
        {'prefix': 'O'},
    )
    sessions.hello(store, 'box', {**BOX, 'repos': ['github.com/someone/*']})
    assert sorted(_box(store)['report']['allows']) == ['other', 'thing']
    one = Who('person', 'bob', id='bob', roles={'thing': role})
    (box,) = machines.machines_for(store, one)
    assert box['report']['allows'] == ['thing']
