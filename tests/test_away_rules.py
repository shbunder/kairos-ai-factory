"""The rules of a session whose work may go on elsewhere. A machine that starts again does not cut it off, and
a stop that finds its program gone still asks whether the work is away, and follows it if it is."""

from collections.abc import Callable
from typing import Any

import pytest
from conftest import Floor, until

from kairos import tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import machines as floor_machines
from kairos.floor import orchestrator, shared
from kairos.floor import sessions as floor_sessions
from kairos.runner import run as run_module
from kairos.store import Row, now
from kairos.who import OWNER


def working(it: Floor) -> str:
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    until(lambda: id in it.runner.running)  # its program is up; the state may already have moved on
    return id


def test_a_machine_that_starts_again_does_not_cut_off_a_session_gone_elsewhere(
    go: Callable[..., Floor],
) -> None:
    it = go()
    id = working(it)
    it.store.run('UPDATE sessions SET away = 1 WHERE id = ?', id)  # its work goes on outside this machine
    floor_sessions.hello(it.store, 'box', {})
    # What the hub decides: nothing failed, and no words were sent to start it again. Its state and whether it
    # is still away are what its runner makes of the look, a moment later, so they are not asked.
    assert it.session(id)['state'] != 'failed'
    kinds = [row['kind'] for row in it.store.all('SELECT kind FROM jobs WHERE session = ?', id)]
    assert 'look' in kinds and 'say' not in kinds  # its runner only looks at it again


def test_a_stop_whose_program_is_gone_follows_work_that_is_away(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    id = working(it)
    runner = it.runner
    running = runner.running.pop(id)
    running.closing()  # the program is gone, and that is no failure
    running.stop()
    agent = runner._known[runner._kept(id)['agent']]
    monkeypatch.setattr(agent, 'away', lambda order: True)  # what follows its work says it is still away
    followed: list[str] = []

    class Following:  # a stand-in for the program that follows the work again: nothing is started here
        alive = True
        gone = False
        trouble = None

        def __init__(self, agent: object, order: object, tell: object, seats: object = None) -> None:
            followed.append(order.session)

        def bid_farewell(self, owner: bool) -> None:
            followed.append('farewell')

        def closing(self) -> None:
            followed.append('closing')

        def stop(self) -> None:
            followed.append('stop')

    told: list[dict] = []
    real_tell = runner.tell
    monkeypatch.setattr(run_module, 'Running', Following)
    monkeypatch.setattr(runner, 'tell', lambda session, news: told.append(news) or real_tell(session, news))
    assert runner._stop({'session': id, 'away': True, 'owner': False}) is True
    assert followed == [id, 'farewell']  # it follows the work again, and asks it to stop only as asked
    assert not [news for news in told if news.get('state') == 'ended']  # and does not say it ended
    assert runner.running[id].__class__ is Following


def test_a_key_ended_during_a_far_start_keeps_the_ticket_while_its_work_goes_on(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stand-in for the cloud: this agent is marked as working outside its machine, and its program is the
    stand-in Claude. The machine's key ends while the start is under way, after its work began."""
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    monkeypatch.setattr(it.runner.agents['claude-code'], 'far', True)
    seen: list[Row] = []
    real_give = it.runner._give

    def give_after_the_key_ends(running: Any, text: str, job: str) -> None:
        it.store.run("UPDATE keys SET revoked = 1 WHERE kind = 'machine' AND name = 'box'")  # its key ends
        floor_sessions.leave(it.store, 'box')
        seen.append(shared.session(it.store, running.id))  # what the hub holds at that moment
        real_give(running, text, job)

    monkeypatch.setattr(it.runner, '_give', give_after_the_key_ends)
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    until(lambda: seen)
    assert seen[0]['state'] == 'waiting' and 'Look at' in seen[0]['waiting']
    assert tickets.get(it.store, 'thing', 'T-1')['session'] == id  # not freed while the work may go on


def test_a_far_start_that_began_nothing_frees_its_ticket(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    monkeypatch.setattr(it.runner.agents['claude-code'], 'far', True)

    def no_folder(*args: object, **more: object) -> None:  # the start is refused while it is prepared
        raise Refused('The folder of the branch cannot be made here.', why='setting')

    monkeypatch.setattr(it.runner.spaces, 'for_branch', no_folder)
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    one = it.reaches(id, 'failed')
    assert one['away'] == 0 and one['failed_for'] == 'setting'
    assert tickets.get(it.store, 'thing', 'T-1')['session'] is None


def test_a_machine_away_for_ten_minutes_comes_back_and_its_session_goes_on(go: Callable[..., Floor]) -> None:
    it = go()
    id = working(it)
    it.store.run("UPDATE machines SET seen = ? WHERE id = 'box'", now() - 600)  # silent for ten minutes
    # Not failed: the hub keeps the session. Not whether it is working, idle or ended: a made-up agent that
    # has ended its turn goes on to the state of a finished session, which says nothing about the break.
    assert it.session(id)['state'] != 'failed'
    assert tickets.get(it.store, 'thing', 'T-1')['session'] == id
    it.runner.report()  # the machine is back and reports
    assert floor_machines.machines(it.store)[0]['on'] is True
    orchestrator.say(it.store, OWNER, id, 'Still there after the break?')
    # The proof: a program of the session heard the words, and answered them. Whether that program is still
    # there afterwards is not asked: a session that took the words is the one that went on.
    until(lambda: 'heard: Still there after the break?' in it.lines(id))
    assert it.session(id)['state'] != 'failed'
