"""Decisions: the hub says which are the owner's, whatever a session calls them, and who made each one."""

import pytest
from conftest import AGENT

from kairos import projects, sorting
from kairos.errors import Refused
from kairos.store import Row, Store
from kairos.who import OWNER


def sorted_as(store: Store, kind: str, text: str = 'Use one table') -> str:
    return sorting.sort(projects.get(store, 'thing')['settings'], kind, text)[1]


@pytest.mark.parametrize('kind', ['live', 'money', 'data', 'kairos', 'product', 'no-way-back', 'done'])
def test_an_important_kind_is_the_owners(store: Store, project: str, kind: str) -> None:
    assert 'yours to decide' in sorted_as(store, kind)


def test_what_is_not_important_is_not_the_owners(store: Store, project: str) -> None:
    assert sorted_as(store, 'how') == sorted_as(store, 'work') == ''


def test_a_kind_that_is_unclear_is_the_owners(store: Store, project: str) -> None:
    assert 'unclear' in sorted_as(store, '')
    assert 'no kind this project knows' in sorted_as(store, 'trifle')


@pytest.mark.parametrize(
    ('text', 'points_to'),
    [
        ('Deploy it tonight', 'Putting a new version live'),
        ('Buying a bigger plan', 'Spending real money'),
        ('We are deleting the old customer data', 'Deleting data'),
        ('Dropped the table with visits', 'Deleting data'),
        ('Run make install', 'Installing a new Kairos'),
        ('This is irreversible', 'cannot be undone'),
    ],
)
def test_calling_it_something_small_does_not_help(
    store: Store, project: str, text: str, points_to: str
) -> None:
    assert points_to in sorted_as(store, 'how', text)


def test_everyday_words_are_not_signs(store: Store, project: str) -> None:
    for text in ('Delete the unused function. Keep the data class', 'Good lives', 'A payload of bytes'):
        assert sorted_as(store, 'how', text) == ''


def test_a_project_adds_what_is_the_owners_there(store: Store, project: str) -> None:
    mail = {'id': 'mail', 'name': 'Writing to customers', 'owner': True, 'signs': ['mail customer']}
    projects.update(store, OWNER, project, settings={'decision_kinds': [*sorting.KINDS, mail]})
    assert 'Writing to customers' in sorted_as(store, 'how', 'Mails all customers')


def test_only_the_owner_changes_the_kinds(store: Store, project: str) -> None:
    free: list[Row] = [{'id': 'all', 'name': 'Anything', 'owner': False}]
    with pytest.raises(Refused, match='Only the owner can change decision_kinds'):
        projects.update(store, AGENT, project, settings={'decision_kinds': free})
    with pytest.raises(Refused, match='Only the owner can change decision_kinds'):
        projects.create(store, AGENT, 'fresh', 'Fresh', settings={'decision_kinds': free})
    projects.update(store, OWNER, project, settings={'decision_kinds': free})
    assert sorted_as(store, 'all') == ''
    assert sorted_as(store, 'data') and sorted_as(store, 'all', 'Wipe it')  # these no setting takes away


@pytest.mark.parametrize(
    'wrong',
    [
        {'id': 'data', 'name': 'Data', 'owner': False},
        {'id': 'No Good', 'name': 'x', 'owner': True},
        {'id': 'x', 'name': ' ', 'owner': True},
        {'id': 'x', 'name': 'x'},
        {'id': 'x', 'name': 'x', 'owner': 'no'},
        {'id': 'x', 'name': 'x', 'owner': True, 'signs': ['?']},
        {'id': 'x', 'name': 'x', 'owner': True, 'free': True},
        {'id': 'how', 'name': 'Twice', 'owner': True},
        'x',
    ],
)
def test_a_list_of_kinds_that_says_nothing_clear_is_refused(store: Store, project: str, wrong: Row) -> None:
    with pytest.raises(Refused):
        projects.update(store, OWNER, project, settings={'decision_kinds': [*sorting.KINDS, wrong]})


def test_a_project_from_before_has_the_kinds_too(store: Store, project: str) -> None:
    store.run("UPDATE projects SET settings = json_remove(settings, '$.decision_kinds')")
    assert sorted_as(store, 'product') and not sorted_as(store, 'how')
