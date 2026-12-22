"""A machine says as whom its sessions run: the owner, or a session user of its own. The hub keeps only those
two words; any other word, or none from an older runner, is not known, and the page says so."""

from pathlib import Path

from kairos.floor import machines
from kairos.floor import sessions as floor_sessions
from kairos.runner import config
from kairos.runner.run import Runner
from kairos.store import Store
from kairos.who import GUEST, MEMBER, OWNER, Who, make_key

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}


def _box(store: Store, who: Who = OWNER) -> dict:
    (box,) = machines.machines_for(store, who)
    return box


def test_a_machine_as_the_owner_says_its_sessions_run_as_the_owner(store: Store) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 'owner'})
    assert _box(store)['report']['run_as'] == 'owner'


def test_a_machine_as_a_session_user_says_so(store: Store) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 'session_user'})
    assert _box(store)['report']['run_as'] == 'session_user'


def test_an_older_runner_says_nothing_of_as_whom_its_sessions_run(store: Store) -> None:
    floor_sessions.hello(store, 'box', BOX)
    assert 'run_as' not in _box(store)['report']


def test_a_word_the_hub_does_not_know_counts_as_not_known_and_refuses_nothing(store: Store) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 'root', 'agents': ['claude-code']})
    box = _box(store)
    assert 'run_as' not in box['report'], box
    assert box['report']['agents'] == ['claude-code'], box  # the rest of the report still counts


def test_a_run_as_of_the_wrong_type_counts_as_not_known(store: Store) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 1})
    assert 'run_as' not in _box(store)['report']


def _member(role: str = MEMBER) -> Who:
    return Who('person', 'bob', id='bob', roles={'thing': role})


def test_a_member_on_the_owners_machine_is_never_told_as_you(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 'owner', 'repos': []})
    assert _box(store, _member())['report']['run_as'] == 'person'  # not 'owner': that word says "as you"


def test_a_member_is_told_of_a_session_user_in_words_for_them(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 'session_user', 'repos': []})
    assert _box(store, _member())['report']['run_as'] == 'other_user'
    assert _box(store)['report']['run_as'] == 'session_user'  # the owner is told the runner's word


def test_a_guest_who_sees_the_machine_is_told_in_the_members_words(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 'owner', 'repos': []})
    assert _box(store, _member(GUEST))['report']['run_as'] == 'person'


def test_a_member_is_not_told_a_word_the_hub_does_not_know(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'run_as': 'root', 'repos': []})
    assert 'run_as' not in _box(store, _member())['report']


def test_the_runner_tells_the_hub_as_the_owner_it_runs_as(tmp_path: Path, store: Store) -> None:
    key = make_key(store, 'machine', 'box')
    told = config.Config('https://hub.invalid', key, (), name='Box', kind='server', root=tmp_path, room='3')  # type: ignore[arg-type]
    assert Runner(told, {}).about()['run_as'] == 'owner'
