"""Agents no longer move tickets: a session that works on one reports, and Kairos moves it. A person still
moves a ticket, and once Kairos has moved one, who it is for follows its new state. The role texts of the
builder and the reviewer say nothing of moving or landing."""

import re
from pathlib import Path

import pytest

from kairos import projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.floor import words
from kairos.store import Store
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
ROLES = Path(__file__).parent.parent / 'src' / 'kairos' / 'roles'


def worker(store: Store, project: str, key: str) -> Who:
    """The session Kairos started on the ticket, as the key it signs in with says."""
    id = floor_sessions.start(store, OWNER, project, key)['id']
    return who_has(store, make_key(store, 'agent', 'a session', project, id))


def test_an_agent_that_works_on_a_ticket_is_refused_a_move(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='ready')
    tickets_move.move(store, OWNER, project, 'T-1', 'building')
    builder = worker(store, project, 'T-1')
    assert builder is not None
    with pytest.raises(Refused, match=r'T-1 moves when its steps succeed\. An agent does not move it'):
        tickets_move.move(store, builder, project, 'T-1', 'built', 'Checked.')
    assert tickets.get(store, project, 'T-1')['state'] == 'building'


def test_an_agent_whose_session_is_unknown_is_refused_a_move(store: Store, project: str) -> None:
    """Sessions are never removed, so an agent whose session has no row is refused: it is not taken for a
    session opened by hand."""
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='building')
    unknown = Who('agent', 'builder T-1', project, 'no-such-session')
    with pytest.raises(Refused, match='does not know the session'):
        tickets_move.move(store, unknown, project, 'T-1', 'built', 'It works')
    assert tickets.get(store, project, 'T-1')['state'] == 'building'


def test_a_reviewer_is_refused_closing_its_ticket_even_with_its_branch_on_main(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='ready')
    tickets_move.move(store, OWNER, project, 'T-1', 'built')
    reviewer = worker(store, project, 'T-1')
    assert reviewer is not None
    with pytest.raises(Refused, match='An agent does not move it'):
        tickets_move.move(store, reviewer, project, 'T-1', 'done', 'The check passed on main.')
    assert tickets.get(store, project, 'T-1')['state'] == 'built'


def test_a_person_still_moves_a_ticket(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='ready')
    tickets_move.move(store, OWNER, project, 'T-1', 'building')
    builder = worker(store, project, 'T-1')
    assert builder is not None
    with pytest.raises(Refused):
        tickets_move.move(store, builder, project, 'T-1', 'built', 'Checked.')
    assert tickets.get(store, project, 'T-1')['state'] == 'building'
    moved = tickets_move.move(store, OWNER, project, 'T-1', 'built', 'Checked.')
    assert moved['state'] == 'built'


def test_after_kairos_moves_a_ticket_who_it_is_for_follows_the_new_state(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='building')
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='builder')
    assert tickets.get(store, project, 'T-1')['assignee'] == 'builder'
    settings = projects.get(store, project)['settings']
    assert tickets_move.by_phase(store, project, 'T-1', 'building', 'built', 'Checked.')

    ticket = tickets.get(store, project, 'T-1')
    assert ticket['state'] == 'built'
    assert ticket['assignee'] == ''
    assert words._role_for(settings, ticket) == 'reviewer'


def _role_text(name: str) -> str:
    return (ROLES / f'{name}.md').read_text()


@pytest.mark.parametrize('role', ['builder', 'reviewer'])
def test_the_role_text_says_nothing_of_moving_or_landing(role: str) -> None:
    text = _role_text(role)
    assert not re.search(r'\b(mov\w*|land\w*)\b', text, re.IGNORECASE), text
