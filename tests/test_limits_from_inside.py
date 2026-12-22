"""KAI-41: a session Kairos started may not lift a limit, may not change what never happens without the owner,
may not change the reserve on the plan, and may not try again on its own. It may only ask the owner.

Every limit has a test here that a session key is refused: a builder, the orchestrator, and one opened by hand
(an agent's key with no session). A refused change leaves the settings as they were."""

import pytest

from kairos import asks, projects, schedule, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import ceilings
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.store import Store, new_id, now
from kairos.who import OWNER, Who

REPO = 'https://github.com/someone/other.git'
BY_HAND = Who('agent', 'a laptop')  # a key of the owner's, used by a Claude session the owner opened

# One value per limit that is not the one it has as it comes: a session may not set any of them.
LIMITS: dict[str, object] = {
    'builder_starts_per_ticket': 100,
    'sessions_per_day': 100,
    'reserve': 50,
    'schedule_lines': 5,
    'schedule_dollars': 100,
    'at_most': {'building': 50},
    'agents': [
        {'id': 'orchestrator', 'name': 'Orchestrator', 'machine': '', 'at_once': 0},
        {'id': 'builder', 'name': 'Builder', 'machine': '', 'at_once': 3},
        {'id': 'reviewer', 'name': 'Reviewer', 'machine': '', 'at_once': 0},
    ],  # at_once: how many run at once, a limit too
    'coordinator': True,
    'permission_mode': 'dontAsk',
}


def session(store: Store, project: str, role: str, ticket: str = '', **extra: object) -> Who:
    """A session Kairos started, as its key sees it: a row of the sessions table and a key with its id."""
    id = new_id()
    store.add(
        'sessions', id=id, project=project, machine='box', role=role, state=extra.pop('state', 'working'),
        ours=1, ticket=ticket or None, started=now(), updated=now(),
        lead_of='' if role == 'orchestrator' else None, **extra,
    )  # fmt: skip
    return Who('agent', role, project, id)


def every_session_key(store: Store, project: str) -> list[Who]:
    """Each kind of key that is not the owner's: a builder, the orchestrator, and a session opened by hand."""
    return [
        session(store, project, 'builder', 'T-1'),
        session(store, project, 'orchestrator'),
        Who('agent', 'a laptop', project),
    ]


def ticket(store: Store, project: str, key: str = 'T-1', state: str = 'building') -> None:
    tickets_write.add(store, OWNER, project, 'Work', key=key, state=state)


def test_a_session_key_changes_no_limit_of_the_project(store: Store, project: str) -> None:
    for who in every_session_key(store, project):
        for name, value in LIMITS.items():
            before = projects.get(store, project)['settings'][name]
            with pytest.raises(Refused):
                projects.update(store, who, project, settings={name: value})
            assert projects.get(store, project)['settings'][name] == before, name


def test_a_session_key_changes_no_limit_by_a_new_project(store: Store, project: str) -> None:
    """A key of the owner's with no project may add one; the limits it would set are the owner's to set."""
    for name, value in LIMITS.items():
        with pytest.raises(Refused):
            projects.create(store, BY_HAND, 'other', 'Other', '', REPO, {name: value})
    assert projects.get(store, project)['settings']['at_most'] == {'building': 4}


def test_a_new_project_starts_with_an_at_most_no_higher_than_the_standard(store: Store, project: str) -> None:
    """Bringing a project (the onboard skill) sets at_most with the new project: it may be stricter than the
    standard, never looser. A project that exists has no such change from a key with no project."""
    states = projects.DEFAULTS['states']
    stricter = projects.create(
        store, BY_HAND, 'other', 'Other', '', REPO, {'states': states, 'at_most': {'building': 2, 'built': 1}}
    )
    assert stricter['settings']['at_most'] == {'building': 2, 'built': 1}
    for looser in ({}, {'building': 5}):
        with pytest.raises(Refused):
            projects.create(store, BY_HAND, f'more-{len(looser)}', 'More', '', '', {'at_most': looser})
    with pytest.raises(Refused):
        projects.update(store, BY_HAND, project, settings={'at_most': {'building': 1}})


def test_a_session_key_puts_no_state_of_the_owners_in_the_list(store: Store, project: str) -> None:
    """The states the owner moves tickets to are the owner's list: a new project may not start with one."""
    owned = [{**s, 'owner': True} if s['id'] == 'done' else s for s in projects.DEFAULTS['states']]
    for who in every_session_key(store, project):
        with pytest.raises(Refused):
            projects.update(store, who, project, settings={'states': owned})
    with pytest.raises(Refused):
        projects.create(store, BY_HAND, 'other', 'Other', '', REPO, {'states': owned})


def test_a_session_key_moves_no_ticket_into_or_past_a_state_of_the_owners(store: Store, project: str) -> None:
    owned = [{**s, 'owner': True} if s['id'] == 'built' else s for s in projects.DEFAULTS['states']]
    projects.update(store, OWNER, project, settings={'states': owned})
    ticket(store, project, 'T-1', 'building')
    ticket(store, project, 'T-2', 'built')
    builder = session(store, project, 'builder', 'T-1')
    with pytest.raises(Refused):
        tickets_move.move(store, builder, project, 'T-1', 'built')  # into the owner's state
    with pytest.raises(Refused):
        tickets_move.move(store, builder, project, 'T-1', 'done')  # past it
    assert tickets.get(store, project, 'T-1')['state'] == 'building'


def test_a_session_key_tries_no_failed_session_again(store: Store, project: str) -> None:
    ticket(store, project)
    failed = session(store, project, 'builder', 'T-1', state='failed', failed_for='machine')
    for who in every_session_key(store, project):
        with pytest.raises(Refused):
            floor_sessions.retry(store, who, failed.session)


def test_a_builder_at_the_ceiling_starts_no_other_session_itself(store: Store, project: str) -> None:
    """The ceiling holds for a session's own start: a builder never hands itself a new one."""
    ticket(store, project)
    for _ in range(6):
        session(store, project, 'builder', 'T-1', state='ended')
    builder = session(store, project, 'builder', 'T-1', state='ended')
    with pytest.raises(Refused):
        floor_sessions.start(store, builder, project, 'T-1')


def test_a_session_key_wakes_no_builder_past_the_ceiling(store: Store, project: str) -> None:
    ticket(store, project)
    for _ in range(6):
        session(store, project, 'builder', 'T-1', state='ended')
    ended = session(store, project, 'builder', 'T-1', state='ended')
    with pytest.raises(Refused):
        floor_orchestrator.say(store, ended, ended.session, 'Again')


def test_a_session_key_answers_no_question_about_the_ceiling(store: Store, project: str) -> None:
    """Go on raises the room of a ticket; only the owner answers that question."""
    ticket(store, project)
    for _ in range(6):
        session(store, project, 'builder', 'T-1', state='ended')
    ceilings.tell_ceilings(store)
    (ask,) = [a for a in asks.waiting(store, OWNER, project) if a['ticket']]
    for who in every_session_key(store, project):
        with pytest.raises(Refused):
            floor_orchestrator.answer_card(store, who, ask['id'], 'Go on')
    assert tickets.get(store, project, 'T-1')['room'] == 0
    assert tickets.get(store, project, 'T-1')['stopped'] == 0


def test_a_session_key_puts_no_schedule_line_beyond_the_owners_numbers(store: Store, project: str) -> None:
    builder = session(store, project, 'builder', 'T-1')
    orchestrator = session(store, project, 'orchestrator')
    line = {'role': 'builder', 'look': 'Gaps', 'every': 'week', 'cost': 1.0}
    with pytest.raises(Refused):  # with no lines let, nobody but the owner
        schedule.put(store, orchestrator, project, 'Look', line)
    with pytest.raises(Refused):
        schedule.put(store, builder, project, 'Look', line)
    projects.update(store, OWNER, project, settings={'schedule_lines': 1, 'schedule_dollars': 5})
    with pytest.raises(Refused):  # over the dollars a day
        schedule.put(store, orchestrator, project, 'Look', {**line, 'cost': 40.0})
    schedule.put(store, orchestrator, project, 'Look', line)  # within both numbers: the owner's to let
    with pytest.raises(Refused):  # and not one line more
        schedule.put(store, orchestrator, project, 'More', line)
    assert len(schedule.every(store, OWNER, project)['lines']) == 1
