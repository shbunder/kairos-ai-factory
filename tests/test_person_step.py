"""A step of a phase that is a person (KAI-378): the ticket waits for their yes on one commit, and no session,
no job and no place waits with it. A no goes back with the words. Each rule is held by a test that fails
without it. The agents are stand-ins, as in test_phase_steps.py."""

from typing import Any

import pytest
from conftest import People
from test_owner_files import FLOW as LANDING
from test_owner_files import STATES as LAND_STATES
from test_owner_files import _head as _files_head
from test_phase_steps import AGENT, BOX, COMMAND, STATES, _command_jobs, _finish, _head, _machine, _ticket

from kairos import asks, bring, crew, pictures, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import board, cards, checks, orchestrator, phases, place, results, scene, sessions, shared
from kairos.floor import standstill as still
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who

OWNERS = {'kind': 'person', 'who': '@owner', 'look': False}
LOOK = {**OWNERS, 'look': True}


def _set(store: Store, phases_: Row, **more: Any) -> None:
    projects.update(
        store, OWNER, 'thing',
        settings={
            'states': STATES, 'coordinator': True, 'phases': phases_, 'workers': {'building': 'builder'},
            'lands': False, **more,
        },
    )  # fmt: skip


def _checked_by(store: Store, step: Row, **more: Any) -> None:
    """Building is the builder's; checking is this one step."""
    _set(
        store,
        {
            'building': {'steps': [AGENT], 'back': 'building'},
            'checking': {'steps': [step], 'back': 'building'},
        },
        **more,
    )


def _at_the_person(store: Store, step: Row = OWNERS) -> None:
    _machine(store, 'box', BOX)
    _checked_by(store, step)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')


def _shot(store: Store) -> Row:
    id = bring.picture(store, Who('agent', 'a session'), 'thing', 'a.png', 'image/png', b'x')
    return {'file': id, 'name': 'New', 'words': 'The page with its button.'}


def _hand_in(store: Store, outcome: str = 'success', shown: list[Row] | None = None) -> None:
    """A stand-in builder works on the ticket, hands in, and its session ends."""
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    who = Who('agent', shared.session(store, id)['name'], 'thing', id)
    results.finish(store, who, outcome, 'It is built.', '', shown)
    sessions.end(store, id, 'ended')


def _open(store: Store) -> list[Row]:
    return store.all('SELECT * FROM asks WHERE answered IS NULL ORDER BY rowid')


def _answer(store: Store, text: str, who: Who = OWNER) -> None:
    (ask,) = _open(store)
    orchestrator.answer_card(store, who, ask['id'], text)


def _state(store: Store) -> str:
    return tickets.get(store, 'thing', 'T-1')['state']


def _why(store: Store) -> str:
    return (board.ticket(store, OWNER, 'thing', 'T-1')['why'] or {'text': ''})['text']


# One ticket through a whole flow


def _whole_flow(store: Store) -> None:
    _machine(store, 'box', BOX)
    _set(
        store,
        {
            'building': {'steps': [AGENT, COMMAND], 'back': 'building'},
            'checking': {'steps': [LOOK, COMMAND], 'back': 'building'},
        },
    )
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store, shown=[_shot(store)])
    phases.tick(store)
    _finish(store, 'box', 'success', 'c1')
    assert _state(store) == 'checking'
    phases.tick(store)


def test_a_ticket_goes_through_a_whole_flow_with_a_yes(store: Store, project: str) -> None:
    _whole_flow(store)
    (ask,) = _open(store)
    assert (ask['question'], ask['options']) == ('Does T-1 look good?', ['Looks good', 'Change something'])
    assert [one['name'] for one in ask['pictures']] == ['New'] and ask['pictures_of'] == 'c1'
    assert _why(store) == 'It waits for the owner: a yes to commit c1 and how it looks.'
    _answer(store, 'Looks good')
    phases.tick(store)
    phases.tick(store)
    assert len(_command_jobs(store)) == 2  # the step after the yes
    _finish(store, 'box', 'success', 'c1')
    assert _state(store) == 'done'
    moves = store.all("SELECT speaker FROM activity WHERE ticket = 'T-1' AND kind = 'move'")
    assert moves and all(move['speaker'] == KAIROS.kind for move in moves)
    step = board.ticket(store, OWNER, 'thing', 'T-1')['flow']['phases'][1]['steps'][0]
    assert (step['kind'], step['label']) == ('person', 'The owner, on how it looks')
    assert [(one['outcome'], one['summary']) for one in step['rounds']] == [
        ('success', 'The owner answered: Looks good')
    ]


def test_a_ticket_goes_through_a_whole_flow_with_a_no_first(store: Store, project: str) -> None:
    _whole_flow(store)
    _answer(store, 'Change something: the button is too small')
    phases.tick(store)
    assert _state(store) == 'building'
    # Kairos starts its builder again by itself, and that one is told the words.
    assert 'starts it when its turn comes' in _why(store)
    told = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move' ORDER BY id")[-1]
    assert 'They said: the button is too small' in told['text']
    _head(store, 'box', 'story/T-1', 'c2')
    _hand_in(store, shown=[_shot(store)])
    phases.tick(store)
    _finish(store, 'box', 'success', 'c2')
    phases.tick(store)
    (ask,) = _open(store)  # asked again, on the new commit
    assert ask['pictures_of'] == 'c2'
    _answer(store, 'Looks good')
    phases.tick(store)
    phases.tick(store)
    _finish(store, 'box', 'success', 'c2')
    assert _state(store) == 'done'


# It waits, and holds no place


def test_a_ticket_that_waits_for_a_person_holds_no_place(store: Store, project: str) -> None:
    _at_the_person(store)
    _checked_by(store, OWNERS, at_most={'checking': 1})
    phases.tick(store)
    assert len(_open(store)) == 1 and _why(store) == 'It waits for the owner: a yes to commit c1.'
    assert store.all('SELECT id FROM sessions') == [] and store.all('SELECT id FROM jobs') == []
    assert scene._places_taken(store, 'box') == ''
    with pytest.raises(Refused, match='It waits for the owner'):  # nobody starts a session on it either
        sessions.start(store, OWNER, 'thing', 'T-1')
    settings = projects.get(store, 'thing')['settings']
    assert tickets.state_full(store, 'thing', settings, 'checking') == ''  # nor does it fill its state


def test_it_is_asked_once_and_moves_nothing_until_the_answer(store: Store, project: str) -> None:
    _at_the_person(store)
    for _ in range(3):
        phases.tick(store)
    assert len(store.all('SELECT id FROM asks')) == 1 and _state(store) == 'checking'


# One commit


def test_a_yes_for_an_older_commit_does_not_count_and_a_new_commit_asks_again(
    store: Store, project: str
) -> None:
    _at_the_person(store)
    phases.tick(store)
    _answer(store, 'Yes')
    _head(store, 'box', 'story/T-1', 'c2')  # pushed before the round of the clock read the yes
    phases.tick(store)
    assert _state(store) == 'checking'
    (ask,) = _open(store)
    assert ask['pictures_of'] == 'c2'
    _answer(store, 'Yes')
    assert _why(store) == 'The yes is there: the ticket goes on in a moment.'
    phases.tick(store)
    assert _state(store) == 'done'


def test_an_open_question_about_an_older_commit_is_taken_away(store: Store, project: str) -> None:
    _at_the_person(store)
    phases.tick(store)
    (old,) = _open(store)
    _head(store, 'box', 'story/T-1', 'c2')
    phases.tick(store)
    (new,) = _open(store)
    assert new['id'] != old['id'] and new['pictures_of'] == 'c2'
    tickets_move_to(store, 'dropped')
    phases.tick(store)
    assert _open(store) == []  # and one of a ticket that left the step


def tickets_move_to(store: Store, state: str) -> None:
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state=state)


def test_nobody_is_asked_about_the_commit_from_before_the_one_just_handed_in(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _checked_by(store, OWNERS)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store)
    store.run("UPDATE results SET commit_sha = 'c2'")  # its runner said c2; the machines still name c1
    phases.tick(store)
    assert _open(store) == [] and 'until the machines have said' in _why(store)
    _head(store, 'box', 'story/T-1', 'c2')
    phases.tick(store)
    assert [ask['pictures_of'] for ask in _open(store)] == ['c2']


# A no


def test_a_no_goes_back_to_the_phase_the_flow_names_with_the_words(store: Store, project: str) -> None:
    states = [*STATES[:3], {'id': 'trying', 'title': 'Trying', 'column': 'active'}, *STATES[3:]]
    _machine(store, 'box', BOX)
    flow = {
        'building': {'steps': [AGENT], 'back': 'building'},
        'trying': {'steps': [COMMAND], 'back': 'building'},
        'checking': {'steps': [OWNERS], 'back': 'trying'},
    }
    _set(store, flow, states=states)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    phases.tick(store)
    with pytest.raises(Refused, match='in a few words why'):
        _answer(store, 'No')
    _answer(store, 'No: it asks too much')
    phases.owner_answers(store)
    assert _state(store) == 'trying'
    move = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move' ORDER BY id")[-1]
    assert move['text'].endswith('The owner did not say yes to commit c1. They said: it asks too much')


def test_a_no_is_no_failure_so_the_fourth_goes_back_as_the_first(store: Store, project: str) -> None:
    _at_the_person(store)
    for n in range(4):
        _head(store, 'box', 'story/T-1', f'c{n}')
        tickets_move_to(store, 'checking')
        phases.tick(store)
        _answer(store, f'No: reason {n}')
        phases.tick(store)
        assert _state(store) == 'building'
    assert phases.stuck_in(store, 'thing', 'T-1') is None


def test_after_a_no_the_same_commit_is_asked_again_only_when_its_agent_says_it_is_right(
    store: Store, project: str
) -> None:
    _at_the_person(store)
    phases.tick(store)
    _answer(store, 'No: not like this')
    phases.tick(store)
    tickets_move_to(store, 'checking')  # somebody puts it back by hand
    phases.tick(store)
    assert _open(store) == [] and _state(store) == 'checking' and 'a new commit' in _why(store)
    tickets_move_to(store, 'building')
    _hand_in(store)
    store.run("UPDATE sessions SET last_commit = 'c1'")
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, phase_steps=_right_on(store, 'c1'))
    phases.tick(store)
    assert [ask['pictures_of'] for ask in _open(store)] == ['c1']


def _no_and_then_a_failed_command(store: Store) -> None:
    """The owner said no to c1, its builder says that c1 is right, and the command before the person fails
    once on it: the ticket keeps one hold, and that failure has written over the one of the no."""
    _machine(store, 'box', BOX)
    flow = {
        'building': {'steps': [AGENT, COMMAND], 'back': 'building'},
        'checking': {'steps': [OWNERS], 'back': 'building'},
    }
    _set(store, flow)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    phases.tick(store)
    _answer(store, 'No: not like this')
    phases.tick(store)
    _right(store)
    phases.tick(store)
    _finish(store, 'box', 'failed', 'c1')
    assert tickets.get(store, 'thing', 'T-1')['phase_steps']['hold']['state'] == 'building'


def _right(store: Store) -> None:
    """The builder hands in success on c1, and its runner says that the folder stood on it."""
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    results.finish(store, Who('agent', 'builder T-1', 'thing', id), 'success', 'It is right.')
    store.set('sessions', {'id': id}, last_commit='c1')
    sessions.end(store, id, 'ended')


def test_a_no_is_used_once_also_when_another_step_failed_on_the_commit_since(
    store: Store, project: str
) -> None:
    _no_and_then_a_failed_command(store)
    _right(store)
    phases.tick(store)
    _finish(store, 'box', 'success', 'c1')
    for _ in range(2):
        phases.tick(store)
    assert _state(store) == 'checking'
    assert [ask['pictures_of'] for ask in _open(store)] == ['c1']  # asked again, and not sent back again
    _answer(store, 'Yes')
    phases.tick(store)
    assert _state(store) == 'done'


def test_a_no_that_was_acted_on_sends_nothing_back_a_second_time(store: Store, project: str) -> None:
    _no_and_then_a_failed_command(store)
    store.run("DELETE FROM results WHERE outcome = 'success'")  # nobody handed in that c1 is right
    tickets_move_to(store, 'checking')  # somebody puts it there by hand
    for _ in range(2):
        phases.tick(store)
    assert _state(store) == 'checking' and _open(store) == []
    assert 'It waits for a new commit' in _why(store)


def _right_on(store: Store, commit: str) -> Row:
    """The runner of its agent said that the folder stood on this commit."""
    kept = tickets.get(store, 'thing', 'T-1')['phase_steps']
    assert kept['hold'].get('right')  # the hand-in put it there
    return {**kept, 'hold': {**kept['hold'], 'on': commit}}


# A look


def test_without_a_picture_a_look_is_not_asked(store: Store, project: str) -> None:
    _at_the_person(store, LOOK)
    phases.tick(store)
    assert store.all('SELECT id FROM asks') == []
    assert _state(store) == 'building'  # back for the pictures, and not left standing
    move = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")[-1]
    assert 'no picture of commit c1 was handed in' in move['text']


def test_a_picture_of_an_older_commit_is_not_shown(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _checked_by(store, LOOK)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store, shown=[_shot(store)])
    store.run('UPDATE results SET at = at - ?', phases.GRACE + 1)
    _head(store, 'box', 'story/T-1', 'c2')
    phases.tick(store)
    assert store.all('SELECT id FROM asks') == [] and _state(store) == 'building'


def test_the_agent_before_a_look_hands_in_pictures_and_is_told_so(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _checked_by(store, LOOK)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    one = projects.get(store, 'thing')
    ticket = tickets.get(store, 'thing', 'T-1')
    assert 'asked how it looks' in checks.told(store, one, ticket, 'builder')
    assert place._kept_home(scene.Scene(store, 'thing'), 'T-1', 'a cloud')  # only a machine has the tools
    with pytest.raises(Refused, match='After you, the owner is asked how it looks'):
        _hand_in(store)
    session = tickets.get(store, 'thing', 'T-1')['session']
    who = Who('agent', 'builder T-1', 'thing', session)
    results.finish(store, who, 'failed', 'It could not be done.')  # a failure needs none
    _checked_by(store, OWNERS)
    assert 'how it looks' not in checks.told(store, one | projects.get(store, 'thing'), ticket, 'builder')


def test_pictures_of_the_commit_before_do_not_stand_in_for_those_of_the_new_one(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _checked_by(store, LOOK)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store, shown=[_shot(store)])
    phases.tick(store)
    _answer(store, 'Change something: the button is too small')
    phases.tick(store)
    # Its builder has pushed c2, and the machines still name c1, which has pictures.
    with pytest.raises(Refused, match='After you, the owner is asked how it looks'):
        _hand_in(store)


def _asked_about_a_look(store: Store) -> None:
    """The builder handed in on c1 with a picture named First, and the owner is asked how it looks."""
    _machine(store, 'box', BOX)
    _checked_by(store, LOOK)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store, shown=[{**_shot(store), 'name': 'First'}])
    phases.tick(store)


def test_a_second_question_about_a_commit_shows_its_newest_pictures(store: Store, project: str) -> None:
    _asked_about_a_look(store)
    assert [[one['name'] for one in ask['pictures']] for ask in _open(store)] == [['First']]
    _answer(store, 'Change something: show the other page')
    phases.tick(store)
    _hand_in(store, shown=[{**_shot(store), 'name': 'Second'}])  # c1 is right, the pictures were not
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, phase_steps=_right_on(store, 'c1'))
    phases.tick(store)
    (ask,) = _open(store)
    assert ask['pictures_of'] == 'c1' and [one['name'] for one in ask['pictures']] == ['Second']


def test_a_question_about_a_look_is_taken_away_when_its_step_becomes_a_plain_yes(
    store: Store, project: str
) -> None:
    _asked_about_a_look(store)
    assert [ask['options'] for ask in _open(store)] == [['Looks good', 'Change something']]
    _checked_by(store, OWNERS)
    phases.tick(store)
    assert [ask['options'] for ask in _open(store)] == [['Yes', 'No']]


def test_a_look_needs_an_agent_before_it(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='no agent works before it'):
        _set(store, {'checking': {'steps': [LOOK], 'back': 'building'}})
    with pytest.raises(Refused, match='no agent works before it'):
        _set(store, {'building': {'steps': [LOOK, AGENT], 'back': 'building'}})


def test_pictures_of_a_result_go_with_those_of_its_closed_ticket(store: Store, project: str) -> None:
    _whole_flow(store)
    phases.tick(store)
    tickets_move_to(store, 'done')
    pictures.tidy(store)
    assert len(store.all('SELECT id FROM files')) == 1  # it closed just now
    old = now() - pictures.KEPT - 1
    store.run('UPDATE tickets SET updated = ?', old)
    store.run('UPDATE activity SET at = ?', old)
    pictures.tidy(store)
    assert store.all('SELECT id FROM files') == []
    assert [row['pictures'] for row in store.all('SELECT pictures FROM results')] == [[]]


# Whose yes counts


def test_only_the_owner_and_the_person_named_say_yes(people: People, project: str) -> None:
    store = people.store
    for name in ('bob', 'eve', 'gus'):
        people.invite(name, thing='guest' if name == 'gus' else 'member')
    _at_the_person(store, {**OWNERS, 'who': f'@{people.ids["bob"]}'})
    phases.tick(store)
    assert _why(store) == 'It waits for Bob: a yes to commit c1.'
    (card,) = cards.waiting(store, OWNER)
    agents = [
        Who('agent', 'builder T-1', 'thing', 'a-session'),
        Who('agent', 'Claude Code'),
        Who('agent', 'Bob (Claude)', people=(people.ids['bob'],), roles={'thing': 'member'}),
        KAIROS,
    ]
    for who in [*agents, people.who('eve'), people.who('gus')]:
        assert not asks.may_answer(store, who, card)
        with pytest.raises(Refused):
            _answer(store, 'Yes', who)
    phases.tick(store)
    assert _state(store) == 'checking'
    assert asks.may_answer(store, OWNER, card)  # the owner always may
    _answer(store, 'Yes', people.who('bob'))
    phases.tick(store)
    assert _state(store) == 'done'
    move = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")[-1]
    assert 'Bob said yes to commit c1.' in move['text']


def test_a_question_for_the_owner_is_not_for_a_member(people: People, project: str) -> None:
    people.invite('bob', thing='member')
    _at_the_person(people.store)
    phases.tick(people.store)
    with pytest.raises(Refused, match='Only the owner'):
        _answer(people.store, 'Yes', people.who('bob'))


def test_another_person_named_is_asked_anew(people: People, project: str) -> None:
    people.invite('bob', thing='member')
    _at_the_person(people.store)
    phases.tick(people.store)
    _checked_by(people.store, {**OWNERS, 'who': f'@{people.ids["bob"]}'})
    phases.tick(people.store)
    assert [ask['asked'] for ask in _open(people.store)] == [f'@{people.ids["bob"]}']


def test_a_step_names_a_member_and_one_who_left_does_not_block_the_settings(
    people: People, project: str
) -> None:
    store = people.store
    people.invite('bob', thing='member')
    people.invite('gus', thing='guest')
    for who in ('@nobody', f'@{people.ids["gus"]}'):
        with pytest.raises(Refused, match='no member of this project'):
            _checked_by(store, {**OWNERS, 'who': who})
    with pytest.raises(Refused, match='two settings'):
        _checked_by(store, {'kind': 'person', 'who': '@owner'})
    _checked_by(store, {**OWNERS, 'who': f'@{people.ids["bob"]}'})
    crew.let_into(store, OWNER, people.ids['bob'], 'thing', '')
    _checked_by(store, {**OWNERS, 'who': f'@{people.ids["bob"]}'}, sessions_per_day=7)


# Beside the owner's files (KAI-318), and what the page says


def test_a_yes_to_the_work_is_no_yes_to_the_files_of_its_landing(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    land = LANDING['checking']['steps'][0]
    flow = {'checking': {'steps': [OWNERS, land], 'back': 'building'}}
    _set(store, flow, states=LAND_STATES, owner_files=['Makefile'])
    _ticket(store, 'T-1', state='checking')
    _files_head(store, 'c1', ['Makefile'])
    phases.tick(store)
    _answer(store, 'Yes')
    phases.tick(store)
    (ask,) = _open(store)
    assert 'Makefile' in ask['question'] and _command_jobs(store) == []
    _answer(store, 'Yes')
    phases.tick(store)
    assert len(_command_jobs(store)) == 1


def test_a_yes_given_to_a_landing_before_this_version_still_counts(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _set(store, LANDING, states=LAND_STATES, owner_files=['Makefile'])
    _ticket(store, 'T-1', state='checking')
    _files_head(store, 'c1', ['Makefile'])
    old = asks.add(store, KAIROS, 'thing', 'May T-1 land?', '', ['Yes', 'No'], ticket='T-1', worded='No')
    kept = {'state': 'checking', 'person': {'commit': 'c1', 'ask': old['id'], 'judged': False}}
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, phase_steps=kept)
    phases.tick(store)
    assert [ask['id'] for ask in _open(store)] == [old['id']]
    _answer(store, 'Yes')
    phases.tick(store)
    assert len(_command_jobs(store)) == 1


def test_a_no_acted_on_before_this_version_is_not_used_again(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _set(store, LANDING, states=LAND_STATES, owner_files=['Makefile'])
    _ticket(store, 'T-1', state='checking')
    _files_head(store, 'c1', ['Makefile'])
    old = asks.add(store, KAIROS, 'thing', 'May T-1 land?', '', ['Yes', 'No'], ticket='T-1', worded='No')
    _answer(store, 'No: it is too early')
    kept = {'state': 'checking', 'person': {'commit': 'c1', 'ask': old['id'], 'judged': True}}
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, phase_steps=kept)
    phases.tick(store)
    assert _state(store) == 'checking' and _open(store) == []


def test_a_project_that_waits_only_for_a_person_says_so(store: Store, project: str) -> None:
    _at_the_person(store)
    phases.tick(store)
    here = scene.Scene(store, 'thing')
    ticket = tickets.get(store, 'thing', 'T-1')
    assert still._cause(store, here, [], ticket, board._why_nobody(here, ticket)) == ('owner',)


def test_a_new_project_can_have_the_step(store: Store) -> None:
    flow = {'checking': {'steps': [AGENT, OWNERS], 'back': 'checking'}}
    given = {'states': STATES, 'phases': flow, 'workers': {'checking': 'builder', 'built': ''}}
    one = projects.create(store, OWNER, 'other', 'Other', settings=given)
    assert one['settings']['phases'] == flow
    tickets_write.add(store, OWNER, 'other', 'It', key='O-1', state='checking')
