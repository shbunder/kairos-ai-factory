"""After a phase failed the third time, the orchestrator chooses one thing (KAI-334): try again, send back
with a note, change the ticket, ask the owner, or give it up. A failed step is never passed. Nobody chooses
within half an hour: the owner is asked. A ticket with none of the four reasons is a fault of Kairos. Each
rule is held by a test that fails without it."""

import pytest
from conftest import orchestrator
from test_phase_steps import (
    BOX,
    _command_jobs,
    _flow,
    _head,
    _machine,
    _progress,
    _row,
    _run_check,
    _state,
    _ticket,
)

from kairos import asks, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import board as floor_board
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import phases, shared
from kairos.floor.scene import Scene
from kairos.store import Store
from kairos.who import OWNER


def _stuck_on_check(store: Store) -> None:
    """T-1's check failed three times on three commits: it waits for the orchestrator."""
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    for commit in ('c1', 'c2', 'c3'):
        _head(store, 'box', 'story/T-1', commit)
        _run_check(store, 'failed', commit)
        if commit != 'c3':  # sent back, then its repair is committed: back to the check
            store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')
    assert _progress(store, 'T-1')['stuck'] == 'checking'


def _choose(store: Store, choice: str, note: str = '') -> None:
    floor_orchestrator.choose_after_failure(store, orchestrator(store), 'thing', 'T-1', choice, note)


def _comments(store: Store) -> list[str]:
    return [
        a['text'] for a in store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'comment'")
    ]


def _questions(store: Store) -> list[dict[str, object]]:
    return store.all("SELECT * FROM asks WHERE ticket = 'T-1' AND kind = 'question' ORDER BY at")


def test_try_again_runs_the_phase_once_more_and_keeps_its_count(store: Store, project: str) -> None:
    _stuck_on_check(store)
    _choose(store, 'again', 'Try once more.')
    progress = _progress(store, 'T-1')
    assert progress['stuck'] == '' and progress['fails'] == {'checking': 3}
    phases.tick(store)
    assert len(_command_jobs(store)) == 4  # the command runs again, on the same commit
    assert _state(store, 'T-1') == 'checking'


def test_try_again_starts_an_agents_step_now(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='building')
    store.set(
        'tickets',
        {'project': 'thing', 'key': 'T-1'},
        phase_steps={'state': 'building', 'stuck': 'building', 'fails': {'building': 3}, 'since': 1.0},
    )
    sessions_before = store.all("SELECT id FROM sessions WHERE ticket = 'T-1'")
    _choose(store, 'again', 'Its builder tries again.')
    assert _progress(store, 'T-1')['stuck'] == ''
    assert len(store.all("SELECT id FROM sessions WHERE ticket = 'T-1'")) == len(sessions_before) + 1


def test_send_back_goes_to_the_state_the_phase_names_with_the_note_and_the_failed_commit_is_not_judged_again(
    store: Store, project: str
) -> None:
    _stuck_on_check(store)
    _choose(store, 'send_back', 'Fix the lint errors first.')
    assert _state(store, 'T-1') == 'building'
    assert 'Fix the lint errors first.' in _comments(store)
    assert _progress(store, 'T-1')['stuck'] == ''
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')  # the repair is not there yet
    before = len(_command_jobs(store))
    phases.tick(store)
    assert len(_command_jobs(store)) == before  # c3 was sent back: it is not judged again


def test_change_needs_an_edit_then_counts_the_failures_from_zero(store: Store, project: str) -> None:
    _stuck_on_check(store)
    with pytest.raises(Refused, match='Change T-1 first'):
        _choose(store, 'change')
    assert _progress(store, 'T-1')['stuck'] == 'checking'  # nothing was chosen
    tickets_write.edit(store, OWNER, 'thing', 'T-1', body='The check now covers the lint too.')
    _choose(store, 'change')
    progress = _progress(store, 'T-1')
    assert progress['stuck'] == '' and progress['fails'] == {'checking': 0}
    assert _state(store, 'T-1') == 'checking'


def test_ask_the_owner_leaves_the_ticket_with_the_owner_until_the_answer(store: Store, project: str) -> None:
    _stuck_on_check(store)
    _choose(store, 'owner', 'Is the lint rule still wanted?')
    (question,) = _questions(store)
    assert question['answered'] is None and 'lint rule' in question['question']
    assert _progress(store, 'T-1')['asked'] == question['id']
    assert _state(store, 'T-1') == 'checking'
    assert 'owner' in phases._blocked(store, 'thing', _row(store), 'checking', 'command')
    asks.answer(store, OWNER, question['id'], 'Drop the rule.')
    assert 'orchestrator' in phases._blocked(store, 'thing', _row(store), 'checking', 'command')


def test_give_up_moves_the_ticket_to_dropped_with_the_reason(store: Store, project: str) -> None:
    _stuck_on_check(store)
    _choose(store, 'give_up', 'The check cannot pass on this branch.')
    assert _state(store, 'T-1') == 'dropped'
    assert _progress(store, 'T-1')['stuck'] == ''
    moves = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")
    assert any('The check cannot pass on this branch.' in move['text'] for move in moves)


def test_the_orchestrator_cannot_pass_a_failed_command(store: Store, project: str) -> None:
    _stuck_on_check(store)
    with pytest.raises(Refused, match='cannot be passed'):
        tickets_move.move(store, orchestrator(store), 'thing', 'T-1', 'done', 'Checked by hand.')
    assert _state(store, 'T-1') == 'checking'


def test_a_choice_is_the_orchestrators_and_needs_a_failure(store: Store, project: str) -> None:
    _stuck_on_check(store)
    with pytest.raises(Refused, match='Only the orchestrator'):
        floor_orchestrator.choose_after_failure(store, OWNER, 'thing', 'T-1', 'again')
    with pytest.raises(Refused, match='Choose one of'):
        _choose(store, 'pass')
    _choose(store, 'again')
    with pytest.raises(Refused, match='no failure to choose for'):
        _choose(store, 'again')


def test_no_choice_within_half_an_hour_asks_the_owner_once(store: Store, project: str, monkeypatch) -> None:
    _stuck_on_check(store)
    since = _progress(store, 'T-1')['since']
    monkeypatch.setattr(phases, 'now', lambda: since + shared.CHOOSE_FOR - 1)
    phases.ask_if_unchosen(store)
    assert _questions(store) == []
    monkeypatch.setattr(phases, 'now', lambda: since + shared.CHOOSE_FOR + 1)
    phases.ask_if_unchosen(store)
    phases.ask_if_unchosen(store)  # one question, not one each round
    (question,) = _questions(store)
    assert question['answered'] is None and question['speaker'] == 'kairos'
    assert _progress(store, 'T-1')['asked'] == question['id']
    assert 'owner' in phases._blocked(store, 'thing', _row(store), 'checking', 'command')


def test_an_answer_starts_the_half_hour_again(store: Store, project: str, monkeypatch) -> None:
    _stuck_on_check(store)
    since = _progress(store, 'T-1')['since']
    monkeypatch.setattr(phases, 'now', lambda: since + shared.CHOOSE_FOR + 1)
    phases.ask_if_unchosen(store)
    (question,) = _questions(store)
    answered = since + shared.CHOOSE_FOR + 100
    store.run('UPDATE asks SET answered = ?, answer = ? WHERE id = ?', answered, 'Wait.', question['id'])
    monkeypatch.setattr(phases, 'now', lambda: answered + shared.CHOOSE_FOR - 1)
    phases.ask_if_unchosen(store)
    assert len(_questions(store)) == 1
    monkeypatch.setattr(phases, 'now', lambda: answered + shared.CHOOSE_FOR + 1)
    phases.ask_if_unchosen(store)
    assert len(_questions(store)) == 2


def test_a_ticket_with_none_of_the_reasons_is_reported_as_a_fault(
    store: Store, project: str, monkeypatch
) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='building')
    monkeypatch.setattr(floor_board, 'why_not', lambda *args, **kwargs: None)
    why = floor_board._why_nobody(Scene(store, 'thing'), tickets.get(store, 'thing', 'T-1'))
    assert why is not None and why.rule == 'strange'
    assert 'fault of Kairos' in why.text


def test_a_ticket_with_a_reason_is_not_a_fault(store: Store, project: str) -> None:
    _stuck_on_check(store)
    why = floor_board._why_nobody(Scene(store, 'thing'), tickets.get(store, 'thing', 'T-1'))
    assert why is not None and why.rule == phases.PHASE and 'orchestrator' in why.text
