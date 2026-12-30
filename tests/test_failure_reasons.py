"""A failed session says why it failed, as one reason. Only a reason that passes may be tried again, and only
when the owner presses Try again: nothing starts a failed session by itself. A sign-in, a full plan, a wrong
setting or an unknown reason is said, with what to do, and never started again."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import Floor, People, until

from kairos import projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import board, handout, rules, scene, shared
from kairos.floor import handout as floor_handout
from kairos.floor import machines as floor_machines
from kairos.floor import sessions as floor_sessions
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.session import Running
from kairos.store import Row
from kairos.who import OWNER


def begun(it: Floor, key: str = 'T-1') -> str:
    """A session on a new ticket. The ticket says 'please take long', so the session, and a retry of it,
    stays at work until the test ends it: else `working` is over before a slow test looks."""
    tickets_write.add(it.store, OWNER, 'thing', 'Paint please take long', key=key)
    return floor_sessions.start(it.store, OWNER, 'thing', key)['id']


def on_ticket(it: Floor, key: str = 'T-1') -> list[str]:
    return [
        row['id'] for row in it.store.all('SELECT id FROM sessions WHERE ticket = ? ORDER BY started', key)
    ]


def offered(it: Floor, id: str, key: str = 'T-1') -> dict:
    (one,) = [row for row in board.ticket(it.store, OWNER, 'thing', key)['sessions'] if row['id'] == id]
    return one


def test_a_sign_in_failure_is_said_and_never_started_again(go: Callable[..., Floor], tmp_path: Path) -> None:
    it = go()
    program = tmp_path / 'bin' / 'claude'
    good = program.read_text()
    program.write_text('#!/bin/sh\necho "Please run /login" >&2\nexit 1\n')
    id = begun(it)
    one = it.reaches(id, 'failed')
    assert one['failed_for'] == 'sign_in'
    assert 'Please run /login' in one['waiting']
    program.write_text(good)  # the sign-in may be fixed now: still nothing starts by itself
    assert len(on_ticket(it)) == 1
    assert it.started() == []
    assert offered(it, id)['retry'] is False
    assert offered(it, id)['todo'].startswith('Not tried again. Sign Claude Code in')
    with pytest.raises(Refused, match='Not tried again'):
        floor_sessions.retry(it.store, OWNER, id)
    assert len(on_ticket(it)) == 1


def test_a_program_that_goes_as_it_gets_its_first_words_has_failed(
    go: Callable[..., Floor], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hub was told `working` just before the words, and they did not reach the program. The session has
    failed: else it stays at work for the hub, for ever, and keeps its ticket."""
    it = go()
    # It takes no words from the moment it says why, and is still there when the runner looks.
    program = '#!/bin/sh\nexec 0<&-\necho "Please run /login" >&2\nsleep 60\n'
    (tmp_path / 'bin' / 'claude').write_text(program)
    real_say = Running.say

    def say(self: Running, text: str, job: str = '') -> bool:
        until(self.why)
        return real_say(self, text, job)

    monkeypatch.setattr(Running, 'say', say)
    one = it.reaches(begun(it), 'failed')
    assert one['failed_for'] == 'sign_in'
    assert 'Please run /login' in one['waiting']
    assert board.ticket(it.store, OWNER, 'thing', 'T-1')['session'] is None  # the ticket is free again


def test_a_sign_in_that_fails_a_job_is_named_as_one(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure reaches the hub as the job's error, not as the program's last words: the runner's agent
    still names the sign-in, so it is never called `other`."""
    it = go()

    def start(job: Row) -> bool:
        raise RuntimeError('Please run /login')  # the start fails before the program says anything

    monkeypatch.setitem(it.runner._kinds, 'start', start)
    id = begun(it)
    one = it.reaches(id, 'failed')
    assert one['failed_for'] == 'sign_in'
    assert offered(it, id)['retry'] is False
    assert offered(it, id)['todo'].startswith('Not tried again. Sign Claude Code in')


@pytest.mark.parametrize('why', ['sign_in', 'plan', 'setting', 'program'])
def test_a_reason_that_does_not_pass_is_said_and_not_tried(go: Callable[..., Floor], why: str) -> None:
    it = go()
    id = begun(it)
    it.reaches(id, 'working')
    floor_sessions.end(it.store, id, 'failed', 'The reason, in words.', why)
    assert shared.session(it.store, id)['failed_for'] == why
    assert offered(it, id)['retry'] is False
    with pytest.raises(Refused, match='Not tried again'):
        floor_sessions.retry(it.store, OWNER, id)
    assert len(on_ticket(it)) == 1


def test_a_failure_without_a_known_reason_is_other(go: Callable[..., Floor]) -> None:
    it = go()
    id = begun(it)
    it.reaches(id, 'working')
    floor_sessions.end(it.store, id, 'failed', 'Something odd.', 'a reason nobody named')
    assert shared.session(it.store, id)['failed_for'] == 'other'
    floor_sessions.end(it.store, begun(it, 'T-2'), 'failed', 'No reason at all.')
    assert shared.session(it.store, on_ticket(it, 'T-2')[0])['failed_for'] == 'other'


def test_a_failure_that_passes_is_tried_again_by_one_press_only(go: Callable[..., Floor]) -> None:
    it = go()
    id = begun(it)
    it.reaches(id, 'working')
    floor_sessions.end(it.store, id, 'failed', 'Its machine lost its notes.', 'machine')
    assert offered(it, id)['retry'] is True
    again = floor_sessions.retry(it.store, OWNER, id)
    assert again['id'] != id and again['ticket'] == 'T-1'
    with pytest.raises(Refused):  # the ticket is taken by the start: a second press finds it so
        floor_sessions.retry(it.store, OWNER, id)
    assert len(on_ticket(it)) == 2
    it.reaches(again['id'], 'working')

    # The programs of the retry only: the failed session may have begun to start its own.
    def launched() -> list[Row]:
        return [one for one in it.started() if again['id'] in one['args']]

    until(launched)  # the retry's program is started, as it is told to
    assert len(launched()) == 1  # one program, for one press


def test_a_retry_keeps_the_limits_of_a_start(go: Callable[..., Floor]) -> None:
    it = go()
    id = begun(it)
    it.reaches(id, 'working')
    floor_sessions.end(it.store, id, 'failed', 'Its machine lost its notes.', 'machine')
    settings = projects.get(it.store, 'thing')['settings']
    projects.update(it.store, OWNER, 'thing', settings={**settings, 'builder_starts_per_ticket': 1})
    with pytest.raises(Refused):  # one session on a ticket is the most: the failed one is that one
        floor_sessions.retry(it.store, OWNER, id)
    assert len(on_ticket(it)) == 1


def test_a_member_cannot_try_again(go: Callable[..., Floor], people: People) -> None:
    it = go()
    id = begun(it)
    it.reaches(id, 'working')
    floor_sessions.end(it.store, id, 'failed', 'Its machine lost its notes.', 'machine')
    people.invite('bob', thing='member')
    with pytest.raises(Refused):
        floor_sessions.retry(it.store, people.who('bob'), id)
    assert len(on_ticket(it)) == 1


def test_a_session_that_did_not_fail_is_not_tried_again(go: Callable[..., Floor]) -> None:
    it = go()
    id = begun(it)
    it.reaches(id, 'working')
    with pytest.raises(Refused, match='did not fail'):
        floor_sessions.retry(it.store, OWNER, id)
    assert len(on_ticket(it)) == 1


def test_a_wrong_setting_is_named_as_one(go: Callable[..., Floor]) -> None:
    it = go(repos=('github.com/me/*',))  # this machine does not take the project
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    with it.store.change():  # the runner refuses it too, when the hub does not know what the machine takes
        told = {**floor_machines.machines(it.store)[0]['report'], 'repos': None}
        it.store.set('machines', {'id': 'box'}, report=told)
        id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    one = it.reaches(id, 'failed')
    assert 'may not work on' in one['waiting']
    assert one['failed_for'] == 'setting'
    assert offered(it, id)['retry'] is False


def test_the_claude_code_names_a_sign_in_and_a_used_up_plan() -> None:
    agent = ClaudeCode()
    assert agent.reason_of('Claude Code is signed out on this machine. Run: claude auth login') == 'sign_in'
    assert agent.reason_of('Please run /login') == 'sign_in'
    assert agent.reason_of('Claude AI usage limit reached|1767000000') == 'plan'
    assert agent.reason_of('out of memory') == ''


def coordinated(it: Floor) -> None:
    """The owner lets Kairos hand out the work itself: the rounds of `hand_out` start what is free."""
    projects.update(it.store, OWNER, 'thing', settings={'coordinator': True})


def test_a_failed_ticket_stays_still_without_a_press(go: Callable[..., Floor]) -> None:
    it = go()
    coordinated(it)
    id = begun(it)
    it.reaches(id, 'working')
    floor_sessions.end(it.store, id, 'failed', 'Its machine lost its notes.', 'machine')
    for _ in range(3):  # rounds of the hand-out, as many as the clock makes
        assert handout.hand_out(it.store) == []
    assert len(on_ticket(it)) == 1  # nothing starts it but the owner's press


def test_a_press_and_a_round_at_the_same_moment_start_one_session(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The round looked at the ticket and found it free; the owner pressed Try again before the round
    started it. The ticket is taken once, under the lock: the press starts the one session, the round
    refuses that ticket and starts nothing, and nothing fails."""
    it = go()
    coordinated(it)
    id = begun(it)
    it.reaches(id, 'working')
    floor_sessions.end(it.store, id, 'failed', 'Its machine lost its notes.', 'machine')
    tickets_write.add(it.store, OWNER, 'thing', 'Other', key='T-2')  # free, and the round goes on to it
    tickets_move.move(it.store, OWNER, 'thing', 'T-2', tickets.get(it.store, 'thing', 'T-1')['state'])
    real = board._why_nobody
    pressed: list[Row] = []

    def free_then_a_press(here: scene.Scene, ticket: Row) -> Any:
        if ticket['key'] == 'T-1' and not pressed:
            pressed.append(
                floor_sessions.retry(it.store, OWNER, id)
            )  # the press lands between look and start
            return scene.Reason(rules.FREE, 'Free to start.')  # what the round saw a moment before
        return real(here, ticket)

    monkeypatch.setattr(floor_handout, '_why_nobody', free_then_a_press)
    assert handout.hand_out(it.store) == ['thing/T-2']  # the round starts nothing on T-1, and goes on to T-2
    assert len(pressed) == 1
    assert len(on_ticket(it)) == 2  # the failed one and the press's one: never a third
    assert shared.session(it.store, pressed[0]['id'])['state'] != 'failed'
