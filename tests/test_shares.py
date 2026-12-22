"""The shares of the projects: the owner divides 100% over them. A new project gets an equal part, an
archived one
gives its part back, and changing one changes the others in proportion."""

import pytest
from conftest import REPO

from kairos import projects, shares
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER, Who

AGENT = Who('agent', 'a laptop')


def add(store: Store, id: str) -> None:
    projects.create(store, OWNER, id, id.title(), '', REPO.replace('thing', id), {'prefix': id[:1].upper()})


def give(store: Store, id: str, share: float) -> dict[str, float]:
    return shares.set_by(store, OWNER, id, share)


def test_the_first_project_has_the_whole_pie(store: Store, project: str) -> None:
    assert shares.of(store) == {'thing': pytest.approx(100.0)}


def test_a_new_project_gets_an_equal_part_and_the_others_give_way(store: Store, project: str) -> None:
    add(store, 'alpha')
    assert shares.of(store) == {'alpha': pytest.approx(50.0), 'thing': pytest.approx(50.0)}
    add(store, 'beta')
    assert shares.of(store) == {p: pytest.approx(100 / 3) for p in ('alpha', 'beta', 'thing')}


def test_a_new_project_keeps_the_proportions_of_the_others(store: Store, project: str) -> None:
    add(store, 'alpha')
    give(store, 'thing', 80)  # thing 80, alpha 20
    add(store, 'beta')  # beta gets 1/3; thing and alpha keep their ratio of 4 to 1
    got = shares.of(store)
    assert got['beta'] == pytest.approx(100 / 3)
    assert got['thing'] / got['alpha'] == pytest.approx(4.0)
    assert sum(got.values()) == pytest.approx(100.0)


def test_changing_one_changes_the_others_in_proportion(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    give(store, 'thing', 50)  # alpha and beta had 25 each, so they keep their ratio
    assert shares.of(store) == {
        'thing': pytest.approx(50.0),
        'alpha': pytest.approx(25.0),
        'beta': pytest.approx(25.0),
    }
    give(store, 'alpha', 40)  # thing and beta keep their ratio of 50 to 25: 40 and 20 of the 60 left
    got = shares.of(store)
    assert got['alpha'] == pytest.approx(40.0)
    assert got['thing'] == pytest.approx(40.0)
    assert got['beta'] == pytest.approx(20.0)


def test_an_archived_project_gives_its_part_back_to_the_others(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    give(store, 'thing', 50)  # thing 50, alpha 25, beta 25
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


def test_at_zero_a_project_gets_no_share_and_the_others_have_the_pie(store: Store, project: str) -> None:
    add(store, 'alpha')
    give(store, 'alpha', 0)
    assert shares.of(store) == {'alpha': pytest.approx(0.0), 'thing': pytest.approx(100.0)}


def test_when_the_others_are_all_at_zero_they_split_what_is_left_equally(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    give(store, 'thing', 100)
    give(store, 'alpha', 0)
    give(store, 'beta', 0)
    give(store, 'thing', 40)  # the others have nothing to scale: the 60 left is split between them
    assert shares.of(store) == {
        'thing': pytest.approx(40.0),
        'alpha': pytest.approx(30.0),
        'beta': pytest.approx(30.0),
    }


def test_a_project_from_before_shares_has_an_equal_part(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    store.run('UPDATE projects SET share = NULL')  # as projects were before shares: none has one
    assert shares.of(store) == {p: pytest.approx(100 / 3) for p in ('alpha', 'beta', 'thing')}


def test_only_the_owner_divides_the_pie(store: Store, project: str) -> None:
    add(store, 'alpha')
    with pytest.raises(Refused, match='Only the owner'):
        shares.set_by(store, AGENT, 'alpha', 90)
    assert shares.of(store)['alpha'] == pytest.approx(50.0)


@pytest.mark.parametrize('bad', [-1, 100.5, 'half', True, None])
def test_a_share_is_a_number_from_0_to_100(store: Store, project: str, bad: object) -> None:
    add(store, 'alpha')
    with pytest.raises(Refused, match='from 0 to 100'):
        shares.set_by(store, OWNER, 'alpha', bad)
    assert shares.of(store)['alpha'] == pytest.approx(50.0)


def test_with_one_project_only_the_whole_pie_is_a_share(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='whole pie: 100%'):
        give(store, 'thing', 50)
    assert shares.of(store) == {'thing': pytest.approx(100.0)}
    assert give(store, 'thing', 100) == {'thing': pytest.approx(100.0)}


def test_the_pie_stays_at_100_when_archiving_leaves_one_project(store: Store, project: str) -> None:
    add(store, 'alpha')
    add(store, 'beta')
    give(store, 'alpha', 0)  # thing and beta share the pie; alpha has none
    projects.update(store, OWNER, 'thing', archived=True)
    projects.update(store, OWNER, 'beta', archived=True)
    assert shares.of(store) == {'alpha': pytest.approx(100.0)}
    assert sum(shares.of(store).values()) == pytest.approx(100.0)
    with pytest.raises(Refused, match='whole pie: 100%'):
        give(store, 'alpha', 50)
