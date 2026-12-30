"""The opening words of a session say what it does. A reviewer of a built ticket is told first that it judges
what its builder built, and that the ticket's text is what that builder was asked; a builder keeps its own
opening. The words come from the project's own states and agents, not from names written in the hub."""

import copy

from kairos import projects, tickets, tickets_move, tickets_write
from kairos.floor import words as floor_words
from kairos.who import OWNER

BODY = 'You make the export write every row, and you add a test that fails without it.'
DONE_WHEN = 'make check passes and the export test is in the check.'
ASKED = 'What its builder was asked'


def ticket(store, project: str, state: str) -> dict:
    tickets_write.add(
        store, OWNER, project, 'Export every row', key='T-1', state=state, branch='story/T-1',
        body=BODY, done_when=DONE_WHEN,
    )  # fmt: skip
    return tickets.get(store, project, 'T-1')


def prompt(store, settings: dict, role: str) -> str:
    return floor_words._ticket_prompt(store, tickets.get(store, 'thing', 'T-1'), settings, '', role)


def test_a_reviewer_opens_with_its_own_work_and_both_ways_to_end(store, project: str) -> None:
    ticket(store, project, 'built')
    store.set('projects', {'id': project}, flow='old')  # on phases of steps: see test_flow_repairs.py
    settings = projects.get(store, project)['settings']
    text = prompt(store, settings, 'reviewer')
    assert text.startswith('This session judges what is on the branch for T-1.')
    assert 'this one does not build' in text
    opening, asked = text.split(ASKED, 1)
    assert 'Landed:' in opening and 'Sent back:' in opening
    assert 'move the ticket to "Done"' in opening  # the closed state, by its title
    assert 'move it to "Building"' in opening  # the state a sent-back ticket goes to
    assert BODY in asked and DONE_WHEN in asked
    assert "The 'you' in it is that builder, not you" in text


def test_a_reviewer_is_told_what_stands_since_the_last_hand_over(store, project: str) -> None:
    ticket(store, project, 'building')
    tickets_write.comment(store, OWNER, project, 'T-1', 'An old remark from before the hand-over')
    tickets_move.move(store, OWNER, project, 'T-1', 'built', 'Checked: make check passes on the branch.')
    text = prompt(store, projects.get(store, project)['settings'], 'reviewer')
    assert 'Checked: make check passes on the branch.' in text
    assert 'An old remark from before the hand-over' not in text


def test_a_builder_keeps_its_opening_for_a_ticket_being_built(store, project: str) -> None:
    ticket(store, project, 'building')
    text = prompt(store, projects.get(store, project)['settings'], 'builder')
    assert text.startswith('Your ticket is T-1: Export every row')
    assert 'judges' not in text


def test_a_session_with_no_role_is_not_told_it_judges(store, project: str) -> None:
    ticket(store, project, 'built')
    text = prompt(store, projects.get(store, project)['settings'], '')
    assert text.startswith('Your ticket is T-1')


def test_other_names_for_states_and_agents_get_the_right_words(store, project: str) -> None:
    ticket(store, project, 'built')
    store.set('projects', {'id': project}, flow='old')
    settings = copy.deepcopy(projects.get(store, project)['settings'])
    settings['workers'] = {'ready': 'coder', 'building': 'coder', 'built': 'checker'}
    for state in settings['states']:
        if state['id'] == 'building':
            state['title'] = 'Coding'
        if state['id'] == 'done':
            state['title'] = 'Shipped'
    text = prompt(store, settings, 'checker')
    assert text.startswith('This session judges what is on the branch for T-1.')
    assert 'move it to "Coding"' in text and 'move the ticket to "Shipped"' in text
    assert prompt(store, settings, 'coder').startswith('Your ticket is T-1')
