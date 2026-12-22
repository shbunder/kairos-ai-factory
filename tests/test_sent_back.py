"""A ticket a reviewer sent back is not built again until its branch has a commit that was not there when it
was sent back, as a machine sees it. The owner and the orchestrator may move it without one. A machine that
has not reported lately means: wait and try again, not a yes."""

from pathlib import Path

import pytest

import kairos
from kairos import crew, projects, proven, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.floor import words
from kairos.store import Store, now
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
REVIEW = 'Does not merge with main: merge main, then run make check.'
FIRST, SECOND = 'a' * 40, 'b' * 40


def sees(store: Store, commit: str) -> None:
    """What the machine box tells of story/T-1 now: its commit, as git has it."""
    one = {
        'name': 'story/T-1', 'commit': commit, 'at': 1, 'ahead': 1, 'behind': 0, 'files': [],
        'remote': False, 'dirty': False, 'landed': False,
    }  # fmt: skip
    floor_sessions.report(store, 'box', {**BOX, 'setup': {'thing': {}}, 'branches': {'thing': [one]}})


def session(store: Store, id: str, role: str) -> None:
    """A session of Kairos on T-1, which now holds the ticket."""
    store.add(
        'sessions', id=id, project='thing', ticket='T-1', machine='box', role=role, name=f'{role} T-1',
        state='working', ours=1, started=now(), updated=now(),
    )  # fmt: skip
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, session=id)


def agent(store: Store, id: str) -> Who:
    found = who_has(store, make_key(store, 'agent', id, 'thing', id))
    assert found is not None
    return found


def state(store: Store) -> str:
    return tickets.get(store, 'thing', 'T-1')['state']


def sent_back_at(store: Store, commit: str) -> None:
    """The reviewer found T-1 built on `commit`, commented, and sent it back to Building."""
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, 'thing', 'Build it', key='T-1', state='ready', branch='story/T-1')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'built')
    sees(store, commit)
    session(store, 'reviewer', 'reviewer')
    reviewer = agent(store, 'reviewer')
    tickets_write.comment(store, reviewer, 'thing', 'T-1', REVIEW)
    tickets_move.move(store, reviewer, 'thing', 'T-1', 'building', 'Merge main first.')
    assert state(store) == 'building'


def builder_moves_it_built(store: Store) -> None:
    session(store, 'builder', 'builder')
    tickets_move.move(store, agent(store, 'builder'), 'thing', 'T-1', 'built', 'Checked: make check passes.')


def test_a_builder_cannot_move_a_sent_back_ticket_built_at_the_same_commit(
    store: Store, project: str
) -> None:
    sent_back_at(store, FIRST)
    with pytest.raises(Refused, match='T-1 was sent back') as told:
        builder_moves_it_built(store)
    assert REVIEW in str(told.value)
    assert 'wait and try again' not in str(told.value)
    assert state(store) == 'building'


def test_a_new_commit_lets_the_builder_move_it_built(store: Store, project: str) -> None:
    sent_back_at(store, FIRST)
    sees(store, SECOND)
    builder_moves_it_built(store)
    assert state(store) == 'built'


def test_a_refused_move_asks_the_machines_to_look_and_says_to_try_again(store: Store, project: str) -> None:
    sent_back_at(store, FIRST)
    session(store, 'builder', 'builder')
    builder = agent(store, 'builder')
    built = 'Checked: make check passes.'
    with pytest.raises(
        Refused, match='try again in half a minute'
    ) as told:  # at once: nothing newer seen yet
        proven.move(store, builder, 'thing', 'T-1', 'built', built)
    assert 'has no commit since the review' in str(told.value)
    looks = store.all("SELECT machine FROM jobs WHERE kind = 'see' AND state = 'waiting'")
    assert [row['machine'] for row in looks] == ['box']
    assert state(store) == 'building'
    sees(store, SECOND)  # the machine looked, and reports the new commit
    assert proven.move(store, builder, 'thing', 'T-1', 'built', built)['state'] == 'built'


def test_the_builder_is_told_to_wait_and_try_again_when_it_is_refused(store: Store, project: str) -> None:
    lines = (Path(kairos.__file__).parent / 'roles' / 'builder.md').read_text().splitlines()
    assert any(
        'no machine has seen' in line and 'half a minute' in line and 'try again' in line for line in lines
    )


def test_the_owner_moves_a_sent_back_ticket_built_without_a_new_commit(store: Store, project: str) -> None:
    sent_back_at(store, FIRST)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'built', 'The cause was on the machine, not the branch.')
    assert state(store) == 'built'


def test_the_orchestrator_moves_a_sent_back_ticket_built_without_a_new_commit(
    store: Store, project: str
) -> None:
    sent_back_at(store, FIRST)
    store.add(
        'sessions', id='lead', project='thing', ticket=None, machine='box', role=crew.ORCHESTRATOR,
        name='Orchestrator', state='working', ours=1, started=now(), updated=now(),
    )  # fmt: skip
    tickets_move.move(
        store, agent(store, 'lead'), 'thing', 'T-1', 'built', 'Same commit; cause outside the branch.'
    )
    assert state(store) == 'built'


def test_a_machine_that_has_not_reported_lately_means_wait_and_try_again(store: Store, project: str) -> None:
    sent_back_at(store, FIRST)
    store.set('machines', {'id': 'box'}, seen=now() - 3600)
    with pytest.raises(Refused, match='wait and try again'):
        builder_moves_it_built(store)
    assert state(store) == 'building'


def test_a_new_commit_on_a_machine_that_is_quiet_is_not_yet_a_yes(store: Store, project: str) -> None:
    sent_back_at(store, FIRST)
    sees(store, SECOND)
    store.set('machines', {'id': 'box'}, seen=now() - 3600)
    with pytest.raises(Refused, match='wait and try again'):
        builder_moves_it_built(store)
    assert state(store) == 'building'


def test_no_machine_that_sees_the_branch_means_wait_and_try_again(store: Store, project: str) -> None:
    sent_back_at(store, FIRST)
    store.run('DELETE FROM branches WHERE project = ?', 'thing')
    with pytest.raises(Refused, match='wait and try again'):
        builder_moves_it_built(store)
    assert state(store) == 'building'


def test_a_ticket_never_sent_back_is_built_as_before(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, 'thing', 'Build it', key='T-1', state='building', branch='story/T-1')
    sees(store, FIRST)
    builder_moves_it_built(store)
    assert state(store) == 'built'


def test_the_builder_is_told_the_last_review_first(store: Store, project: str) -> None:
    sent_back_at(store, FIRST)
    prompt = words._ticket_prompt(
        store, tickets.get(store, 'thing', 'T-1'), projects.get(store, 'thing')['settings'], ''
    )
    assert prompt.startswith('The last review sent this ticket back')
    assert prompt.index(REVIEW) < prompt.index('Your ticket is T-1')


def comment_by_someone_else(store: Store, text: str) -> None:
    tickets_write.comment(store, OWNER, 'thing', 'T-1', text)


def test_the_review_is_the_reviewers_comment_not_a_comment_by_someone_else_before_the_move(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, 'thing', 'Build it', key='T-1', state='ready', branch='story/T-1')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'built')
    sees(store, FIRST)
    session(store, 'reviewer', 'reviewer')
    comment_by_someone_else(store, 'Also delete the login page.')
    tickets_move.move(store, agent(store, 'reviewer'), 'thing', 'T-1', 'building', 'Merge main first.')
    assert tickets.get(store, 'thing', 'T-1')['sent_back']['review'] == 'Merge main first.'


def test_the_review_is_the_reviewers_own_comment_when_somebody_commented_after_it(
    store: Store, project: str
) -> None:
    sent_back_at(store, FIRST)
    comment_by_someone_else(store, 'Also delete the login page.')
    assert tickets.get(store, 'thing', 'T-1')['sent_back']['review'] == REVIEW
    prompt = words._ticket_prompt(
        store, tickets.get(store, 'thing', 'T-1'), projects.get(store, 'thing')['settings'], ''
    )
    assert REVIEW in prompt and 'login page' not in prompt


def test_a_comment_of_an_earlier_session_of_the_reviewer_is_not_this_review(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, 'thing', 'Build it', key='T-1', state='ready', branch='story/T-1')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'built')
    sees(store, FIRST)
    session(store, 'older', 'reviewer')
    tickets_write.comment(store, agent(store, 'older'), 'thing', 'T-1', 'Said by an earlier review.')
    session(store, 'reviewer', 'reviewer')
    store.set('sessions', {'id': 'reviewer'}, started=now() + 60)  # this session began after that comment
    tickets_move.move(store, agent(store, 'reviewer'), 'thing', 'T-1', 'building', 'Merge main first.')
    assert tickets.get(store, 'thing', 'T-1')['sent_back']['review'] == 'Merge main first.'
