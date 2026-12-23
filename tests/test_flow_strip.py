"""The strip of a ticket's phases (KAI-317, floor/flow.py): each phase with its steps, every round of it, and
one sentence on what runs now and what comes next. The agent is a stand-in, as in test_phase_steps.py, and so
is the machine that runs the command."""

from test_phase_steps import _flow, _hand_in, _head, _machine, _run_check, _ticket

from kairos import tickets_write
from kairos.floor import board, flow
from kairos.store import Store
from kairos.who import OWNER


def _strip(store: Store, key: str) -> dict[str, object]:
    return board.ticket(store, OWNER, 'thing', key)['flow']


def _phase(strip: dict[str, object], state: str) -> dict[str, object]:
    (one,) = [p for p in strip['phases'] if p['state'] == state]  # type: ignore[attr-defined]
    return one


def test_a_result_keeps_the_state_its_round_ran_in(store: Store, project: str) -> None:
    _machine(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 9})
    _flow(store)
    _ticket(store, 'T-1')
    _hand_in(store, 'T-1', 'failed', 'Not yet.')
    (row,) = store.all('SELECT state FROM results WHERE ticket = ?', 'T-1')
    assert row['state'] == 'building'


def test_a_ticket_sent_back_shows_both_its_rounds_of_the_phase(store: Store, project: str) -> None:
    _machine(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 9})
    _flow(store)
    _ticket(store, 'T-1')
    _hand_in(store, 'T-1', 'failed', 'The tests broke.', 'boom: the tests broke')
    _hand_in(store, 'T-1', 'success', 'It is built.')
    building = _phase(_strip(store, 'T-1'), 'building')
    (step,) = building['steps']  # type: ignore[misc]
    assert [r['outcome'] for r in step['rounds']] == ['failed', 'success']  # type: ignore[index]
    assert step['rounds'][0]['report'] == 'boom: the tests broke'  # type: ignore[index]
    assert step['status'] == 'done'  # type: ignore[index]


def test_a_command_step_shows_its_run_with_its_output_and_the_sentence_says_what_comes_next(
    store: Store, project: str
) -> None:
    _machine(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 9})
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    strip = _strip(store, 'T-1')
    # Its command waits for its turn on a machine: the sentence says so, as the board does.
    assert strip['sentence'] == 'Now: Its command starts when its turn comes. Next: Done.'  # type: ignore[index]
    _run_check(store, 'failed', 'c1', output='boom: the tests broke')
    checking = _phase(_strip(store, 'T-1'), 'checking')
    (step,) = checking['steps']  # type: ignore[misc]
    assert [r['outcome'] for r in step['rounds']] == ['failed']  # type: ignore[index]
    assert step['rounds'][0]['report'] == 'boom: the tests broke'  # type: ignore[index]
    assert step['status'] == 'failed'  # type: ignore[index]
    assert _strip(store, 'T-1')['sentence'].startswith('Now: ')  # type: ignore[index]


def test_a_ticket_that_is_done_says_nothing_runs_on_it(store: Store, project: str) -> None:
    _machine(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 9})
    _flow(store)
    _ticket(store, 'T-1')
    _hand_in(store, 'T-1', 'success', 'It is built.')
    _head(store, 'box', 'story/T-1', 'c1')
    _run_check(store, 'success', 'c1')
    strip = _strip(store, 'T-1')
    assert all(p['at'] == 'passed' for p in strip['phases'])  # type: ignore[attr-defined]
    assert strip['sentence'] == 'Nothing runs on it: it is Done.'  # type: ignore[index]


def test_a_waiting_ticket_names_what_it_waits_for(store: Store, project: str) -> None:
    _machine(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 9})
    _flow(store)
    _ticket(store, 'T-1')
    tickets_write.add(store, OWNER, 'thing', 'T-2', key='T-2', state='building', blocked_by=['T-1'])
    assert _strip(store, 'T-2')['sentence'] == 'Now: Waits for T-1. Next: Checking.'  # type: ignore[index]


def test_a_project_without_phases_has_no_strip(store: Store, project: str) -> None:
    _ticket(store, 'T-1')
    flow_now = board.ticket(store, OWNER, 'thing', 'T-1')['flow']
    assert flow_now == {'phases': [], 'sentence': ''}


def test_the_sentence_ends_with_one_full_stop_and_is_cut_when_it_is_long() -> None:
    assert flow._end('Now: a.') == 'Now: a.'
    assert flow._end('Now: a') == 'Now: a.'
    assert len(flow._end('Now: ' + 'x' * 400)) == flow.SENTENCE + 1
