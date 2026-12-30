"""What Kairos starts by itself, and what it keeps a machine for. A machine is kept only for work that Kairos
would start there by itself if a place there were free, so a ticket that waits for something else holds up
nobody. And two sessions that ended are followed by a new one of the same role: one whose machine lacked a
program, and one whose handed-in work a phase sent back."""

from collections.abc import Callable

import pytest
from conftest import orchestrator
from test_phase_steps import AGENT, BOX, COMMAND, _flow, _head, _machine, _state, _ticket

from kairos import projects, shares, tickets, tickets_move, tickets_write
from kairos.floor import board, handout, jobs, phases, results, rules, sessions, shared
from kairos.floor.orchestrator import choose_after_failure
from kairos.store import Store, now
from kairos.who import OWNER, Who

MAC = {'name': 'Mac', 'agents': ['claude-code'], 'room': 3, 'has': ['linux', 'xcodebuild']}
PLAIN = {'name': 'Plain', 'agents': ['claude-code'], 'room': 1, 'has': ['linux']}


def _add(store: Store, project: str, key: str, **fields: object) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key=key, state='ready', **fields)


def _board(store: Store, project: str) -> None:
    """The Mac with places free, Plain with its one place, and a ticket that only the Mac can do. T-9 fits
    both, and says where work goes."""
    projects.update(store, OWNER, project, settings={'coordinator': True})
    sessions.hello(store, 'mac', MAC)
    sessions.hello(store, 'plain', PLAIN)
    _add(store, project, 'T-1', needs=['xcodebuild'])
    _add(store, project, 'T-9')


def _goes_to(store: Store, project: str, key: str = 'T-9') -> str:
    return sessions.start(store, OWNER, project, key)['machine']


def _had_a_builder(store: Store, project: str, key: str = 'T-1') -> None:
    store.add(
        'sessions', id=f'before {key}', ours=1, role='builder', project=project, ticket=key, machine='mac',
        state='ended', name=f'builder {key}', started=now() - 60, updated=now() - 50,
    )  # fmt: skip


def _waits_for_another(store: Store, project: str) -> None:
    _add(store, project, 'T-2', needs=['linux'])
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])


def _for_a_person(store: Store, project: str) -> None:
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='@owner')


def _coordinator_off(store: Store, project: str) -> None:
    projects.update(store, OWNER, project, settings={'coordinator': False})


def _at_its_most_starts(store: Store, project: str) -> None:
    projects.update(store, OWNER, project, settings={'builder_starts_per_ticket': 1})
    _had_a_builder(store, project)


def _project_without_a_share(store: Store, project: str) -> None:
    """The ticket stands in another project, which got nothing of the pie."""
    store.run("DELETE FROM tickets WHERE key = 'T-1'")
    projects.create(store, OWNER, 'other', 'Other', '', 'https://github.com/someone/other', {'prefix': 'O'})
    projects.update(store, OWNER, 'other', settings={'coordinator': True})
    _add(store, 'other', 'O-1', needs=['xcodebuild'])
    shares.divide(store, OWNER, {'thing': 100, 'other': 0})


def _without_its_agent(store: Store, project: str) -> None:
    """The Mac has the program, and not the coding agent of the other project: nothing of it starts there."""
    _project_without_a_share(store, project)
    shares.divide(store, OWNER, {'thing': 50, 'other': 50})
    projects.update(store, OWNER, 'other', settings={'agent': 'another'})


def test_a_machine_is_kept_for_work_that_kairos_starts_there(store: Store, project: str) -> None:
    _board(store, project)
    assert _goes_to(store, project) == 'plain'  # though the Mac has more places free


def test_a_machine_that_is_full_is_kept_too_for_what_starts_there_next(store: Store, project: str) -> None:
    _board(store, project)
    sessions.hello(store, 'mac', {**MAC, 'room': 1})
    _add(store, project, 'T-3')
    sessions.start(store, OWNER, project, 'T-3', machine='mac')
    sessions.start(store, OWNER, project, 'T-9', machine='plain')
    _add(store, project, 'T-4')
    why = next(t['why'] for t in board.board(store, OWNER, project) if t['key'] == 'T-4')
    assert 'Mac is kept for work that only it can do' in why['text']


@pytest.mark.parametrize(
    'held',
    [
        _had_a_builder,
        _waits_for_another,
        _for_a_person,
        _coordinator_off,
        _at_its_most_starts,
        _project_without_a_share,
        _without_its_agent,
    ],
)
def test_work_that_kairos_does_not_start_keeps_no_machine(
    store: Store, project: str, held: Callable[[Store, str], None]
) -> None:
    _board(store, project)
    held(store, project)
    assert _goes_to(store, project) == 'mac'  # the most free places: nothing is kept


def test_one_ticket_that_waits_for_somebody_does_not_hold_up_the_board(store: Store, project: str) -> None:
    _board(store, project)
    _had_a_builder(store, project)
    for n in (5, 6):
        _add(store, project, f'T-{n}')
    for _ in range(4):
        handout.hand_out(store)
    at_work = {row['ticket'] for row in store.all("SELECT ticket FROM sessions WHERE state = 'queued'")}
    assert at_work == {'T-5', 'T-6', 'T-9'}


def _as_itself(store: Store, id: str) -> Who:
    one = shared.session(store, id)
    return Who('agent', one['name'], one['project'], id)


def test_kairos_starts_the_next_session_where_the_missing_program_is(store: Store, project: str) -> None:
    _board(store, project)
    first = sessions.start(store, OWNER, project, 'T-9', machine='plain')['id']
    sessions.lacks(store, _as_itself(store, first), 'xcodebuild')
    store.run("DELETE FROM tickets WHERE key = 'T-1'")
    assert handout.hand_out(store) == ['thing/T-9']
    second = store.one("SELECT * FROM sessions WHERE ticket = 'T-9' ORDER BY rowid DESC")
    assert second['machine'] == 'mac'

    # Its report was wrong: that is a failure, and not a missing program again. So nothing goes round.
    sessions.lacks(store, _as_itself(store, second['id']), 'xcodebuild')
    assert handout.hand_out(store) == []


CHECKED = {'building': {'steps': [AGENT, COMMAND], 'back': 'building'}}  # the builder, then `make check`


def _checked(store: Store, phases_: dict[str, object] | None = None) -> None:
    _machine(store, 'box', BOX)
    _flow(store, CHECKED if phases_ is None else phases_)
    _ticket(store, 'T-1')


def _builds(store: Store, commit: str, outcome: str = 'success') -> None:
    """The builder that Kairos starts commits, hands in its result, and is over."""
    assert handout.hand_out(store) == ['thing/T-1']
    _head(store, 'box', 'story/T-1', commit)
    id = tickets.get(store, 'thing', 'T-1')['session']
    results.finish(store, _as_itself(store, id), outcome, 'It is built.')
    sessions.end(store, id, 'ended')


def _check_fails(store: Store, commit: str, outcome: str = 'failed') -> None:
    phases.tick(store)
    for one in jobs.take(store, 'box'):  # what the sessions left there, which are over
        if one['kind'] != 'command':
            jobs.finished(store, 'box', one['id'])
            continue
        result = {'outcome': outcome, 'sentence': 'It failed.', 'output': '', 'commit': commit}
        jobs.finished(store, 'box', one['id'], result=result)


def _why(store: Store) -> dict[str, object]:
    return next(t['why'] for t in board.board(store, OWNER, 'thing') if t['key'] == 'T-1')


def test_a_builder_whose_check_failed_starts_again_twice_and_then_the_orchestrator_chooses(
    store: Store, project: str
) -> None:
    _checked(store)
    for commit in ('c1', 'c2', 'c3'):
        _builds(store, commit)
        assert handout.hand_out(store) == []  # its check is next, not a second builder
        _check_fails(store, commit)
    assert handout.hand_out(store) == []
    assert 'waits for the orchestrator' in str(_why(store)['text'])


def test_a_builder_sent_back_from_a_later_phase_starts_again(store: Store, project: str) -> None:
    _checked(store, {
        'building': {'steps': [AGENT], 'back': 'building'},
        'checking': {'steps': [COMMAND], 'back': 'building'},
    })  # fmt: skip
    _builds(store, 'c1')
    assert _state(store, 'T-1') == 'checking'
    _check_fails(store, 'c1')
    assert _state(store, 'T-1') == 'building'
    assert handout.hand_out(store) == ['thing/T-1']


def test_a_builder_sent_back_still_counts_to_the_most_starts_of_its_ticket(
    store: Store, project: str
) -> None:
    _checked(store)
    projects.update(store, OWNER, 'thing', settings={'builder_starts_per_ticket': 1})
    _builds(store, 'c1')
    _check_fails(store, 'c1')
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == 'ticket_full'


def _breaks_off(store: Store) -> None:
    """The builder at work ends without a result, long enough ago for Kairos to start one more."""
    id = tickets.get(store, 'thing', 'T-1')['session']
    sessions.end(store, id, 'ended')
    store.run('UPDATE sessions SET updated = ? WHERE id = ?', now() - 86400, id)


def test_builders_that_stop_after_a_send_back_without_a_result_wait_for_somebody_after_the_second(
    store: Store, project: str
) -> None:
    _checked(store)
    _builds(store, 'c1')
    _check_fails(store, 'c1')
    for _ in range(2):
        assert handout.hand_out(store) == ['thing/T-1']
        _breaks_off(store)
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == rules.LEFT_UNDONE


def test_a_ticket_that_a_person_moved_back_still_waits_for_somebody(store: Store, project: str) -> None:
    _checked(store, {
        'building': {'steps': [AGENT], 'back': 'building'},
        'checking': {'steps': [COMMAND], 'back': 'building'},
    })  # fmt: skip
    _builds(store, 'c1')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'building', 'Not like this.')
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == rules.LEFT_UNDONE


def test_a_new_commit_alone_starts_no_second_builder(store: Store, project: str) -> None:
    """A commit that comes in late makes the steps run again, and nobody sent the ticket back."""
    _checked(store)
    _builds(store, 'c1')
    _head(store, 'box', 'story/T-1', 'c2')
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == rules.LEFT_UNDONE


def _sent_back_and_made_ready(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    """KAI-357 on 27 December 2026: the builder handed in success, and the check could not run until the
    orchestrator sent the ticket back and moved it to Ready, to wait for another."""
    monkeypatch.setattr(phases, 'PAUSES', (0, 0, 0))
    _checked(store)
    workers = {'ready': 'builder', 'building': 'builder'}  # as a new project has them
    projects.update(store, OWNER, 'thing', settings={'workers': workers})
    _builds(store, 'c1')
    for _ in range(4):
        _check_fails(store, 'c1', 'could not run')
    phases.tick(store)
    lead = orchestrator(store)
    choose_after_failure(store, lead, 'thing', 'T-1', 'send_back', 'Wait for the repair of the check.')
    tickets_move.move(store, lead, 'thing', 'T-1', 'ready', 'It waits for T-2.')


def test_a_ticket_sent_back_and_then_made_ready_starts_once_it_waits_for_nothing(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sent_back_and_made_ready(store, monkeypatch)
    tickets_write.add(store, OWNER, project, 'The repair', key='T-2', state='idea')
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    assert handout.hand_out(store) == []
    tickets_move.move(store, OWNER, project, 'T-2', 'done', 'Shown by hand.')
    assert handout.hand_out(store) == ['thing/T-1']


def test_a_ticket_sent_back_and_made_ready_is_not_started_over_its_most_builder_starts(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sent_back_and_made_ready(store, monkeypatch)
    projects.update(store, OWNER, 'thing', settings={'builder_starts_per_ticket': 1})
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == 'ticket_full'


@pytest.mark.parametrize('building', ['builder', 'maker'])
def test_a_ready_ticket_at_its_most_is_held_where_the_project_names_no_agent_for_ready(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch, building: str
) -> None:
    """There Kairos starts a builder all the same, so its starts count, whoever builds in the next state."""
    _sent_back_and_made_ready(store, monkeypatch)
    agents = [{'id': id, 'name': id} for id in ('orchestrator', 'builder', 'reviewer', 'maker')]
    workers = {'ready': '', 'building': building}
    limit = {'builder_starts_per_ticket': 1}
    projects.update(store, OWNER, project, settings={'agents': agents, 'workers': workers, **limit})
    tickets_write.add(store, OWNER, project, 'An idea', key='T-3', state='idea')
    _had_a_builder(store, project, 'T-3')
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == 'ticket_full'
    assert tickets.held_back(store, project) == {'T-1': 1}  # nobody is next on the idea: nothing is asked
    projects.update(store, OWNER, project, settings={'builder_starts_per_ticket': 2})
    assert handout.hand_out(store) == ['thing/T-1']


def test_a_ticket_not_handed_on_is_still_held_when_it_is_made_ready(store: Store, project: str) -> None:
    _checked(store)
    for _ in range(2):
        assert handout.hand_out(store) == ['thing/T-1']
        _breaks_off(store)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready', 'Later.')
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == rules.LEFT_UNDONE


def test_a_ticket_that_went_on_and_was_then_made_ready_waits_for_somebody(store: Store, project: str) -> None:
    """The last move of a phase took it on to the next one: nobody sent it back."""
    _checked(store, {
        'building': {'steps': [AGENT], 'back': 'building'},
        'checking': {'steps': [COMMAND], 'back': 'building'},
    })  # fmt: skip
    _builds(store, 'c1')
    assert _state(store, 'T-1') == 'checking'
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready', 'Not now.')
    assert handout.hand_out(store) == []
    assert _why(store)['rule'] == rules.LEFT_UNDONE
