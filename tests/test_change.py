"""A change is everything inside it, or nothing. Inside another change, a failed part is undone on its own."""

import pytest

from kairos.errors import Refused
from kairos.store import Store


def archived(store: Store, project: str) -> int:
    return store.one('SELECT archived FROM projects WHERE id = ?', project)['archived']


def test_a_failed_change_undoes_what_it_did(store: Store, project: str) -> None:
    with pytest.raises(Refused), store.change():
        store.set('projects', {'id': project}, archived=1)
        raise Refused('It failed.')
    assert archived(store, project) == 0


def test_a_failed_change_inside_another_undoes_only_itself(store: Store, project: str) -> None:
    with store.change():
        store.set('projects', {'id': project}, archived=1)
        with pytest.raises(Refused), store.change():
            store.set('projects', {'id': project}, archived=0)
            raise Refused('The inner part failed.')
        assert archived(store, project) == 1  # the outer change goes on, as it did before the failure
    assert archived(store, project) == 1


def test_a_failure_that_goes_out_of_both_undoes_both(store: Store, project: str) -> None:
    with pytest.raises(Refused), store.change():
        store.set('projects', {'id': project}, archived=1)
        with store.change():
            store.set('projects', {'id': project}, archived=1)
            raise Refused('It failed.')
    assert archived(store, project) == 0
