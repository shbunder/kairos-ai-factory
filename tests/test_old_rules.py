"""A project on its old rules (flow 'old') keeps its agents' own moves until its change-over (KAI-337).
The refusal of an agent's move holds only on phases of steps: before the change-over an agent moves its
ticket, after it the same agent is refused, and after undo it is allowed again. Each rule breaks one of these
tests when it is removed.

An agent that moves its ticket is also held by the rule for a ticket a review sent back (KAI-269, KAI-311): it
goes to Built again only once a machine sees a commit of its branch that was not there at the review.
"""

import pytest
from test_changeover import PROJECT, _old, _switch
from test_phase_steps import BOX, SHED, _head, _machine, _ticket

from kairos import changeover, crew, projects, proven, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.floor import words as floor_words
from kairos.store import Store, now
from kairos.who import OWNER, Who, make_key, who_has

REFUSED = 'An agent does not move it'
REVIEW = 'The test is missing.'
NO_COMMIT = 'T-1 was sent back, and story/T-1 has no commit since the review'
WAIT = 'Please wait and try again'


def _worker(store: Store, key: str) -> Who:
    """The session Kairos started on the ticket, as the key it signs in with says."""
    id = floor_sessions.start(store, OWNER, PROJECT, key, machine='box')['id']
    who = who_has(store, make_key(store, 'agent', 'a session', PROJECT, id))
    assert who is not None
    return who


def _on_main(store: Store, key: str) -> None:
    """The machine sees the ticket's branch with no commit ahead of main: its work is on main."""
    store.put(
        'branches',
        ('project', 'machine', 'name'),
        project=PROJECT,
        machine='box',
        name=f'story/{key}',
        data={'commit': 'c1', 'at': 1, 'ahead': 0},
        seen=now(),
    )


def _state(store: Store, key: str) -> str:
    return tickets.get(store, PROJECT, key)['state']


def test_on_old_rules_a_builder_moves_its_ticket_to_built(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='building')
    builder = _worker(store, 'T-1')
    moved = tickets_move.move(store, builder, PROJECT, 'T-1', 'built', 'Checked.')
    assert moved['state'] == 'built'


def test_on_old_rules_a_reviewer_moves_its_ticket_to_done_with_its_branch_on_main(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='built')
    _on_main(store, 'T-1')
    reviewer = _worker(store, 'T-1')
    moved = tickets_move.move(store, reviewer, PROJECT, 'T-1', 'done', 'Checked on main.')
    assert moved['state'] == 'done'


def test_on_steps_an_agent_move_is_refused(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _ticket(store, 'T-1', state='building')
    assert projects.get(store, project)['flow'] == projects.STEPS_FLOW
    builder = _worker(store, 'T-1')
    with pytest.raises(Refused, match=REFUSED):
        tickets_move.move(store, builder, project, 'T-1', 'built', 'Checked.')
    assert _state(store, 'T-1') == 'building'


def test_the_agent_move_follows_the_flow_across_a_change_over_and_its_undo(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _old(store)
    _ticket(store, 'T-1', state='building')
    _ticket(store, 'T-2', state='building')
    first = _worker(store, 'T-1')
    assert tickets_move.move(store, first, PROJECT, 'T-1', 'built', 'Checked.')['state'] == 'built'

    second = _worker(store, 'T-2')  # open at the change-over: it keeps the old rules until it ends
    _switch(store)
    assert projects.get(store, PROJECT)['flow'] == projects.STEPS_FLOW
    moved = tickets_move.move(store, second, PROJECT, 'T-2', 'built', 'Checked.')
    assert moved['state'] == 'built'

    _ticket(store, 'T-3', state='building')  # opened after the switch: on steps, so refused
    fresh = _worker(store, 'T-3')
    with pytest.raises(Refused, match=REFUSED):
        tickets_move.move(store, fresh, PROJECT, 'T-3', 'built', 'Checked.')
    assert _state(store, 'T-3') == 'building'

    changeover.undo(store, OWNER, PROJECT)
    assert projects.get(store, PROJECT)['flow'] == projects.OLD_FLOW
    _ticket(store, 'T-4', state='building')
    again = _worker(store, 'T-4')
    assert tickets_move.move(store, again, PROJECT, 'T-4', 'built', 'Checked.')['state'] == 'built'


def test_must_land_holds_only_on_old_rules(store: Store, project: str) -> None:
    _old(store)
    assert projects.must_land(projects.get(store, PROJECT)['settings'])
    _switch(store)
    assert not projects.must_land(projects.get(store, PROJECT)['settings'])
    changeover.undo(store, OWNER, PROJECT)
    assert projects.must_land(projects.get(store, PROJECT)['settings'])


def test_a_session_on_old_rules_is_told_to_move_its_ticket(store: Store, project: str) -> None:
    _old(store)
    old = floor_words.role_text(store, PROJECT, 'builder')
    assert 'Move the ticket to the state that comes after building' in old
    assert 'Kairos moves' not in old
    _switch(store)
    steps = floor_words.role_text(store, PROJECT, 'builder')
    assert 'the ticket goes on when the steps of its phase succeed' in steps
    assert 'Move the ticket to the state' not in steps


@pytest.mark.parametrize('role', ['orchestrator', 'challenger'])
def test_a_role_with_one_text_for_both_flows_is_there_on_old_rules(
    store: Store, project: str, role: str
) -> None:
    _old(store)
    old = floor_words.role_text(store, PROJECT, role)
    _switch(store)
    assert old and old == floor_words.role_text(store, PROJECT, role)


def test_a_role_nobody_wrote_is_refused_on_old_rules(store: Store, project: str) -> None:
    _old(store)
    with pytest.raises(Refused, match='There is no role gardener'):
        floor_words.role_text(store, PROJECT, 'gardener')


def _sent_back(store: Store) -> None:
    """T-1 was built at commit c1 as every machine sees it, and the reviewer's session sent it back."""
    _old(store)
    _ticket(store, 'T-1', state='built')
    for machine in store.all('SELECT id FROM machines'):
        _head(store, machine['id'], 'story/T-1', 'c1')
    reviewer = _worker(store, 'T-1')
    tickets_write.comment(store, reviewer, PROJECT, 'T-1', REVIEW)
    tickets_move.move(store, reviewer, PROJECT, 'T-1', 'building', 'Sent back.')
    assert reviewer.session is not None
    floor_sessions.end(store, reviewer.session, 'ended')
    assert tickets.get(store, PROJECT, 'T-1')['sent_back'] == {'commits': ['c1'], 'review': REVIEW}


def _quiet(store: Store, machine: str) -> None:
    """The machine reported last just too long ago to count as lately."""
    store.set('machines', {'id': machine}, seen=now() - tickets.LATELY - 1)


def _built(store: Store, who: Who) -> str:
    return tickets_move.move(store, who, PROJECT, 'T-1', 'built', 'Checked.')['state']


def _is_held(store: Store, who: Who, says: str) -> None:
    with pytest.raises(tickets_move.NotSeen, match=says):
        _built(store, who)
    assert _state(store, 'T-1') == 'building'


def test_a_sent_back_ticket_is_not_built_again_at_the_same_commit(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _sent_back(store)
    builder = _worker(store, 'T-1')
    _is_held(store, builder, f'{NO_COMMIT}.* The review asked: {REVIEW}')


def test_a_commit_that_was_not_there_at_the_review_lets_it_go_on(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _machine(store, 'shed', SHED)
    _sent_back(store)
    builder = _worker(store, 'T-1')
    _quiet(store, 'shed')  # one machine that saw it lately is enough
    _head(store, 'box', 'story/T-1', 'c2')
    assert _built(store, builder) == 'built'
    assert tickets.get(store, PROJECT, 'T-1')['sent_back'] == {}


@pytest.mark.parametrize('quiet', [['box', 'shed'], ['shed']])
def test_a_machine_that_was_quiet_may_have_a_commit_so_the_answer_is_to_wait(
    store: Store, project: str, quiet: list[str]
) -> None:
    _machine(store, 'box', BOX)
    _machine(store, 'shed', SHED)
    _sent_back(store)
    builder = _worker(store, 'T-1')
    _head(store, 'shed', 'story/T-1', 'c2')  # what a quiet machine told before is not yet a yes
    for machine in quiet:
        _quiet(store, machine)
    _is_held(store, builder, WAIT)


def test_a_branch_no_machine_reports_means_wait(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _sent_back(store)
    builder = _worker(store, 'T-1')
    store.run('DELETE FROM branches WHERE project = ?', PROJECT)
    _is_held(store, builder, WAIT)


@pytest.mark.parametrize('by', ['owner', 'orchestrator'])
def test_the_owner_and_the_orchestrator_move_a_sent_back_ticket_without_a_commit(
    store: Store, project: str, by: str
) -> None:
    _machine(store, 'box', BOX)
    _sent_back(store)
    who = OWNER
    if by == 'orchestrator':
        store.add(
            'sessions', id='lead', project=PROJECT, ticket=None, machine='box', role=crew.ORCHESTRATOR,
            name='Orchestrator', state='working', ours=1, started=now(), updated=now(),
        )  # fmt: skip
        lead = who_has(store, make_key(store, 'agent', 'lead', PROJECT, 'lead'))
        assert lead is not None
        who = lead
    assert _built(store, who) == 'built'


@pytest.mark.parametrize(
    ('setup', 'says', 'asked'),
    [
        ({PROJECT: {}}, 'were asked to look again: .* try again in half a minute', ['box']),
        ({}, 'No machine that is on works with this repository', []),
    ],
)
def test_the_refusal_says_whether_machines_look_again_and_writes_nothing_on_the_ticket(
    store: Store, project: str, setup: dict[str, object], says: str, asked: list[str]
) -> None:
    _machine(store, 'box', {**BOX, 'setup': setup})
    _sent_back(store)
    builder = _worker(store, 'T-1')
    ticket = tickets.get(store, PROJECT, 'T-1')
    activity = store.all('SELECT * FROM activity')
    with pytest.raises(Refused, match=f'{NO_COMMIT}.*{says}'):
        proven.move(store, builder, PROJECT, 'T-1', 'built', 'Checked.')
    assert tickets.get(store, PROJECT, 'T-1') == ticket
    assert store.all('SELECT * FROM activity') == activity
    looks = store.all("SELECT machine FROM jobs WHERE kind = 'see' AND state = 'waiting'")
    assert [row['machine'] for row in looks] == asked


def test_a_session_open_at_the_change_over_is_held_by_the_same_rule(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _sent_back(store)
    builder = _worker(store, 'T-1')
    _switch(store)
    assert projects.get(store, PROJECT)['flow'] == projects.STEPS_FLOW
    _is_held(store, builder, NO_COMMIT)
    _head(store, 'box', 'story/T-1', 'c2')
    assert _built(store, builder) == 'built'
