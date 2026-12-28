"""Faults an audit of the flow found: a result counts once, in the state and on the commit it was made for; a
landing that is not confirmed yet is still open; a new project has phases; a command that cannot run is handed
to somebody; and a reviewer is told what its flow really asks. Each test fails without its repair."""

import pytest
from conftest import orchestrator
from test_phase_steps import (
    AGENT,
    BOX,
    COMMAND,
    SHED,
    STATES,
    _command_jobs,
    _finish,
    _flow,
    _hand_in,
    _head,
    _machine,
    _progress,
    _run_check,
    _state,
    _take,
    _ticket,
)

from kairos import projects, tickets, tickets_write
from kairos.floor import commands, phases, results, sessions, shared
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import words as floor_words
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who

LANDING = {**COMMAND, 'to': 'main', 'one_at_a_time': True}
LANDS = {'checking': {'steps': [LANDING], 'back': 'building'}}
REVIEWED = {
    'building': {'steps': [AGENT], 'back': 'building'},
    'checking': {'steps': [AGENT], 'back': 'building'},
}


def _reviewed(store: Store) -> None:
    """A flow of a builder and then a reviewer, with T-1 at the builder."""
    _machine(store, 'box', BOX)
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES,
            'coordinator': True,
            'phases': REVIEWED,
            'workers': {'building': 'builder', 'checking': 'reviewer'},
        },
    )
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')


def _session(store: Store) -> Row:
    (one,) = store.all('SELECT * FROM sessions')
    return one


def _wake(store: Store) -> Row:
    one = _session(store)
    floor_orchestrator.say(store, OWNER, one['id'], 'Which file did you change?')
    return one


def _as(store: Store, id: str) -> Who:
    return Who('agent', shared.session(store, id)['name'], 'thing', id)


# A result counts once, where it was made.


def test_a_builder_that_answers_a_question_does_not_pass_the_review(store: Store, project: str) -> None:
    _reviewed(store)
    _hand_in(store, 'T-1', 'success', 'Built.')
    assert _state(store, 'T-1') == 'checking'
    sessions.end(store, _wake(store)['id'], 'ended')
    assert _state(store, 'T-1') == 'checking'  # nobody reviewed it


def test_a_reviewer_that_answers_a_question_does_not_fail_the_build(store: Store, project: str) -> None:
    _reviewed(store)
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')
    _hand_in(store, 'T-1', 'failed', 'It breaks the export.')
    assert _state(store, 'T-1') == 'building'
    sessions.end(store, _wake(store)['id'], 'ended')
    assert _progress(store, 'T-1')['fails'] == {'checking': 1}


def test_a_result_does_not_count_again_when_the_ticket_is_back_in_its_state(
    store: Store, project: str
) -> None:
    _reviewed(store)
    _hand_in(store, 'T-1', 'success', 'Built.')
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='building')
    sessions.end(store, _wake(store)['id'], 'ended')
    assert _state(store, 'T-1') == 'building'


def test_a_session_that_works_again_hands_in_a_new_result_that_counts(store: Store, project: str) -> None:
    _reviewed(store)
    _hand_in(store, 'T-1', 'failed', 'The tests do not build.')
    id = _wake(store)['id']
    results.finish(store, _as(store, id), 'success', 'Repaired.')
    sessions.end(store, id, 'ended')
    assert _state(store, 'T-1') == 'checking'
    kept = tickets.full(store, OWNER, 'thing', 'T-1')['results']
    assert [one['summary'] for one in kept] == ['Repaired.', 'The tests do not build.']  # both are kept
    assert len({one['session'] for one in kept}) == 2


def test_a_builder_woken_during_the_review_does_not_pass_it_with_a_new_result(
    store: Store, project: str
) -> None:
    _reviewed(store)
    _hand_in(store, 'T-1', 'success', 'Built.')
    id = _wake(store)['id']
    results.finish(store, _as(store, id), 'success', 'Still built.')
    sessions.end(store, id, 'ended')
    assert _state(store, 'T-1') == 'checking'


def test_a_cloud_session_that_works_again_has_its_new_result_and_not_the_old_one(
    store: Store, project: str
) -> None:
    _reviewed(store)
    _head(store, 'box', 'story/T-1', 'a' * 40)  # the branch stands on the commit the session hands in
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    told = {'outcome': 'failed', 'summary': 'Not yet.', 'report': '', 'commit': 'a' * 40}
    results.hold(store, id, told)
    sessions.end(store, id, 'ended')
    assert _progress(store, 'T-1')['fails'] == {'building': 1}
    _wake(store)
    sessions.end(store, id, 'ended')  # it only answered
    assert _progress(store, 'T-1')['fails'] == {'building': 1}
    _wake(store)
    results.hold(store, id, {**told, 'outcome': 'success', 'summary': 'Repaired.'})
    sessions.end(store, id, 'ended')
    assert _state(store, 'T-1') == 'checking'


def _before_the_column(store: Store) -> Store:
    """The same database as a version from before `results.counted` left it, opened by this one."""
    store.run('ALTER TABLE results DROP COLUMN counted')
    store.close()
    return Store(store.folder)


def test_a_result_from_before_it_was_kept_whether_it_was_judged_is_not_judged_again(
    store: Store, project: str
) -> None:
    _reviewed(store)
    _hand_in(store, 'T-1', 'success', 'Built.')
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='building')  # back at its builder
    store = _before_the_column(store)
    id = _wake(store)['id']
    sessions.end(store, id, 'ended')  # it only answered
    assert _state(store, 'T-1') == 'building'
    _wake(store)
    results.finish(store, _as(store, id), 'success', 'Repaired.')
    sessions.end(store, id, 'ended')
    assert _state(store, 'T-1') == 'checking'


def test_what_a_cloud_session_held_before_the_upgrade_is_not_handed_in_again(
    store: Store, project: str
) -> None:
    _reviewed(store)
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    told = {'outcome': 'failed', 'summary': 'Not yet.', 'report': '', 'commit': 'a' * 40}
    results.hold(store, id, told)
    held = _session(store)['handed']
    sessions.end(store, id, 'ended')
    store.set('sessions', {'id': id}, handed=held)  # an earlier version left it there
    store = _before_the_column(store)
    _wake(store)
    sessions.end(store, id, 'ended')
    assert _progress(store, 'T-1')['fails'] == {'building': 1}
    assert len(tickets.full(store, OWNER, 'thing', 'T-1')['results']) == 1


# A landing that the machines have not confirmed is open.


def test_no_second_landing_starts_before_the_first_is_confirmed(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store, LANDS)
    for key in ('T-1', 'T-2'):
        _ticket(store, key, state='checking')
        _head(store, 'box', f'story/{key}', f'c-{key}')
    _run_check(store, 'success', 'c-T-1')
    phases.tick(store)
    assert len(_command_jobs(store)) == 1  # neither T-1 again, nor T-2 beside it
    one = projects.get(store, 'thing')
    spec = projects.phase_of(one['settings'], 'checking')
    assert spec is not None
    said = {
        key: phases._turn(store, one, tickets.get(store, 'thing', key), spec)[0] for key in ('T-1', 'T-2')
    }
    assert 'looked at the server' in said['T-1'] and 'T-1' in said['T-2']


# A result counts only for its commit.


@pytest.mark.parametrize('outcome', ['success', 'failed'])
@pytest.mark.parametrize('where', [{}, {'where': 'fresh', 'branch': 'main'}])
def test_a_command_that_ran_on_an_older_commit_is_void_and_runs_again(
    store: Store, project: str, outcome: str, where: dict[str, str]
) -> None:
    _machine(store, 'box', BOX)
    _flow(store, {'checking': {'steps': [{**COMMAND, **where}], 'back': 'building'}})
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    phases.tick(store)
    _head(store, 'box', 'story/T-1', 'c2')
    _finish(store, 'box', outcome, 'c1' if not where else 'm1')
    assert _state(store, 'T-1') == 'checking'
    assert _progress(store, 'T-1')['fails'] == {}
    phases.tick(store)
    assert len(_command_jobs(store)) == 2
    _finish(store, 'box', 'success', 'c2' if not where else 'm1')
    assert _state(store, 'T-1') == 'done'


def test_a_command_that_ran_on_a_commit_the_hub_has_not_seen_yet_counts(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    _run_check(store, 'success', 'c2')  # pushed just now: the machines' report of it comes later
    assert _state(store, 'T-1') == 'done'


def test_a_landing_of_an_older_commit_is_void_and_no_failure(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store, LANDS)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    _run_check(store, 'success', 'c1')
    _head(store, 'box', 'story/T-1', 'c2')
    (job,) = _command_jobs(store)
    store.set('jobs', {'id': job['id']}, finished=now() - 60)
    box = store.one("SELECT report FROM machines WHERE id = 'box'")['report']
    store.set(
        'machines', {'id': 'box'}, report={**box, 'setup': {'thing': {'fetched': now()}}}
    )  # looked since
    phases.tick(store)
    assert _state(store, 'T-1') == 'checking'
    assert len(_command_jobs(store)) == 2


# A new project has phases.


def _fresh(store: Store, settings: Row | None = None, who: Who = OWNER) -> Row:
    repo = 'https://github.com/someone/fresh.git'
    return projects.create(store, who, 'fresh', 'Fresh', 'x', repo, {'prefix': 'F', **(settings or {})})


def test_the_first_ticket_of_a_new_project_goes_from_ready_to_done(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    assert _fresh(store)['settings']['phases'] == {
        'building': {'steps': [AGENT], 'back': 'building'},
        'built': {'steps': [AGENT], 'back': 'building'},
    }
    tickets_write.add(store, OWNER, 'fresh', 'Do it', key='F-1', state='ready')
    for after in ('built', 'done'):
        id = sessions.start(store, OWNER, 'fresh', 'F-1', machine='box')['id']
        who = Who('agent', shared.session(store, id)['name'], 'fresh', id)
        results.finish(store, who, 'success', 'Good.')
        sessions.end(store, id, 'ended')
        assert tickets.get(store, 'fresh', 'F-1')['state'] == after


def test_a_session_may_add_a_project_and_its_phases_match_the_states_it_gives(
    store: Store, project: str
) -> None:
    states = [
        {'id': 'todo', 'title': 'To do', 'column': 'backlog'},
        {'id': 'coding', 'title': 'Coding', 'column': 'active'},
        {'id': 'built', 'title': 'Built', 'column': 'active'},
        {'id': 'trial', 'title': 'Trial', 'column': 'active'},
        {'id': 'done', 'title': 'Done', 'column': 'closed', 'owner': True},
    ]
    given = {'states': states, 'workers': {'coding': 'builder', 'trial': 'reviewer'}}
    made = _fresh(store, given)['settings']
    # `built` has the reviewer that every project has there; after `trial` comes a state of the owner.
    assert made['phases'] == {
        'coding': {'steps': [AGENT], 'back': 'coding'},
        'built': {'steps': [AGENT], 'back': 'coding'},
    }


def test_a_key_that_is_not_the_owners_adds_a_project_with_phases(store: Store, project: str) -> None:
    assert _fresh(store, who=Who('agent', 'a laptop'))['settings']['phases']


def test_the_phases_of_a_new_project_follow_its_workers_until_the_owner_sets_them(
    store: Store, project: str
) -> None:
    before = _fresh(store)['settings']
    nobody = {**before['workers'], 'built': ''}
    # The page sends all settings, the phases as they were too.
    after = projects.update(store, OWNER, 'fresh', settings={**before, 'workers': nobody})['settings']
    assert set(after['phases']) == {'building'}
    projects.update(store, OWNER, 'fresh', settings={'phases': {}})
    kept = projects.update(store, OWNER, 'fresh', settings={'workers': before['workers']})['settings']
    assert kept['phases'] == {}


def test_a_project_on_its_old_rules_gets_no_phases(store: Store, project: str) -> None:
    store.set('projects', {'id': 'thing'}, flow='old')
    projects.update(store, OWNER, 'thing', settings={'workers': {'building': '', 'built': ''}})
    after = projects.update(store, OWNER, 'thing', settings={'workers': {'building': 'builder'}})
    assert after['settings']['phases'] == {}


# A command that cannot run, and a check that failed by chance.


def _cannot_run(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    """T-1's check could not run four times."""
    monkeypatch.setattr(phases, 'PAUSES', (0, 0, 0))
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    for _ in range(4):
        phases.tick(store)
        _finish(store, 'box', 'could not run', '', 'No disk.')
    phases.tick(store)


def test_a_command_that_could_not_run_four_times_is_handed_to_the_orchestrator(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cannot_run(store, monkeypatch)
    phases.tick(store)
    told = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'trouble'")
    assert len(told) == 1 and 'could not run' in told[0]['text'] and 'No disk.' in told[0]['text']
    assert _progress(store, 'T-1')['stuck'] == 'checking' and _progress(store, 'T-1')['fails'] == {}
    floor_orchestrator.choose_after_failure(store, orchestrator(store), 'thing', 'T-1', 'again', 'Disk free.')
    _run_check(store, 'success', 'c1')  # the count of before the choice no longer holds it
    assert _state(store, 'T-1') == 'done'


def test_the_owner_is_asked_when_nobody_chooses_for_a_command_that_cannot_run(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cannot_run(store, monkeypatch)
    monkeypatch.setattr(phases, 'CHOOSE_FOR', 0.0)
    phases.ask_if_unchosen(store)
    phases.ask_if_unchosen(store)
    (ask,) = store.all("SELECT question FROM asks WHERE ticket = 'T-1'")
    assert 'could not run' in ask['question']


def test_a_builder_that_changes_nothing_has_the_same_commit_judged_again_and_failures_still_count(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    grace = phases.GRACE
    for failed in (1, 2):
        monkeypatch.setattr(phases, 'GRACE', 0.0)
        _run_check(store, 'failed', 'c1')
        _hand_in(store, 'T-1', 'success', 'The check failed by chance: nothing to change.')
        assert _state(store, 'T-1') == 'checking'
        monkeypatch.setattr(phases, 'GRACE', grace)
        phases.tick(store)
        assert len(_command_jobs(store)) == failed  # a commit it pushed just now may not be seen yet
    monkeypatch.setattr(phases, 'GRACE', 0.0)
    _run_check(store, 'failed', 'c1')
    assert _progress(store, 'T-1')['stuck'] == 'checking'


# A machine that is removed.


def test_a_removed_machine_gives_up_its_commands_and_the_next_ticket_has_its_turn(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _flow(store, LANDS)
    for key in ('T-1', 'T-2'):
        _ticket(store, key, state='checking')
        _head(store, 'box', f'story/{key}', f'c-{key}')
    phases.tick(store)
    _take(store, 'box')
    sessions.leave(store, 'box')  # no key of it is left
    store.set('machines', {'id': 'box'}, seen=0)
    _machine(store, 'shed', SHED)
    phases.tick(store)
    first, second = _command_jobs(store)
    assert first['state'] == 'failed' and first['payload']['result']['outcome'] == 'could not run'
    assert second['machine'] == 'shed' and second['payload']['ticket'] == 'T-2'


# The phases and the schedule each judge their own commands.


def _line_waits(store: Store, project: str) -> str:
    """A command of the schedule that moved a branch, and waits for the machines to see it."""
    result = {'outcome': 'success', 'sentence': 'x', 'output': '', 'commit': 'zz'}
    payload = {'project': project, 'line': 'l1', 'to': 'main', 'verdict': 'pending', 'result': result}
    store.add(
        'jobs', id='line', machine='box', kind='command', session='', state='done', created=now(),
        finished=now(), payload=payload,
    )  # fmt: skip
    return 'line'


def test_a_command_of_the_schedule_that_waits_does_not_stop_the_phases(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    line = _line_waits(store, project)
    phases.tick(store)
    assert [job['id'] == line for job in _command_jobs(store)] == [True, False]


def test_a_command_of_a_phase_that_waits_is_not_judged_by_the_schedule(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store, LANDS)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    _run_check(store, 'success', 'c1')
    _head(store, 'box', 'main', 'c1')
    commands.settle_moves(store)
    assert _command_jobs(store)[0]['payload']['verdict'] == 'pending'


# What a reviewer is told.


def _opening(store: Store, land: str = 'make land') -> str:
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')
    settings = projects.update(store, OWNER, 'thing', settings={'land': land})['settings']
    return floor_words._ticket_prompt(store, tickets.get(store, 'thing', 'T-1'), settings, '', 'reviewer')


def test_a_reviewer_on_steps_ends_with_finish_and_neither_lands_nor_moves(store: Store, project: str) -> None:
    _reviewed(store)
    text = _opening(store)
    assert '`finish`' in text and '`success`' in text and '`failed`' in text
    assert 'Landed:' not in text and 'move the ticket to' not in text and 'move it to' not in text
    assert 'does not land the branch and does not move the ticket' in text


def test_a_reviewer_is_not_told_how_work_lands_where_a_command_lands_it(store: Store, project: str) -> None:
    _reviewed(store)
    assert 'make land' in _opening(store)
    states = [*STATES[:4], {'id': 'landing', 'title': 'Landing', 'column': 'active'}, *STATES[4:]]
    phases_ = {**REVIEWED, 'landing': {'steps': [LANDING], 'back': 'building'}}
    projects.update(store, OWNER, 'thing', settings={'states': states, 'phases': phases_})
    assert 'make land' not in _opening(store)


def test_a_reviewer_on_the_old_rules_still_lands_and_moves(store: Store, project: str) -> None:
    _reviewed(store)
    store.set('projects', {'id': 'thing'}, flow='old')
    text = _opening(store)
    assert 'Landed:' in text and 'make land' in text and '`finish`' not in text
