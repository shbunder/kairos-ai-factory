"""Related tickets built as one group (KAI-319): one builder, one session, one branch, a commit per ticket;
one check, one review and one landing for the whole group. A stand-in project and machine, as in
test_phase_steps.py: agents hand in their result with `finish`, the machine hands in its command, and Kairos
moves the tickets. Each rule is held by a test that fails without it."""

import pytest

from kairos import (
    PROTOCOL,
    asks,
    projects,
    tickets,
    tickets_claim,
    tickets_group,
    tickets_move,
    tickets_write,
)
from kairos.errors import Refused
from kairos.floor import ceilings, jobs, orchestrator, phases, results, sessions, shared, standstill
from kairos.floor.place import CLOUD_TRIES, _kept_home, _on_a_machine, tell_needs
from kairos.floor.scene import Scene, Wish
from kairos.floor.words import _ticket_prompt
from kairos.store import Row, Store, now
from kairos.who import KAIROS, MEMBER, OWNER, Who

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
    for key in THREE:
        tickets_write.edit(store, OWNER, 'thing', key, area='ios')
    tickets_group.make(store, OWNER, 'thing', THREE)
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    sessions.lacks(store, _agent(builder['id'], store), 'docker')
    assert [_ticket(store, key)['needs'] for key in THREE] == [['docker']] * 3
    assert not store.all("SELECT 1 FROM activity WHERE kind = 'area_needs'")  # found once, not three times


def test_a_ticket_of_a_closed_group_is_not_taken_out(store: Store, project: str) -> None:
    _project(store, 'T-1', 'T-2')
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'dropped', 'Not wanted.')
    with pytest.raises(Refused, match='closed'):
        tickets_group.take_out(store, OWNER, 'thing', 'T-2', 'Too late.')


def test_a_closed_group_does_not_hold_what_an_area_needs(store: Store, project: str) -> None:
    _project(store, 'T-1', 'T-2')
    tickets_write.edit(store, OWNER, 'thing', 'T-1', area='ios')
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    with pytest.raises(Refused, match='T-2'):
        projects.set_area(store, OWNER, 'thing', 'ios', ['macos'])
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'dropped', 'Not wanted.')
    projects.set_area(store, OWNER, 'thing', 'ios', ['macos'])
    assert projects.get(store, 'thing')['settings']['areas']['ios'] == ['macos']


def _question(store: Store, key: str) -> Row:
    who = Who('agent', 'somebody', 'thing', 'somebody')
    return asks.ask(store, who, 'thing', 'Blue or green?', '', ['Blue', 'Green'], key)


def test_an_open_question_about_one_of_them_holds_the_group(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    asked = _question(store, 'T-2')
    assert 'question' in _why(store, 'T-1')
    with pytest.raises(Refused, match='question'):
        sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert _states(store, *THREE) == ['ready'] * 3
    asks.answer(store, OWNER, asked['id'], 'Blue')
    sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert _states(store, *THREE) == ['building'] * 3


def test_an_open_question_about_one_of_them_holds_the_next_command_and_a_wake_up(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    _head(store, builder['branch'], 'c1', *THREE)
    asked = _question(store, 'T-3')
    _hand_in(store, builder['id'])
    phases.tick(store)
    assert _command_jobs(store) == []
    with pytest.raises(Refused, match='question'):
        ceilings._check_room(store, OWNER, shared.session(store, builder['id']))
    asks.answer(store, OWNER, asked['id'], 'Blue')
    _command(store, 'success', 'c1')
    assert _states(store, *THREE) == ['built'] * 3


def test_a_ticket_in_a_person_s_name_holds_its_group(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    tickets_write.edit(store, OWNER, 'thing', 'T-3', assignee='@owner')
    assert 'T-3 is for' in _why(store, 'T-1')
    with pytest.raises(Refused, match='T-3 is for'):
        sessions.start(store, KAIROS, 'thing', 'T-1', machine='box')
    assert _states(store, *THREE) == ['ready'] * 3


def test_a_ticket_a_member_changed_or_the_owner_will_look_at_counts_for_its_group(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    assert not _kept_home(Scene(store, 'thing'), 'T-1', 'the cloud')
    tickets_write.edit(store, OWNER, 'thing', 'T-2', look=True)
    assert 'look at it' in _kept_home(Scene(store, 'thing'), 'T-1', 'the cloud')
    assert 'Free to start' in _why(store, 'T-1')
    member = Who('person', 'Bob', roles={'thing': MEMBER})
    tickets_write.edit(store, member, 'thing', 'T-3', title='Mine')
    assert 'T-3: A member put it here' in _why(store, 'T-1')


def test_a_group_is_refused_over_states(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_move.move(store, OWNER, 'thing', 'T-2', 'idea')
    with pytest.raises(Refused, match='another state'):
        tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])


def _had(store: Store, key: str, n: int, **fields: object) -> None:
    """The ticket had this many sessions of a builder, before its group."""
    for i in range(n):
        one = {'state': 'ended', 'role': 'builder', 'started': 1, 'updated': 1, **fields}
        store.add('sessions', id=f'{key}-{i}', ours=1, ticket=key, project='thing', machine='box', **one)


def test_one_of_them_at_its_most_or_stopped_holds_the_group(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    _had(store, 'T-3', projects.get(store, 'thing')['settings']['builder_starts_per_ticket'])
    assert 'T-3 had' in _why(store, 'T-1')
    with pytest.raises(Refused, match='T-3 had'):
        sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    store.set('tickets', {'project': 'thing', 'key': 'T-3'}, stopped=1)
    assert 'said Stop' in _why(store, 'T-1')  # Kairos does not take it up; the owner does, for all of them
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    assert _ticket(store, 'T-3')['stopped'] == 0
    assert 'T-3' not in tickets.held_back(store, 'thing')  # its group's builder is at work on it
    assert 'T-3 had' in ceilings.room_reason(store, KAIROS, shared.session(store, builder['id']))


def test_go_on_for_one_of_them_starts_the_group(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    _had(store, 'T-3', projects.get(store, 'thing')['settings']['builder_starts_per_ticket'])
    ceilings.tell_ceilings(store)
    (asked,) = store.all("SELECT * FROM asks WHERE says = 'ticket_full'")
    assert asked['ticket'] == 'T-3'
    orchestrator.answer_to_ticket(store, OWNER, {**asked, 'answer': shared.GO_ON})
    assert _states(store, *THREE) == ['building'] * 3


def test_what_a_builder_left_undone_before_the_group_holds_it_until_it_has_begun(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    _had(store, 'T-2', 1)
    assert _why(store, 'T-1').startswith('T-2: Its last session was a builder too')
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')  # somebody looked
    _head(store, builder['branch'], 'c1', *THREE)
    _hand_in(store, builder['id'])
    _command(store, 'failed', 'c1')
    assert _states(store, *THREE) == ['building'] * 3
    assert 'Free to start' in _why(store, 'T-1')  # sent back: Kairos starts its builder again by itself


def test_one_that_failed_outside_the_machines_twice_keeps_its_group_on_a_machine(
    store: Store, project: str
) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    offers = [({'report': {'where': {'far': {'place': 'the cloud'}}}}, 'far')]
    here = Scene(store, 'thing')
    assert _on_a_machine(here, offers, offers, (), 'T-1', '') == ('', '')
    _had(store, 'T-2', CLOUD_TRIES, state='failed', agent='far', started=now())
    assert 'failed to start in the cloud' in _on_a_machine(here, offers, offers, (), 'T-1', '')[1]


def test_a_group_does_not_come_to_a_worker_with_one_that_says_no_machine(store: Store, project: str) -> None:
    _project(store, 'T-1', 'T-2', needs={'T-1': ['any']})
    for name, system in (('box', 'Linux'), ('mac', 'macOS')):
        report = {**BOX, 'name': name, 'system': system, 'protocol': PROTOCOL, 'repos': ALLOWS}
        sessions.hello(store, name, report)
    for key in ('T-1', 'T-2'):
        store.set('tickets', {'project': 'thing', 'key': key}, state='idea')
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    with pytest.raises(Refused, match='T-2 does not say where'):
        tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')


def test_the_owner_is_asked_once_for_a_need_no_machine_has(store: Store, project: str) -> None:
    _project(store, 'T-1', 'T-2', needs={'T-1': ['docker'], 'T-2': ['docker']})
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    store.run('UPDATE machines SET words_answered = \'["docker"]\'')
    tell_needs(store)
    assert [row['ticket'] for row in store.all("SELECT ticket FROM asks WHERE says = 'needs'")] == ['T-1']


def test_a_session_opened_by_hand_does_not_take_one_ticket_out_of_a_group(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    with pytest.raises(Refused, match='one group with T-1'):
        tickets_claim.claim(store, OWNER, 'thing', 'T-2', 'by-hand')


def test_a_group_that_no_machine_told_the_commits_of_goes_on_and_says_so(store: Store, project: str) -> None:
    _project(store, 'T-1', 'T-2')
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    _hand_in(store, builder['id'])
    _command(store, 'success', 'c1')
    assert _states(store, 'T-1', 'T-2') == ['built'] * 2
    said = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")
    assert 'did not see' in said[-1]['text']


def test_a_standstill_counts_a_group_once(store: Store, project: str) -> None:
    _project(store, *THREE)
    tickets_group.make(store, OWNER, 'thing', THREE)
    _question(store, 'T-2')
    standstill.tell(store, at=now())
    standstill.tell(store, at=now() + standstill.STANDS_FOR + 1)
    (told,) = store.all('SELECT text FROM standstills')
    assert told['text'].endswith('T-1 waits for your answer.')


def test_one_that_needs_a_machine_keeps_its_group_on_one_and_keeps_that_need(
    store: Store, project: str
) -> None:
    _project(store, *THREE, needs={'T-2': ['machine']})
    tickets_group.make(store, OWNER, 'thing', THREE)
    assert 'needs a machine' in _kept_home(Scene(store, 'thing'), 'T-1', 'the cloud')
    builder = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')
    sessions.lacks(store, _agent(builder['id'], store), 'docker')
    assert [_ticket(store, key)['needs'] for key in THREE] == [['docker'], ['machine', 'docker'], ['docker']]
