"""A session whose machine lacks a program says so: its ticket gets the program as a need, the session ends
without a failed start, and the next start goes to a machine that has it. When no machine has it, the ticket
waits with a plain sentence and is not started again and again."""

import re

import pytest

from kairos import projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import board as floor_board
from kairos.floor import handout, machines, sessions, shared
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor.scene import _day_full
from kairos.store import Store, new_id, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 1, 'has': ['linux', 'xcodebuild']}
PLAIN = {'name': 'Plain', 'agents': ['claude-code'], 'room': 1, 'has': ['linux']}


def ticket(store: Store, project: str, key: str, **fields: object) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key=key, state='ready', **fields)


def row(store: Store, id: str) -> dict:
    return shared.session(store, id)


def as_session(store: Store, project: str, id: str) -> Who:
    """What the program of the session itself says with its own key."""
    return Who('agent', row(store, id)['name'], project, id)


def started_on_plain(store: Store, project: str, key: str = 'T-1') -> str:
    """A session on the machine that lacks the program, on a ticket with no needs of its own."""
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, key)
    return sessions.start(store, OWNER, project, key, machine='plain')['id']


def test_a_session_that_misses_a_program_frees_its_ticket_with_the_need(store: Store, project: str) -> None:
    id = started_on_plain(store, project)
    sessions.lacks(store, as_session(store, project, id), 'xcodebuild', 'no xcodebuild in this image')

    took = row(store, id)
    assert took['state'] == 'ended'  # not failed: nothing is tried again on this machine
    assert took['failed_for'] == shared.MISSING
    assert took['machine'] == 'plain'
    assert tickets.get(store, project, 'T-1')['session'] is None  # the ticket is free
    assert tickets.get(store, project, 'T-1')['needs'] == ['xcodebuild']
    kinds = [a['kind'] for a in store.all('SELECT kind FROM activity WHERE ticket = ?', 'T-1')]
    assert 'missing' in kinds and 'end' not in kinds and 'failed' not in kinds


def test_the_next_start_goes_to_the_machine_that_has_the_program(store: Store, project: str) -> None:
    id = started_on_plain(store, project)
    sessions.lacks(store, as_session(store, project, id), 'xcodebuild')

    again = sessions.start(store, OWNER, project, 'T-1')
    assert shared.session(store, again['id'])['machine'] == 'box'
    assert shared.session(store, again['id'])['branch'] == 'story/T-1'  # the work so far stays on its branch
    # the machine that lacked it is not told it has it: its report no longer names the program
    assert (
        'xcodebuild' not in next(m for m in machines.machines(store) if m['id'] == 'plain')['report']['has']
    )


def test_the_program_does_not_count_as_a_builder_start(store: Store, project: str) -> None:
    id = started_on_plain(store, project)
    settings = projects.get(store, project)['settings']
    assert tickets.begun(store, project, tickets.builder_roles(settings)).get('T-1') == 1
    sessions.lacks(store, as_session(store, project, id), 'xcodebuild')
    assert tickets.begun(store, project, tickets.builder_roles(settings)).get('T-1', 0) == 0


def test_a_missing_program_does_not_use_up_the_days_sessions(store: Store, project: str) -> None:
    projects.update(store, OWNER, project, settings={'sessions_per_day': 1})
    id = started_on_plain(store, project)
    sessions.lacks(store, as_session(store, project, id), 'xcodebuild')

    # the one session of the day was the missing one, so it is not counted, and the next start is not refused
    assert _day_full(store, project) == ''
    again = sessions.start(store, OWNER, project, 'T-1')
    assert shared.session(store, again['id'])['machine'] == 'box'


def test_when_no_machine_has_the_program_the_ticket_waits_and_is_not_started_again(
    store: Store, project: str
) -> None:
    sessions.hello(store, 'plain', PLAIN)  # the only machine: it lacks the program
    ticket(store, project, 'T-1')
    id = sessions.start(store, OWNER, project, 'T-1')['id']
    sessions.lacks(store, as_session(store, project, id), 'docker')

    with pytest.raises(
        Refused, match=re.escape('No machine has docker: the ticket can start when one does.')
    ):
        sessions.start(store, OWNER, project, 'T-1')
    why = next(t for t in floor_board.board(store, OWNER, project) if t['key'] == 'T-1')['why']
    assert why is not None and 'No machine has docker' in why['text']

    projects.update(store, OWNER, project, settings={'coordinator': True})
    floor_orchestrator.wake(store)
    assert handout.hand_out(store) == []
    assert handout.hand_out(store) == []  # a round later, the same: nothing starts on it
    assert len(store.all('SELECT id FROM sessions WHERE ticket = ?', 'T-1')) == 1


def test_an_area_that_has_the_need_on_several_tickets_is_told_once(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    for key in ('T-1', 'T-2', 'T-3'):
        ticket(store, project, key, area='ios')
    for key in ('T-1', 'T-2'):
        id = sessions.start(store, OWNER, project, key, machine='plain')['id']
        sessions.lacks(store, as_session(store, project, id), 'xcodebuild')
    told = store.all("SELECT * FROM activity WHERE kind = 'area_needs'")
    assert len(told) == 1 and told[0]['ticket'] == 'T-2'

    id = sessions.start(store, OWNER, project, 'T-3', machine='plain')['id']
    sessions.lacks(store, as_session(store, project, id), 'xcodebuild')
    assert len(store.all("SELECT * FROM activity WHERE kind = 'area_needs'")) == 1


def test_a_machine_that_lacks_what_the_ticket_already_needs_fails_the_session(
    store: Store, project: str
) -> None:
    """Its report said it had the program when the ticket was given to it: a failed start, so it is not told
    again and again as a missing program, which would start the ticket over and over."""
    sessions.hello(store, 'box', BOX)
    ticket(store, project, 'T-1', needs=['xcodebuild'])
    id = sessions.start(store, OWNER, project, 'T-1')['id']
    sessions.lacks(store, as_session(store, project, id), 'xcodebuild')
    took = row(store, id)
    assert took['state'] == 'failed' and took['failed_for'] == 'program'


def test_only_a_session_on_a_ticket_says_it(store: Store, project: str) -> None:
    id = started_on_plain(store, project)
    with pytest.raises(Refused, match='Only a session that works on a ticket'):
        sessions.lacks(store, OWNER, 'xcodebuild')
    sessions.lacks(store, as_session(store, project, id), 'xcodebuild')  # its own key, once
    with pytest.raises(Refused, match='That session is over'):
        sessions.lacks(store, as_session(store, project, id), 'docker')


def test_a_plain_word_only_is_a_need(store: Store, project: str) -> None:
    id = started_on_plain(store, project)
    with pytest.raises(Refused, match='A need is a plain name'):
        sessions.lacks(store, as_session(store, project, id), '../evil')
    assert row(store, id)['state'] != 'ended'


def test_the_owner_or_the_orchestrator_sets_what_an_area_needs(store: Store, project: str) -> None:
    projects.set_area(store, OWNER, project, 'ios', ['xcodebuild', 'linux'])
    assert projects.get(store, project)['settings']['areas'] == {'ios': ['xcodebuild', 'linux']}

    store.add(
        'sessions', id=new_id(), ours=1, role='builder', project=project, machine='box', state='working',
        name='builder T-9', started=now(), updated=now(),
    )  # fmt: skip
    builder = store.one("SELECT id FROM sessions WHERE role = 'builder'")['id']
    with pytest.raises(Refused, match='Only the owner and the orchestrator'):
        projects.set_area(store, Who('agent', 'builder', project, builder), project, 'web', ['docker'])

    lead = new_id()
    store.add(
        'sessions', id=lead, ours=1, role=projects.ORCHESTRATOR, project=project, machine='box',
        state='working', name='orchestrator', lead_of='', started=now(), updated=now(),
    )  # fmt: skip
    projects.set_area(store, Who('agent', 'orchestrator', project, lead), project, 'web', ['docker'])
    assert projects.get(store, project)['settings']['areas']['web'] == ['docker']
    assert (
        projects.get(store, project)['settings']['states'] == projects.DEFAULTS['states']
    )  # nothing else moved
