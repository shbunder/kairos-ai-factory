"""A machine says which projects its runner.toml allows, by the repositories it reports, so the settings page
of a project can say so before the machine has fetched it."""

from kairos import floor
from kairos.store import Store
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}


def _box(store: Store) -> dict:
    (box,) = floor.machines_for(store, OWNER)
    return box


def test_a_machine_that_allows_a_project_names_it(store: Store, project: str) -> None:
    floor.hello(store, 'box', {**BOX, 'repos': ['github.com/someone/*']})
    assert _box(store)['report']['allows'] == ['thing']


def test_a_machine_that_does_not_allow_a_project_names_none(store: Store, project: str) -> None:
    floor.hello(store, 'box', {**BOX, 'repos': ['github.com/other/*']})
    assert _box(store)['report']['allows'] == []


def test_a_machine_with_an_older_runner_says_nothing_of_what_it_allows(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    assert 'allows' not in _box(store)['report']
