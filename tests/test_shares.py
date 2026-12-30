"""The shares of the projects: the owner divides 100% over them. A new project gets an equal part, an
archived one
gives its part back. The owner divides the whole pie at once."""

import pytest
from conftest import REPO

from kairos import projects, shares
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER, Who

AGENT = Who('agent', 'a laptop')


def add(store: Store, id: str) -> None:
    projects.create(store, OWNER, id, id.title(), '', REPO.replace('thing', id), {'prefix': id[:1].upper()})


def divide(store: Store, **told: float) -> dict[str, float]:
    return shares.divide(store, OWNER, told)


def test_the_first_project_has_the_whole_pie(store: Store, project: str) -> None:
    assert shares.of(store) == {'thing': pytest.approx(100.0)}


def test_a_new_project_gets_an_equal_part_and_the_others_give_way(store: Store, project: str) -> None:
    add(store, 'alpha')
    assert shares.of(store) == {'alpha': pytest.approx(50.0), 'thing': pytest.approx(50.0)}
    add(store, 'beta')
    assert shares.of(store) == {p: pytest.approx(100 / 3) for p in ('alpha', 'beta', 'thing')}


def test_a_new_project_keeps_the_proportions_of_the_others(store: Store, project: str) -> None:
    add(store, 'alpha')
    divide(store, thing=80, alpha=20)
    add(store, 'beta')  # beta gets 1/3; thing and alpha keep their ratio of 4 to 1
    got = shares.of(store)
    assert got['beta'] == pytest.approx(100 / 3)
    assert got['thing'] / got['alpha'] == pytest.approx(4.0)
    assert sum(got.values()) == pytest.approx(100.0)


def test_the_owner_divides_the_whole_pie_at_once(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    assert divide(store, thing=50, alpha=35, beta=15) == {'thing': 50.0, 'alpha': 35.0, 'beta': 15.0}
    assert shares.of(store) == {'thing': 50.0, 'alpha': 35.0, 'beta': 15.0}


def test_an_archived_project_gives_its_part_back_to_the_others(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    divide(store, thing=50, alpha=25, beta=25)
    projects.update(store, OWNER, 'beta', archived=True)
    got = shares.of(store)
    assert set(got) == {'thing', 'alpha'}
    assert got['thing'] == pytest.approx(100 * 50 / 75)
    assert got['alpha'] == pytest.approx(100 * 25 / 75)
    assert sum(got.values()) == pytest.approx(100.0)


def test_a_project_that_comes_back_gets_an_equal_part_again(store: Store, project: str) -> None:
    add(store, 'alpha')
    projects.update(store, OWNER, 'alpha', archived=True)
    assert shares.of(store) == {'thing': pytest.approx(100.0)}
    projects.update(store, OWNER, 'alpha', archived=False)
    assert shares.of(store) == {'alpha': pytest.approx(50.0), 'thing': pytest.approx(50.0)}


def test_a_paused_project_has_none_and_comes_back(store: Store, project: str) -> None:
    add(store, 'alpha')
    assert divide(store, thing=100, alpha=0) == {'alpha': 0.0, 'thing': 100.0}
    assert divide(store, thing=50, alpha=50) == {'alpha': 50.0, 'thing': 50.0}


def test_a_project_from_before_shares_has_an_equal_part(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    store.run('UPDATE projects SET share = NULL')  # as projects were before shares: none has one
    assert shares.of(store) == {p: pytest.approx(100 / 3) for p in ('alpha', 'beta', 'thing')}


def test_only_the_owner_divides_the_pie(store: Store, project: str) -> None:
    add(store, 'alpha')
    with pytest.raises(Refused, match='Only the owner'):
        shares.divide(store, AGENT, {'thing': 10, 'alpha': 90})
    assert shares.of(store)['alpha'] == pytest.approx(50.0)


@pytest.mark.parametrize('bad', [-1, 100.5, 'half', True, None])
def test_a_share_is_a_number_from_0_to_100(store: Store, project: str, bad: object) -> None:
    add(store, 'alpha')
    with pytest.raises(Refused, match='from 0 to 100'):
        shares.divide(store, OWNER, {'thing': 50, 'alpha': bad})
    assert shares.of(store)['alpha'] == pytest.approx(50.0)


@pytest.mark.parametrize('told', [{'thing': 50, 'alpha': 40}, {'thing': 60, 'alpha': 50}])
def test_shares_that_do_not_make_100_are_refused(store: Store, project: str, told: dict[str, float]) -> None:
    add(store, 'alpha')
    with pytest.raises(Refused, match='must make 100%'):
        shares.divide(store, OWNER, told)
    assert shares.of(store)['alpha'] == pytest.approx(50.0)


@pytest.mark.parametrize('told', [{'thing': 100}, {'thing': 50, 'alpha': 25, 'gone': 25}, {}, None])
def test_the_shares_name_every_project_that_is_there(store: Store, project: str, told: object) -> None:
    add(store, 'alpha')
    with pytest.raises(Refused):
        shares.divide(store, OWNER, told)
    assert shares.of(store) == {'alpha': pytest.approx(50.0), 'thing': pytest.approx(50.0)}


def test_the_pie_stays_at_100_when_archiving_leaves_one_project(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    divide(store, thing=50, beta=50, alpha=0)
    projects.update(store, OWNER, 'thing', archived=True)
    projects.update(store, OWNER, 'beta', archived=True)
    assert shares.of(store) == {'alpha': pytest.approx(100.0)}
    assert sum(shares.of(store).values()) == pytest.approx(100.0)
