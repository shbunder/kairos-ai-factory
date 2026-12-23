"""The places the owner used to choose by hand (*Where the project runs*, *Runs on*) are gone: the settings do
not hold them, what was held is dropped and the page says so once, and each ticket says in one sentence where
its work runs, and why. Asking for a machine when a session is started by hand stays."""

import pytest

from kairos import projects, tickets_write
from kairos.errors import Refused
from kairos.floor import place as floor_place
from kairos.floor import sessions
from kairos.store import Store
from kairos.who import OWNER

MAC = {'name': 'Mac', 'agents': ['claude-code'], 'room': 2, 'has': ['linux', 'xcodebuild']}
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'has': ['linux']}


def ticket(store: Store, project: str, key: str, **fields: object) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key=key, state='ready', **fields)


def test_the_settings_do_not_take_a_machine_any_more(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='Unknown settings: machine'):
        projects.update(store, OWNER, project, settings={'machine': 'box'})
    agents = projects.get(store, project)['settings']['agents']
    with pytest.raises(Refused, match='An agent has an id, a name, how many it does at_once'):
        projects.update(
            store, OWNER, project, settings={'agents': [{**agents[0], 'machine': 'box'}, *agents[1:]]}
        )


def test_what_was_chosen_by_hand_is_dropped_and_the_owner_is_told_once(store: Store, project: str) -> None:
    kept = projects.get(store, project)['settings']
    old = {**kept, 'machine': 'box', 'agents': [{**one, 'machine': 'box'} for one in kept['agents']]}
    store.set('projects', {'id': project}, settings=old)  # as an earlier version kept it

    floor_place.tell_places(store)
    stored = store.one('SELECT settings FROM projects WHERE id = ?', project)['settings']
    assert 'machine' not in stored and all('machine' not in one for one in stored['agents'])
    told = [row['question'] for row in store.all('SELECT * FROM asks WHERE project = ?', project)]
    assert told == ['Where the project runs and Runs on are gone: Kairos picks the place by itself now.']

    floor_place.tell_places(store)  # the next round says nothing more
    assert len(store.all('SELECT * FROM asks WHERE project = ?', project)) == 1


def test_a_project_that_chose_nothing_is_not_told(store: Store, project: str) -> None:
    floor_place.tell_places(store)
    assert store.all('SELECT * FROM asks WHERE project = ?', project) == []


def test_a_started_ticket_says_where_it_runs_and_why(store: Store, project: str) -> None:
    sessions.hello(store, 'mac', MAC)
    sessions.hello(store, 'box', BOX)
    ticket(store, project, 'T-1', needs=['xcodebuild'])
    sessions.start(store, OWNER, project, 'T-1')
    said = store.one("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'start'")['text']
    assert said == 'A builder starts. Runs on Mac: it needs xcodebuild.'


def test_a_ticket_that_fits_both_runs_on_the_machine_not_kept_for_other_work(
    store: Store, project: str
) -> None:
    sessions.hello(store, 'mac', MAC)
    sessions.hello(store, 'box', BOX)
    ticket(store, project, 'T-1')
    ticket(store, project, 'T-2', needs=['xcodebuild'])  # waits, and only the Mac can do it
    projects.update(store, OWNER, project, settings={'coordinator': True})  # so that Kairos starts it there
    sessions.start(store, OWNER, project, 'T-1')
    said = store.one("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'start'")['text']
    assert said == 'A builder starts. Runs on Box: Mac is kept for work that only it can do.'


def test_a_machine_asked_for_by_hand_still_runs_the_session(store: Store, project: str) -> None:
    sessions.hello(store, 'mac', MAC)
    sessions.hello(store, 'box', BOX)
    ticket(store, project, 'T-1')
    one = sessions.start(store, OWNER, project, 'T-1', machine='mac')
    assert one['machine'] == 'mac'
    said = store.one("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'start'")['text']
    assert said == 'A builder starts. Runs on Mac: it was asked for.'


def test_own_machines_come_before_a_place_outside_them_whatever_is_free(store: Store, project: str) -> None:
    through = {'claude-cloud': {'far': True, 'place': "Claude's cloud"}}
    sessions.hello(store, 'box', {'name': 'Box', 'agents': ['claude-cloud'], 'where': through, 'room': 9})
    sessions.hello(store, 'mac', {'name': 'Mac', 'agents': ['claude-cloud'], 'room': 1})
    projects.update(store, OWNER, project, settings={'agent': 'claude-cloud'})
    ticket(store, project, 'T-1')
    assert sessions.start(store, OWNER, project, 'T-1')['machine'] == 'mac'  # the Box has more places free
