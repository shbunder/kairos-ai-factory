"""Related tickets built as one group (KAI-319): one builder, one session, one branch, a commit per ticket;
one check, one review and one landing for the whole group. A stand-in project and machine, as in
test_phase_steps.py: agents hand in their result with `finish`, the machine hands in its command, and Kairos
moves the tickets. Each rule is held by a test that fails without it."""

import pytest

from kairos import PROTOCOL, projects, tickets, tickets_group, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs, phases, results, sessions, shared
from kairos.floor.scene import Scene, Wish
from kairos.floor.words import _ticket_prompt
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who

ALLOWS = ['github.com/someone/*']
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'landing', 'title': 'Landing', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
CHECK = {'kind': 'command', 'command': 'make check', 'minutes': 30, 'where': 'ticket', 'branch': '', 'to': '',
         'one_at_a_time': False}  # fmt: skip
LAND = {**CHECK, 'command': 'make land', 'where': 'fresh', 'branch': 'main', 'one_at_a_time': True}
FLOW = {
    'building': {'steps': [{'kind': 'agent'}, CHECK], 'back': 'building'},
    'built': {'steps': [{'kind': 'agent'}], 'back': 'building'},
    'landing': {'steps': [LAND], 'back': 'building'},
}
THREE = ['T-1', 'T-2', 'T-3']


def _project(store: Store, *keys: str, needs: dict[str, list[str]] | None = None) -> None:
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS})
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES, 'coordinator': True, 'phases': FLOW, 'lands': False,
            'workers': {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'},
        },
    )  # fmt: skip
    for key in keys:
        tickets_write.add(
            store, OWNER, 'thing', key, key=key, state='ready', needs=(needs or {}).get(key, [])
        )


def _head(store: Store, branch: str, commit: str, *subjects: str) -> None:
    """The machine has seen the branch at this commit, with the subjects of its commits that main lacks."""
    data = {'commit': commit, 'at': 1, 'ahead': len(subjects), 'subjects': list(subjects)}
    store.put('branches', ('project', 'machine', 'name'), project='thing', machine='box', name=branch,
              data=data, seen=now())  # fmt: skip


def _ticket(store: Store, key: str) -> Row:
    return tickets.get(store, 'thing', key)


def _states(store: Store, *keys: str) -> list[str]:
    return [_ticket(store, key)['state'] for key in keys]


def _agent(id: str, store: Store) -> Who:
    return Who('agent', shared.session(store, id)['name'], 'thing', id)


def _hand_in(store: Store, id: str, outcome: str = 'success') -> None:
    results.finish(store, _agent(id, store), outcome, 'Done.', 'Built and checked.')
    sessions.end(store, id, 'ended')


def _command(store: Store, outcome: str, commit: str) -> Row:
    """The one command that waits runs on box, and hands in its outcome: its job."""
    phases.tick(store)
    (job,) = [one for one in jobs.take(store, 'box') if one['kind'] == 'command']
    result = {'outcome': outcome, 'sentence': f'The command {outcome}.', 'output': '', 'commit': commit}
    jobs.finished(store, 'box', job['id'], result=result)
    return job


def _command_jobs(store: Store) -> list[Row]:
    return store.all("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid")


def _builder_sessions(store: Store) -> list[Row]:
    return store.all("SELECT * FROM sessions WHERE project = 'thing' AND role = 'builder'")


def _why(store: Store, key: str) -> str:
    from kairos.floor.rules import why_not

    why = why_not(Scene(store, 'thing'), Wish(_ticket(store, key), KAIROS, 'builder'), place=False)
    return why.text if why else ''


def test_a_group_of_three_is_built_by_one_session_on_one_branch_and_moves_as_one(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    assert 'T-1' in _why(store, 'T-2')  # only the first starts: the others go with it
    with pytest.raises(Refused):
        sessions.start(store, OWNER, 'thing', 'T-2', machine='box')
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert _states(store, *THREE) == ['building'] * 3
    assert {_ticket(store, key)['branch'] for key in THREE} == {builder['branch']}
    told = store.one("SELECT id, payload FROM jobs WHERE session = ? AND kind = 'start'", builder['id'])
    assert all(key in told['payload']['prompt'] for key in THREE)
    branch = builder['branch']
    _head(store, branch, 'c1', 'T-3 Three', 'T-2 Two', 'T-1 One')
    _hand_in(store, builder['id'])
    _command(store, 'success', 'c1')  # one check, for the group
    assert _states(store, *THREE) == ['built'] * 3
    reviewer = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert reviewer['role'] == 'reviewer'
    _hand_in(store, reviewer['id'])
    assert _states(store, *THREE) == ['landing'] * 3
    landing = _command(store, 'success', 'c1')
    assert landing['branches'] == branch  # it lands as one branch
    assert landing['tickets'] == 'T-1 T-2 T-3'  # and the command is told each ticket of it
    assert _states(store, *THREE) == ['done'] * 3
    assert len(_builder_sessions(store)) == 1
    assert len(store.all("SELECT 1 FROM sessions WHERE role = 'reviewer'")) == 1
    assert len(_command_jobs(store)) == 2  # one check and one landing, not one per ticket


def test_a_group_does_not_go_on_while_one_of_its_tickets_has_no_commit_that_names_it(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    _head(store, builder['branch'], 'c1', 'T-3 Three', 'T-1 One and two, T-12 not')
    _hand_in(store, builder['id'])
    _command(store, 'success', 'c1')
    assert _states(store, *THREE) == ['building'] * 3  # sent back, all of them
    said = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")
    assert 'T-2' in said[-1]['text']


def test_one_ticket_taken_out_with_its_reason_does_not_hold_the_others(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    branch = builder['branch']
    tickets_group.take_out(store, _agent(builder['id'], store), 'thing', 'T-2', 'It needs a design first.')
    out = _ticket(store, 'T-2')
    assert (out['state'], out['group_of'], out['branch']) == ('idea', '', '')
    said = store.all("SELECT text FROM activity WHERE ticket = 'T-2' ORDER BY id")
    assert 'It needs a design first.' in said[-1]['text']
    _head(store, branch, 'c1', 'T-3 Three', 'T-1 One')
    _hand_in(store, builder['id'])
    _command(store, 'success', 'c1')
    assert _states(store, 'T-1', 'T-2', 'T-3') == ['built', 'idea', 'built']


def test_the_first_ticket_taken_out_hands_the_session_and_the_branch_to_the_next(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    tickets_group.take_out(store, OWNER, 'thing', 'T-1', 'Too big for now.')
    assert _ticket(store, 'T-2')['session'] == builder['id']
    assert shared.session(store, builder['id'])['ticket'] == 'T-2'
    assert _ticket(store, 'T-3')['group_of'] == 'T-2'
    assert _ticket(store, 'T-2')['branch'] == builder['branch']
    _head(store, builder['branch'], 'c1', 'T-3 Three', 'T-2 Two')
    _hand_in(store, builder['id'])
    _command(store, 'success', 'c1')
    assert _states(store, *THREE) == ['idea', 'built', 'built']


def test_tickets_that_need_different_machines_are_refused_as_a_group(store: Store, project: str) -> None:
    _project(store, *THREE, needs={'T-2': ['macos']})
    with pytest.raises(Refused, match='T-2'):
        tickets_group.make(store, OWNER, 'thing', THREE)
    assert all(_ticket(store, key)['group_of'] == '' for key in THREE)


def test_a_group_of_more_than_five_is_refused(store: Store, project: str) -> None:
    keys = [f'T-{n}' for n in range(1, 7)]
    _project(store, *keys)
    with pytest.raises(Refused, match='5'):
        tickets_group.make(store, OWNER, 'thing', keys)
    tickets_group.make(store, OWNER, 'thing', keys[:5])
    assert _ticket(store, 'T-5')['group_of'] == 'T-1'


def test_a_group_is_refused_alone_twice_or_by_a_builder(store: Store, project: str) -> None:
    _project(store, *THREE, 'T-4')
    with pytest.raises(Refused):
        tickets_group.make(store, OWNER, 'thing', ['T-1'])
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    with pytest.raises(Refused):
        tickets_group.make(store, OWNER, 'thing', ['T-2', 'T-3'])  # T-2 is in a group already
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    with pytest.raises(Refused):
        tickets_group.make(store, _agent(builder['id'], store), 'thing', ['T-3', 'T-4'])


def test_a_ticket_of_a_group_is_not_moved_alone_and_counts_once_in_a_state(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    with pytest.raises(Refused, match='T-1'):
        tickets_move.move(store, OWNER, 'thing', 'T-2', 'building')
    settings = projects.get(store, 'thing')['settings']
    projects.update(store, OWNER, 'thing', settings={**settings, 'at_most': {'building': 2}})
    sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert _states(store, *THREE) == ['building'] * 3
    # three tickets, one group: there is room for one more
    assert tickets.state_full(store, 'thing', projects.get(store, 'thing')['settings'], 'building') == ''


def test_a_ticket_without_a_group_works_as_today(store: Store, project: str) -> None:
    _project(store, 'T-1')
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert builder['branch'] == 'story/T-1'
    _head(store, 'story/T-1', 'c1', 'No key in it')
    _hand_in(store, builder['id'])
    _command(store, 'success', 'c1')
    assert _states(store, 'T-1') == ['built']
    prompt = _ticket_prompt(
        store, _ticket(store, 'T-1'), projects.get(store, 'thing')['settings'], '', 'builder'
    )
    assert 'group' not in prompt


def test_the_board_shows_the_group(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    rows = {row['key']: row for row in tickets.board(store, OWNER, 'thing')}
    assert [rows[key]['group_of'] for key in THREE] == ['T-1'] * 3


def test_a_group_waits_for_what_each_of_its_tickets_waits_for(store: Store, project: str) -> None:
    _project(store, *THREE, 'X-1', 'X-2')
    tickets_write.edit(store, OWNER, 'thing', 'T-3', blocked_by=['T-1'])  # within the group: built together
    tickets_group.make(store, OWNER, 'thing', THREE)
    tickets_write.edit(store, OWNER, 'thing', 'T-2', blocked_by=['X-1'])  # added after the group was made
    assert 'X-1' in _why(store, 'T-1')
    assert 'T-1' not in tickets.open_blockers(store, 'thing', _ticket(store, 'T-1'))
    with pytest.raises(Refused, match='X-1'):
        sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert _states(store, *THREE) == ['ready'] * 3
    tickets_move.move(store, OWNER, 'thing', 'X-1', 'done', 'Shown done elsewhere.')
    sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert _states(store, *THREE) == ['building'] * 3


def test_a_grouped_ticket_does_not_come_to_need_other_machines_than_its_group(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    projects.set_area(store, OWNER, 'thing', 'mac', ['macos'])
    tickets_write.edit(store, OWNER, 'thing', 'T-2', area='ios')
    tickets_group.make(store, OWNER, 'thing', THREE)
    with pytest.raises(Refused, match='T-2'):
        tickets_write.edit(store, OWNER, 'thing', 'T-2', needs=['macos'])
    with pytest.raises(Refused, match='T-2'):
        tickets_write.edit(store, OWNER, 'thing', 'T-2', area='mac')
    with pytest.raises(Refused, match='T-2'):
        projects.set_area(store, OWNER, 'thing', 'ios', ['macos'])
    assert _ticket(store, 'T-2')['needs'] == []
    assert not projects.get(store, 'thing')['settings'].get('areas', {}).get('ios')
    tickets_write.edit(store, OWNER, 'thing', 'T-2', title='Still the same machines')  # other edits go on


def test_a_program_the_group_s_machine_lacks_is_needed_by_the_whole_group(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    sessions.lacks(store, _agent(builder['id'], store), 'docker')
    assert [_ticket(store, key)['needs'] for key in THREE] == [['docker']] * 3


def test_a_ticket_of_a_closed_group_is_not_taken_out(store: Store, project: str) -> None:
    _project(store, 'T-1', 'T-2')
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'dropped', 'Not wanted.')
    with pytest.raises(Refused, match='closed'):
        tickets_group.take_out(store, OWNER, 'thing', 'T-2', 'Too late.')
