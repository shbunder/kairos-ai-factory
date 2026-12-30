"""The change-over of a project to phases of steps (KAI-335): a session that runs through it gets no second
one beside it; a project with a ticket in every state is carried over by its table, and back; the owner is
shown the table before the switch, and the switch goes only on it. Each rule breaks one of these tests when
it is removed.
"""

import pytest
from test_phase_steps import BOX, _machine, _ticket

from kairos import changeover, projects, tickets, tickets_move
from kairos.errors import Refused
from kairos.floor import rules, sessions, shared
from kairos.floor.scene import Scene, Wish
from kairos.store import Store
from kairos.who import KAIROS, OWNER

PROJECT = 'thing'  # the project fixture's id, and the one test_phase_steps uses
STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
WORKERS = {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'}
AGENT = {'kind': 'agent'}


def _old(store: Store) -> None:
    """A project as it was before the change-over: no phases, and its flow is the old one."""
    projects.update(
        store, OWNER, PROJECT, settings={'states': STATES, 'workers': WORKERS, 'coordinator': True}
    )
    store.set('projects', {'id': PROJECT}, flow='old')


def _states(store: Store) -> dict[str, str]:
    return {
        row['key']: row['state']
        for row in store.all('SELECT key, state FROM tickets WHERE project = ?', PROJECT)
    }


def _switch(store: Store) -> dict[str, object]:
    shown = changeover.table(store, PROJECT)
    return changeover.switch(store, OWNER, PROJECT, shown['digest'])


def test_a_session_that_runs_through_the_switch_gets_no_second_one_beside_it(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='building')
    id = sessions.start(store, OWNER, PROJECT, 'T-1', machine='box')['id']
    _switch(store)
    assert shared.session(store, id)['crossed'] == 1
    with pytest.raises(Refused):  # beside it: the ticket has a session still
        sessions.start(store, OWNER, PROJECT, 'T-1', machine='box')
    sessions.end(store, id, 'ended')  # it ends without a finish
    assert store.one('SELECT 1 FROM results WHERE session = ?', id) is None  # no 'could not run' is written
    wish = Wish(tickets.get(store, PROJECT, 'T-1'), KAIROS, 'builder')
    why = rules.why_not(Scene(store, PROJECT), wish)
    assert why is not None and why.rule == rules.LEFT_UNDONE  # no second builder starts by itself


def test_a_crossed_session_that_could_not_run_is_not_tried_again_by_kairos(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='building')
    id = sessions.start(store, OWNER, PROJECT, 'T-1', machine='box')['id']
    _switch(store)
    assert shared.session(store, id)['crossed'] == 1
    sessions.end(
        store, id, 'failed', 'the machine went away', reason='machine'
    )  # a cause that passes by itself
    assert shared.session(store, id)['failed_for'] == 'machine'
    assert store.one('SELECT 1 FROM results WHERE session = ?', id) is None  # no result: Kairos wrote none
    wish = Wish(tickets.get(store, PROJECT, 'T-1'), KAIROS, 'builder')
    why = rules.why_not(Scene(store, PROJECT), wish)
    assert why is not None and why.rule == rules.LEFT_UNDONE  # not a retry: no 'could not run' is counted


def test_a_project_with_a_ticket_in_every_state_is_carried_over_by_its_table_and_back(
    store: Store, project: str
) -> None:
    _old(store)
    for key, state in zip(['T-0', 'T-1', 'T-2', 'T-3', 'T-4', 'T-5'], [s['id'] for s in STATES], strict=True):
        _ticket(store, key, state='ready' if state in ('done', 'dropped') else state)
        if state in ('done', 'dropped'):  # nobody adds a ticket in a closed state: it is moved there
            tickets_move.move(store, OWNER, PROJECT, key, state, 'Proven by a test.')
    before = _states(store)
    shown = changeover.table(store, PROJECT)
    assert [row['state'] for row in shown['rows']] == [s['id'] for s in STATES]  # every state has its row
    assert shown['phases'] == {
        'building': {'steps': [AGENT], 'back': 'building'},
        'built': {'steps': [AGENT], 'back': 'building'},
    }
    assert shown['problem'] == ''
    changeover.switch(store, OWNER, PROJECT, shown['digest'])
    row = projects.get(store, PROJECT)
    assert row['flow'] == 'steps'
    assert row['settings']['phases'] == shown['phases']  # the project now runs by its table
    assert _states(store) == before  # nobody moved a ticket to make it so

    changeover.undo(store, OWNER, PROJECT)
    row = projects.get(store, PROJECT)
    assert row['flow'] == 'old'
    assert row['settings']['phases'] == {}  # what it had before
    assert _states(store) == before


def test_the_owner_is_shown_the_table_and_the_switch_goes_only_on_it(store: Store, project: str) -> None:
    _old(store)
    _ticket(store, 'T-1', state='building')
    with pytest.raises(Refused):  # nothing was shown
        changeover.switch(store, OWNER, PROJECT, '')
    shown = changeover.table(store, PROJECT)
    assert {row['state'] for row in shown['rows']} == {s['id'] for s in STATES}
    projects.update(store, OWNER, PROJECT, settings={'workers': {**WORKERS, 'ready': 'reviewer'}})
    with pytest.raises(Refused):  # the table has changed since it was shown
        changeover.switch(store, OWNER, PROJECT, shown['digest'])
    assert projects.get(store, PROJECT)['flow'] == 'old'
    changeover.switch(store, OWNER, PROJECT, changeover.table(store, PROJECT)['digest'])
    kept = store.one('SELECT shown_table FROM changeovers WHERE project = ?', PROJECT)
    assert kept is not None and kept['shown_table']['rows'] == changeover.table(store, PROJECT)['rows']
    assert projects.get(store, PROJECT)['flow'] == 'steps'


def test_a_project_added_now_starts_on_steps_and_has_no_change_over_to_make(
    store: Store, project: str
) -> None:
    assert projects.get(store, PROJECT)['flow'] == 'steps'
    with pytest.raises(Refused):
        changeover.switch(store, OWNER, PROJECT, changeover.table(store, PROJECT)['digest'])
