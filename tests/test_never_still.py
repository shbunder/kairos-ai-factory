"""A project never stands still without anybody hearing it: a ticket that only the orchestrator or the owner
starts again wakes it, a session that could not run does not count as the ticket's last session (Kairos
tries it again, up to a limit; see test_retries.py), a built ticket whose work is on main is put before the
orchestrator, and an open project that stands says why on its page."""

from typing import Any

import pytest
from test_hands_out import add, box, on, rounds, sessions, told, why, working_session

from kairos import tickets, tickets_move
from kairos.floor import board as floor_board
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import rules
from kairos.floor import sessions as floor_sessions
from kairos.store import Store, new_id, now
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}


def kinds(store: Store, kind: str) -> list[Any]:
    return store.all('SELECT * FROM activity WHERE project = ? AND kind = ? ORDER BY id', 'thing', kind)


def reviewer_on_built(store: Store) -> str:
    """T-1 built by its builder, which is over: a reviewer is next on it."""
    id, _ = working_session(store)
    tickets_move.by_phase(store, 'thing', 'T-1', 'building', 'built', 'It works')  # Kairos moves it
    floor_sessions.end(store, id, 'ended')
    assert rounds(store, 1) == ['thing/T-1']
    return tickets.get(store, 'thing', 'T-1')['session']


def refuse_before_speech(store: Store, id: str) -> None:
    """The machine lost the start: it failed, and said nothing. A cause that passes by itself."""
    floor_sessions.end(
        store, id, 'failed', 'The machine lost its notes before the agent spoke', reason='machine'
    )


def backdate(store: Store, id: str) -> None:
    """As if it ended long enough ago for Kairos to try again."""
    store.run('UPDATE sessions SET updated = ? WHERE id = ?', now() - 10 * 86400.0, id)


def breaks_off_twice(store: Store) -> None:
    """The builder of T-1 ends without a result, and so does the one Kairos starts after it."""
    for _ in range(2):
        id, _ = working_session(store)
        floor_sessions.end(store, id, 'ended')
        backdate(store, id)


def test_a_ticket_only_the_orchestrator_starts_again_is_named_and_wakes_it(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    breaks_off_twice(store)
    assert floor_orchestrator.wake(store) == ['thing']  # the news of that end was told once
    orchestrator = floor_orchestrator.orchestrator(store, 'thing')
    floor_sessions.heard(store, 'box', orchestrator['id'], {'state': 'idle'})
    monkeypatch.setattr(floor_orchestrator, 'QUIET', 0.0)
    assert floor_orchestrator.wake(store) == []  # nothing new since: the round said nothing needed it

    floor_board.tell_stuck(store)  # the reason stands, and nobody was named for it
    floor_board.tell_stuck(store)
    (said,) = kinds(store, 'stuck')
    assert said['ticket'] == 'T-1' and 'could not run 2 times' in said['text']
    assert floor_orchestrator.wake(store) == ['thing']  # named in the round, and it is woken


def test_the_reason_coming_back_is_named_again(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    breaks_off_twice(store)
    floor_board.tell_stuck(store)
    assert len(kinds(store, 'stuck')) == 1
    floor_sessions.start(store, OWNER, 'thing', 'T-1')  # the owner starts it: the reason is gone
    floor_board.tell_stuck(store)
    assert not store.one("SELECT 1 FROM marks WHERE name = 'stuck:T-1'")
    floor_sessions.end(store, tickets.get(store, 'thing', 'T-1')['session'], 'ended')
    floor_board.tell_stuck(store)
    assert len(kinds(store, 'stuck')) == 2


def test_a_start_refused_before_the_agent_spoke_is_tried_again_once_its_cause_is_gone(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    reviewer = reviewer_on_built(store)
    refuse_before_speech(store, reviewer)
    assert rounds(store, 1) == []  # after a pause, not at once
    backdate(store, reviewer)
    assert rounds(store, 1) == ['thing/T-1'] and sessions(store)[-1] == ('T-1', 'reviewer')


def test_such_starts_are_tried_only_up_to_a_limit(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    refuse_before_speech(store, reviewer_on_built(store))
    for _ in range(rules.RETRIES):
        backdate(store, newest_session(store))
        assert rounds(store, 1) == ['thing/T-1']
        refuse_before_speech(store, newest_session(store))
    backdate(store, newest_session(store))
    assert rounds(store, 2) == []  # the limit is reached: a person starts it
    assert why(store, 'T-1')['rule'] == 'left'


def newest_session(store: Store) -> str:
    return store.one('SELECT id FROM sessions WHERE ticket = ? ORDER BY started DESC, rowid DESC', 'T-1')[
        'id'
    ]


def test_a_failure_after_the_agent_spoke_is_followed_by_one_more_only(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    reviewer_on_built(store)
    for starts in (['thing/T-1'], []):
        reviewer = newest_session(store)
        store.set('sessions', {'id': reviewer}, said='I read the branch and it does not build')
        floor_sessions.end(store, reviewer, 'failed', 'It stopped', reason='other')
        backdate(store, reviewer)
        assert rounds(store, 1) == starts
    assert rounds(store, 2) == []
    assert why(store, 'T-1')['rule'] == 'left'


def sees_main(store: Store, project: str, ahead: int) -> None:
    """What the machine of the box sees of the branch of T-1: `ahead` commits not on main."""
    one = {
        'name': 'story/T-1',
        'at': 1,
        'ahead': ahead,
        'behind': 0,
        'files': [],
        'remote': True,
        'dirty': False,
    }
    told_now = {**BOX, 'setup': {project: {}}, 'branches': {project: [one]}}
    floor_sessions.report(store, 'box', told_now)


def test_a_built_ticket_whose_work_is_on_main_is_put_before_the_orchestrator(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    id, _ = working_session(store)
    tickets_move.by_phase(store, project, 'T-1', 'building', 'built', 'It works')
    floor_sessions.end(store, id, 'ended')
    sees_main(store, project, ahead=1)
    floor_board.tell_stuck(store)
    assert kinds(store, 'on_main') == []  # not on main yet: nothing to close

    sees_main(store, project, ahead=0)
    floor_board.tell_stuck(store)
    floor_board.tell_stuck(store)
    (said,) = kinds(store, 'on_main')
    assert said['ticket'] == 'T-1'
    assert floor_orchestrator.wake(store) == [project]  # news that wakes it, as the other news does


def test_a_built_ticket_with_a_session_at_work_is_not_put_to_close(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    id, _ = working_session(store)
    tickets_move.by_phase(store, project, 'T-1', 'building', 'built', 'It works')
    floor_sessions.end(store, id, 'ended')
    assert rounds(store, 1) == ['thing/T-1']  # the reviewer is at work on it
    sees_main(store, project, ahead=0)
    floor_board.tell_stuck(store)
    assert kinds(store, 'on_main') == []


def project_idle(store: Store, project: str) -> list[str]:
    return [row['text'] for row in kinds(store, 'idle')]


def test_an_open_project_that_stands_says_why_on_its_page(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')  # ready, and the owner starts work by hand here
    floor_board.tell_idle(store)
    floor_board.tell_idle(store)  # and not again for the same reason
    (text,) = project_idle(store, project)
    assert 'T-1' in text and 'the owner starts it' in text and 'Nothing is at work' in text


def test_nothing_is_said_while_something_is_at_work_or_asked_of_the_owner(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    floor_board.tell_idle(store)
    assert len(project_idle(store, project)) == 1
    floor_sessions.start(store, OWNER, project, 'T-1')  # now it is worked on
    floor_board.tell_idle(store)
    assert store.one("SELECT 1 FROM marks WHERE name LIKE 'idle:%'") is None  # the mark goes with the line
    floor_sessions.end(store, tickets.get(store, project, 'T-1')['session'], 'ended')
    store.add(
        'asks', id=new_id(), project=project, kind='question', question='Which way?', by='Kairos', at=now()
    )
    floor_board.tell_idle(store)
    assert len(project_idle(store, project)) == 1  # the question is for the owner: no line while it stands
    assert store.one("SELECT 1 FROM marks WHERE name LIKE 'idle:%'") is None


def test_a_project_with_no_open_ticket_says_nothing(store: Store, project: str) -> None:
    add(store, 'I-1', state='idea')
    floor_board.tell_idle(store)
    assert project_idle(store, project) == []
    assert told(store) == []  # and the orchestrator is not woken by it
