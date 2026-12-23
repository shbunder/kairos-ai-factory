"""A project starts with its states, agents and workers; a reviewer closes its ticket once its branch is on
the main branch; a ticket of no known type is refused."""

import pytest

from kairos import projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.store import Store
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def sees(store: Store, **ahead: int) -> None:
    """What a machine tells of the branches: how many commits of each are not on the main branch."""
    one = {'at': 1, 'behind': 0, 'files': [], 'remote': True, 'dirty': False}
    seen = [{**one, 'name': f'story/{key.replace("_", "-")}', 'ahead': n} for key, n in ahead.items()]
    floor_sessions.report(store, 'box', {**BOX, 'setup': {'thing': {}}, 'branches': {'thing': seen}})


def state(store: Store, key: str) -> str:
    return tickets.get(store, 'thing', key)['state']


def test_a_ticket_of_no_known_type_is_made_nor_changed(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    with pytest.raises(Refused, match='A ticket is one of: story, bug, finding, task\\.'):
        tickets_write.add(store, OWNER, project, 'Together', type='epic')
    with pytest.raises(Refused, match='A ticket is one of: story, bug, finding, task\\.'):
        tickets_write.edit(store, OWNER, project, 'T-1', type='epic')
    assert [(t['key'], t['type']) for t in tickets.board(store, OWNER, project)] == [('T-1', 'story')]


def test_a_new_project_goes_from_idea_to_done_with_a_builder_and_a_reviewer(
    store: Store, project: str
) -> None:
    settings = projects.get(store, project)['settings']
    assert [s['id'] for s in settings['states']] == ['idea', 'ready', 'building', 'built', 'done', 'dropped']
    assert [one['id'] for one in settings['agents']] == ['orchestrator', 'builder', 'reviewer']
    assert settings['workers'] == {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'}


def test_an_old_project_with_no_agent_after_building_gets_the_reviewer_and_a_cleared_one_stays_empty(
    store: Store, project: str
) -> None:
    projects.update(store, OWNER, project, settings={'workers': {'ready': 'builder', 'building': 'builder'}})
    assert projects.get(store, project)['settings']['workers']['built'] == 'reviewer'
    projects.update(
        store, OWNER, project, settings={'workers': {'ready': 'builder', 'building': 'builder', 'built': ''}}
    )
    assert projects.get(store, project)['settings']['workers'] == {
        'ready': 'builder', 'building': 'builder', 'built': '',
    }  # fmt: skip


def test_a_reviewer_closes_its_ticket_once_its_branch_is_on_main(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='ready')
    tickets_move.move(store, OWNER, project, 'T-1', 'built')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    reviewer = who_has(store, make_key(store, 'agent', 'a session', project, id))
    assert reviewer is not None and shared.session(store, id)['role'] == 'reviewer'
    sees(store, T_1=2)
    with pytest.raises(Refused, match='An agent does not move it'):
        tickets_move.move(store, reviewer, project, 'T-1', 'done', 'The check passed on main.')
    by_hand = Who('agent', 'a laptop', project)  # a session opened by hand: the person at work
    with pytest.raises(tickets.Unproven, match='T-1 does not close: 2 commits of story/T-1 not on main'):
        tickets_move.move(store, by_hand, project, 'T-1', 'done', 'The check passed on main.')
    assert state(store, 'T-1') == 'built'
    sees(store, T_1=0)
    assert (
        tickets_move.move(store, by_hand, project, 'T-1', 'done', 'The check passed on main.')['state']
        == 'done'
    )
