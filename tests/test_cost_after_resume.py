"""The cost of a session counts once after it is resumed. Claude Code counts a session from its first start,
so the first total after a resume is compared with what the session had counted before, also when the runner
began again in between. A program that begins at zero again is counted as what it has, never as less."""

from collections.abc import Callable

import pytest
from conftest import Floor, until

from kairos import tickets_write
from kairos.floor import orchestrator, sessions
from kairos.runner.session import turn_amount
from kairos.store import Store
from kairos.who import OWNER, make_key


@pytest.mark.usefixtures('asked_before')
def test_a_session_resumed_twice_across_a_runner_restart_counts_each_turn_once(
    store: Store, go: Callable[..., Floor]
) -> None:
    key = make_key(store, 'machine', 'box')  # a runner begun again keeps its key, as a machine does
    it = go(key=key)
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(id, 'ended')  # turn one: 0.5

    orchestrator.say(it.store, OWNER, id, 'Two')  # resumed by the same runner: turn two, 1.0 in all
    until(lambda: it.session(id)['said'] == 'heard: Two')
    assert it.reaches(id, 'ended')['cost'] == 1.0

    it.runner.over.set()  # the runner stops, and begins again with the same key
    it.thread.join(30)
    again = go(key=key)
    orchestrator.say(again.store, OWNER, id, 'Three')  # resumed after a restart: turn three, 1.5 in all
    # The answer ends with the words; after a restart it may begin with the note that they may have been told
    # before (KAI-306), so it need not equal them.
    until(lambda: again.session(id)['said'].endswith('Three'))
    assert again.reaches(id, 'ended')['cost'] == 1.5
    args = again.started()[-1]['args']
    assert args[args.index('--resume') + 1] == id


def test_a_turn_counts_what_the_total_rose_by() -> None:
    assert turn_amount(0.0, 0.5) == 0.5  # a session's first turn
    assert turn_amount(0.5, 1.0) == 0.5  # a resumed turn: only what it added
    assert turn_amount(0.5, 0.5) == 0.0


def test_a_program_that_begins_at_zero_again_loses_no_turn_and_counts_none_negative() -> None:
    assert turn_amount(1.0, 0.5) == 0.5  # counted from zero again: the whole of its total is this turn
    assert turn_amount(1.0, 0.0) == 0.0
