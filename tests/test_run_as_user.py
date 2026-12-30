"""A runner under a Linux user of its own says so, and the hub passes that word on without any owner name.

The install guide (docs/install.md) runs the runner as a system user, kairos-run, not the owner. A runner
on Linux whose user has a uid below 1000 is such a user: its card says `user`. Anything else says `owner`, as
before. The hub passes `user` on to everybody, since it says nothing about who the owner is.
"""

import pytest

from kairos.floor import machines
from kairos.runner import machine
from kairos.who import Who


@pytest.mark.parametrize(
    'system,uid,word',
    [
        ('Linux', 998, 'user'),  # a system user, as `useradd --system` makes it
        ('Linux', 1000, 'owner'),  # the first ordinary user of a Linux machine
        ('Linux', 0, 'owner'),  # root reads everything: never said to be kept apart
        ('Darwin', 501, 'owner'),
        ('Darwin', 250, 'owner'),  # on a Mac only the owner's machine runs the runner
    ],
)
def test_the_runner_says_as_whom_it_runs(
    monkeypatch: pytest.MonkeyPatch, system: str, uid: int, word: str
) -> None:
    monkeypatch.setattr(machine.platform, 'system', lambda: system)
    monkeypatch.setattr(machine.os, 'getuid', lambda: uid)
    assert machine.run_as() == word


def test_the_hub_passes_the_word_of_a_runner_under_its_own_user_to_everybody() -> None:
    assert 'user' in machines.RUN_AS
    owner = Who(kind='owner', name='owner')
    person = Who(kind='person', name='someone')
    assert machines._run_as_for({'run_as': 'user'}, owner) == {'run_as': 'user'}
    assert machines._run_as_for({'run_as': 'user'}, person) == {'run_as': 'user'}
    # the owner's word is still told to others as `person`
    assert machines._run_as_for({'run_as': 'owner'}, person) == {'run_as': 'person'}


def test_the_page_has_a_sentence_for_the_word_user() -> None:
    from pathlib import Path

    home = (Path(__file__).parent.parent / 'src/kairos/web/js/machines.js').read_text()
    assert "user: '" in home or 'user: "' in home
    assert 'a Linux user of its own' in home
    assert 'not as the owner' in home
