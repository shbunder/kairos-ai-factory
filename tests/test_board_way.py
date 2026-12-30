"""The board of the page (KAI-391): each ticket in progress has its way through the steps of the project's
flow, whatever the flow is; each ticket that waits to start has the kind of what holds it; and the wall of
days counts what History counts as finished."""

from datetime import datetime

from kairos import asks, history, projects, tickets_move, tickets_write
from kairos.floor import board, way
from kairos.store import Store, now
from kairos.who import OWNER, Who

AGENT = {'kind': 'agent'}
YES = {'kind': 'person', 'who': '@owner', 'look': False}


def _command(text: str) -> dict:
    return {
        'kind': 'command',
        'command': text,
        'minutes': 30,
        'where': 'ticket',
        'branch': '',
        'to': '',
        'one_at_a_time': False,
    }


FLOW = {
    'building': {'steps': [AGENT, _command('make check')], 'back': 'building'},
    'built': {'steps': [AGENT, YES], 'back': 'building'},
}  # Builder, make check, Reviewer, the owner's yes: four steps


def _project(store: Store, project: str, phases: dict) -> None:
    projects.update(store, OWNER, project, settings={'phases': phases, 'at_most': {}, 'lands': False})


def _ticket(store: Store, project: str, key: str, state: str, at: int = 0) -> None:
    tickets_write.add(store, OWNER, project, f'Ticket {key}', key=key)
    store.set(
        'tickets', {'project': project, 'key': key}, state=state, phase_steps={'state': state, 'at': at}
    )


def _ways(store: Store, project: str) -> dict:
    return {row['key']: row['way'] for row in board.board(store, OWNER, project, drawn=True)}


def test_a_ticket_stands_at_each_step_of_the_flow(store: Store, project: str) -> None:
    _project(store, project, FLOW)
    for key, state, at in (
        ('T-1', 'building', 0),
        ('T-2', 'building', 1),
        ('T-3', 'built', 0),
        ('T-4', 'built', 1),
    ):
        _ticket(store, project, key, state, at)
    _ticket(store, project, 'T-5', 'ready')
    got = _ways(store, project)
    assert [got[key]['at'] for key in ('T-1', 'T-2', 'T-3', 'T-4')] == [0, 1, 2, 3]
    assert got['T-5'] is None  # it waits to start: it is not on its way yet
    assert [step['kind'] for _, _, step in way.steps(store_settings(store))] == [
        'agent',
        'command',
        'agent',
        'person',
    ]


def store_settings(store: Store) -> dict:
    return projects.get(store, 'thing')['settings']


def test_a_ticket_sent_back_has_a_mark_at_the_step_it_came_back_from_until_it_passes_it(
    store: Store, project: str
) -> None:
    _project(store, project, FLOW)
    _ticket(store, project, 'T-1', 'building', 1)
    review = {
        'project': project,
        'ticket': 'T-1',
        'role': 'reviewer',
        'state': 'built',
        'summary': 'No.',
        'report': '',
    }
    store.add('results', session='s1', outcome='failed', at=now() - 60, **review)
    assert _ways(store, project)['T-1']['back'] == [2]
    store.add('results', session='s2', outcome='success', at=now(), **review)
    assert _ways(store, project)['T-1']['back'] == []  # it passed that step since
    store.add('results', session='s3', outcome='could_not_run', at=now() + 1, **review)
    assert _ways(store, project)['T-1']['back'] == []  # a session that could not run sent nothing back


def test_a_ticket_at_the_owners_yes_waits_for_the_owner(store: Store, project: str) -> None:
    _project(store, project, FLOW)
    _ticket(store, project, 'T-1', 'built', 1)
    got = _ways(store, project)['T-1']
    assert (got['at'], got['mark']) == (3, way.YOU)


def test_a_ticket_a_question_holds_waits_for_the_owner_where_it_stands(store: Store, project: str) -> None:
    _project(store, project, FLOW)
    _ticket(store, project, 'T-1', 'building', 1)
    asks.add(store, Who('agent', 'builder', project, 'over'), project, 'Blue or green?', ticket='T-1')
    got = _ways(store, project)['T-1']
    assert (got['at'], got['mark']) == (1, way.YOU)


def test_a_flow_with_other_steps_has_its_own_way(store: Store, project: str) -> None:
    settings = projects.get(store, project)['settings']
    states = [
        *[s for s in settings['states'] if s['column'] == 'backlog'],
        {'id': 'making', 'title': 'Making', 'column': 'active'},
        {'id': 'trying', 'title': 'Trying', 'column': 'active'},
        {'id': 'shipping', 'title': 'Shipping', 'column': 'active'},
        *[s for s in settings['states'] if s['column'] == 'closed'],
    ]
    phases = {
        'making': {'steps': [AGENT, _command('lint'), _command('test')], 'back': 'making'},
        'trying': {'steps': [_command('one'), _command('two'), YES, _command('three')], 'back': 'making'},
    }  # with Shipping, which has no phase, eight steps
    projects.update(
        store,
        OWNER,
        project,
        settings={'states': states, 'phases': phases, 'workers': {'making': 'builder'}, 'at_most': {}},
    )
    _ticket(store, project, 'T-1', 'trying', 3)
    _ticket(store, project, 'T-2', 'shipping')
    assert len(way.steps(store_settings(store))) == 8
    got = _ways(store, project)
    assert (got['T-1']['at'], got['T-2']['at']) == (6, 7)


def test_how_long_a_ticket_is_where_it_is_starts_with_its_last_move(store: Store, project: str) -> None:
    _project(store, project, FLOW)
    _ticket(store, project, 'T-1', 'ready')
    before = now()
    tickets_move.move(store, OWNER, project, 'T-1', 'building')
    assert _ways(store, project)['T-1']['since'] >= before


def test_each_ticket_that_waits_to_start_has_the_kind_of_what_holds_it(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2', 'T-3'):
        _ticket(store, project, key, 'ready')
    tickets_write.edit(store, OWNER, project, 'T-2', blocked_by=['T-1'])
    # Two reasons hold T-3: another ticket, and a question. It has one kind, the first of the hub's reasons.
    tickets_write.edit(store, OWNER, project, 'T-3', blocked_by=['T-1'])
    asks.add(store, Who('agent', 'builder', project, 'over'), project, 'Which colour?', ticket='T-3')
    rows = {row['key']: row for row in board.board(store, OWNER, project, drawn=True)}
    assert rows['T-1']['held'] == way.held(rows['T-1']['why']) != 'ticket'  # no machine is there in a test
    assert rows['T-2']['held'] == 'ticket'
    assert rows['T-3']['held'] == way.held(rows['T-3']['why']) == 'you'
    assert way.held({'rule': 'left', 'text': '', 'starts': True}) == way.STILL
    assert way.held({'rule': 'a rule nobody knows', 'text': '', 'starts': False}) == way.STILL


def test_the_wall_counts_what_history_counts_as_finished(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2', 'T-3'):
        _ticket(store, project, key, 'ready')
    projects.update(store, OWNER, project, settings={'lands': False})
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    tickets_move.move(store, OWNER, project, 'T-2', 'done')
    tickets_move.move(store, OWNER, project, 'T-3', 'dropped')
    wall = history.wall(store, OWNER, project, 7)
    today = datetime.now().date().isoformat()
    assert [day['day'] for day in wall['days']][-1] == today == wall['today']
    assert len(wall['days']) == 7
    days = history.days(store, OWNER, project, 'finished')['days']
    counted = {day['day']: day['n'] for day in days}
    assert {day['day']: day['n'] for day in wall['days'] if day['n']} == counted == {today: 2}
    assert [one['key'] for one in wall['days'][-1]['tickets']] == ['T-2', 'T-1']  # the last finished first


def test_the_page_of_a_ticket_has_the_same_way_and_hold_as_the_board(store: Store, project: str) -> None:
    """KAI-392: the ticket's own page draws the line of the board from what the hub says of that ticket."""
    _project(store, project, FLOW)
    for key, state, at in (('T-1', 'building', 1), ('T-2', 'built', 1)):
        _ticket(store, project, key, state, at)
    _ticket(store, project, 'T-3', 'ready')
    asks.add(store, Who('agent', 'builder', project, 'over'), project, 'Blue or green?', ticket='T-3')
    rows = {row['key']: row for row in board.board(store, OWNER, project, drawn=True)}
    for key in ('T-1', 'T-2', 'T-3'):
        one = board.ticket(store, OWNER, project, key)
        assert (one['way'], one['held']) == (rows[key]['way'], rows[key]['held']), key
    assert board.ticket(store, OWNER, project, 'T-3')['held'] == 'you'
