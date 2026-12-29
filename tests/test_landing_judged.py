"""A landing is judged on what a machine saw of the server after its command ended (KAI-382).

Seen on a landing: `make land` said it put the work on main, and 90 seconds later it was judged failed, as no
machine had fetched from the server since. A machine fetches only every few minutes. Each test fails without
the repair."""

from collections.abc import Callable
from pathlib import Path

import pytest
import test_phase_steps as steps
from conftest import Floor, git, until
from test_phase_steps import _progress
from test_phases import (
    ALLOWS,
    BOX,
    LANDING,
    PROTOCOL,
    SHED,
    _answers,
    _command_jobs,
    _flow,
    _machine,
    _state,
    _take,
    _ticket,
)

from kairos import projects, tickets
from kairos.floor import commands, jobs, looks, phases, results, sessions, shared
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who

C1 = 'c1' + '0' * 38
SUCCESS = {'outcome': 'success', 'sentence': 'The command exited with code 0.', 'output': '', 'commit': 'm1'}


def _sees(store: Store, machine: str, ahead: int) -> None:
    """The machine's report of story/T-1: `ahead` commits of it not on main, as it last looked."""
    one = {'commit': 'c1', 'at': 1, 'ahead': ahead, 'landed': not ahead, 'behind': 0, 'files': []}
    branch = {'name': 'story/T-1', **one, 'remote': True, 'pushed': True, 'dirty': False}
    fields = SHED if machine == 'shed' else BOX
    told = {**fields, 'setup': {'thing': {'fetch': '', 'push': ''}}, 'branches': {'thing': [branch]}}
    sessions.report(store, machine, {**told, 'repos': ALLOWS, 'protocol': PROTOCOL})


def _asked(store: Store) -> list[str]:
    """The machines that still have to answer whether a landing is on the server."""
    rows = store.all("SELECT machine FROM jobs WHERE kind = 'see' AND state = 'waiting' ORDER BY machine")
    return [row['machine'] for row in rows]


def _pushed(repo: Path, work: Path) -> str:
    """story/T-1 on the server, one commit ahead of main: that commit."""
    git(work.parent, 'clone', '-q', str(repo), str(work))
    git(work, 'checkout', '-q', '-b', 'story/T-1')
    (work / 'a.txt').write_text('a\n')
    git(work, 'add', 'a.txt')
    git(work, 'commit', '-q', '-m', 'A')
    git(work, 'push', '-q', 'origin', 'story/T-1')
    return git(work, 'rev-parse', 'HEAD')


def _land(store: Store, server: Row | None = None, before: float = 0.0) -> None:
    """Box runs the landing of T-1 and hands it in with exit code 0, and with what it saw of the server just
    after, when it says so. `before`: how many seconds ago it was handed in."""
    phases.tick(store)
    job = _take(store, 'box')
    jobs.finished(store, 'box', job, result=dict(SUCCESS), server=server)
    store.set('jobs', {'id': job}, finished=now() - before)


def _looked(landed: bool, ahead: int = 0, commit: str = 'c1') -> Row:
    return {'branch': 'story/T-1', 'to': 'main', 'commit': commit, 'ahead': ahead, 'landed': landed}


@pytest.fixture
def landing(store: Store, project: str) -> Store:
    """Two machines, which fetched long before the push and saw story/T-1 not on main; T-1 is in landing."""
    _machine(store, 'box', BOX)
    _machine(store, 'shed', SHED)
    _flow(store)
    _ticket(store, 'T-1')
    _sees(store, 'box', ahead=1)
    _sees(store, 'shed', ahead=1)
    return store


def test_a_landing_its_machine_saw_on_the_server_passes_while_the_others_looked_before(
    landing: Store,
) -> None:
    _land(landing, _looked(landed=True), before=200)  # longer ago than the 90 seconds of before
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'done'


def test_without_a_look_of_its_own_a_landing_waits_for_a_look_after_it_however_long(landing: Store) -> None:
    _land(landing, before=200)  # its machine could not reach the server just after
    for _ in range(2):
        phases.settle(landing)
        assert _state(landing, 'T-1') == 'landing'  # every machine looked before: it waits, and fails not
    assert _asked(landing) == ['box', 'shed']  # asked to look now, once each
    # A report that comes in now may be of a fetch from before the push, however new it is: it counts not.
    _sees(landing, 'box', ahead=1)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'landing'
    _answers(landing, 'box', ahead=0)  # box looked since; shed did not answer yet
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'done'


def test_a_second_machine_that_is_off_or_could_not_look_does_not_make_it_fail(landing: Store) -> None:
    _land(landing)
    phases.settle(landing)
    _answers(landing, 'shed', ahead=None)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'landing'  # box still looks
    landing.set('machines', {'id': 'shed'}, seen=now() - 3600)
    _answers(landing, 'box', ahead=0)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'done'


def test_a_machine_that_does_not_know_the_commit_waits_for_one_that_is_on_and_may(landing: Store) -> None:
    _land(landing)
    phases.settle(landing)
    _answers(landing, 'shed', ahead=0, commit='')  # the server deleted the branch, and shed never had it
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'landing'
    _answers(landing, 'box', ahead=0)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'done'


def test_a_landing_does_not_wait_for_a_machine_that_is_off(landing: Store) -> None:
    _land(landing)
    phases.settle(landing)
    landing.set('machines', {'id': 'shed'}, seen=now() - 3600)  # it went off with the question
    _answers(landing, 'box', ahead=1)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'building'


def test_when_no_machine_could_look_they_are_asked_again(landing: Store) -> None:
    _land(landing)
    phases.settle(landing)
    for machine in ('box', 'shed'):
        _answers(landing, machine, ahead=None)
    phases.settle(landing)
    assert _asked(landing) == []  # not at once
    landing.run("UPDATE jobs SET created = created - ? WHERE kind = 'see'", looks.LOOK_AGAIN)
    phases.settle(landing)
    assert _asked(landing) == ['box', 'shed'] and _state(landing, 'T-1') == 'landing'


def test_a_command_that_says_0_while_its_work_is_not_on_the_server_fails_with_the_reason(
    landing: Store,
) -> None:
    _land(landing, _looked(landed=False, ahead=1))
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'building'
    (job,) = _command_jobs(landing)
    said = job['payload']['result']['sentence']
    assert job['state'] == 'failed'
    assert said == (
        'The command exited with code 0, but its work is not on main: 1 commit of story/T-1 not on main'
        ' on the server, as Box saw it after the command ended.'
    )


def test_a_branch_the_server_does_not_have_is_not_on_main(landing: Store) -> None:
    _land(landing, _looked(landed=False, commit=''))
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'building'
    (job,) = _command_jobs(landing)
    assert 'story/T-1 is not on the server' in job['payload']['result']['sentence']


def test_a_look_after_it_that_shows_it_not_on_main_fails_it(landing: Store) -> None:
    _land(landing)
    phases.settle(landing)
    for machine in ('box', 'shed'):
        _answers(landing, machine, ahead=2)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'building'
    (job,) = _command_jobs(landing)
    assert '2 commits of story/T-1 not on main on the server, as Box saw it after' in job['error']


@pytest.mark.parametrize('lands', [True, False])
@pytest.mark.parametrize('keeps', [True, False])
def test_a_landing_whose_branch_the_server_deleted_gets_its_verdict_on_the_commit_it_was_given(
    go: Callable[..., Floor],
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lands: bool,
    keeps: bool,
) -> None:
    """Through the hub, the runner and git. The machine of the command could not look just after it, and the
    server has the ticket's branch no more. `keeps`: the machine still has that branch of its own."""
    work = tmp_path / 'dev'
    commit = _pushed(repo, work)
    it = go()
    monkeypatch.setattr(it.runner, '_look_at_server', lambda its, job, started: None)
    _flow(it.store)
    _ticket(it.store, 'T-1')
    it.runner._fetched.clear()
    it.runner.report()  # so that the hub knows the commit the command is given
    if keeps:
        git(it.root / 'thing' / 'main', 'branch', 'story/T-1', commit)
    move = f'git push -q origin {commit}:refs/heads/main && ' if lands else ''
    spec = {**LANDING, 'command': f'{move}git -C {repo} branch -q -D story/T-1'}
    _flow(it.store, spec)
    phases.tick(it.store)
    until(lambda: _command_jobs(it.store)[0]['state'] in ('done', 'failed'), 60)
    (job,) = _command_jobs(it.store)
    assert job['state'] == 'done', job['payload'].get('result')
    assert job['payload']['head'] == commit and 'server' not in job['payload']

    def judged() -> bool:
        phases.settle(it.store)
        return _state(it.store, 'T-1') != 'landing'

    until(judged, 30)
    assert _state(it.store, 'T-1') == ('done' if lands else 'building')
    if not lands:
        assert '1 commit of story/T-1 not on main on the server' in _command_jobs(it.store)[0]['error']


def test_a_look_that_does_not_read_is_left_out(landing: Store) -> None:
    assert commands.looked(_looked(landed=True)) == _looked(landed=True)
    for wrong in (None, 'yes', {**_looked(True), 'more': 1}, {**_looked(True), 'landed': 'yes'}):
        assert commands.looked(wrong) is None


# The runner looks at the server once the command is over.


def test_the_runner_sees_on_the_server_whether_a_branch_is_on_main(tmp_path: Path, repo: Path) -> None:
    work = tmp_path / 'dev'
    pushed = _pushed(repo, work)
    spaces = Workspaces(tmp_path / 'runner')
    spaces.refresh('thing', str(repo))
    first = git(work, 'rev-parse', 'origin/main')
    assert spaces.on_server('thing', 'story/T-1', 'main') == {
        'branch': 'story/T-1', 'to': 'main', 'commit': pushed, 'ahead': 1, 'landed': False, 'tip': first,
    }  # fmt: skip
    git(work, 'push', '-q', 'origin', 'story/T-1:main')  # landed
    spaces.refresh('thing', str(repo))
    assert spaces.on_server('thing', 'story/T-1', 'main')['landed'] is True
    assert spaces.on_server('thing', 'story/T-1', 'main')['tip'] == pushed  # where main is now (KAI-320)
    git(work, 'push', '-q', 'origin', ':story/T-1')  # the server deletes it once merged
    spaces.refresh('thing', str(repo))
    assert spaces.on_server('thing', 'story/T-1', 'main', started=pushed)['landed'] is True
    # Always a verdict: with no commit known, or with no branch to be on, the work is not there.
    for started in ('', 'd' * 40):
        told = spaces.on_server('thing', 'story/T-1', 'main', started=started)
        assert told['commit'] == '' and told['landed'] is False
    nowhere = spaces.on_server('thing', 'story/T-1', 'elsewhere', started=pushed)
    assert nowhere['commit'] == pushed and nowhere['landed'] is False
    assert looks.not_there(nowhere, 'Box').startswith('There is no branch elsewhere on the server')


# A commit that was sent back, and that its agent says is right, is judged again (`_blocked`).


def _sent_back(store: Store) -> None:
    """T-1 failed its check on c1, and went back to building."""
    steps._machine(store, 'box', BOX)
    steps._flow(store)
    steps._ticket(store, 'T-1', state='checking')
    steps._head(store, 'box', 'story/T-1', C1)
    steps._run_check(store, 'failed', C1)
    assert _state(store, 'T-1') == 'building'


def _builder_says(store: Store, commit: str) -> None:
    """The builder hands in success, and its runner said its folder stood on `commit` when its turn ended."""
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    results.told_commit(store, id, commit)
    phases.told_past(store, shared.session(store, id), [commit, C1])  # it builds on the commit sent back
    results.finish(store, Who('agent', shared.session(store, id)['name'], 'thing', id), 'success', 'Nothing.')
    sessions.end(store, id, 'ended')


def _checks_started(store: Store) -> int:
    phases.tick(store)
    return len(_command_jobs(store))


def test_a_commit_its_agent_says_is_right_unchanged_is_judged_again_at_once(
    store: Store, project: str
) -> None:
    _sent_back(store)
    _builder_says(store, C1)
    assert _state(store, 'T-1') == 'checking'
    assert _checks_started(store) == 2  # no wait: nothing new was pushed


def test_a_new_commit_of_its_agent_waits_until_the_machines_see_it_however_long(
    store: Store, project: str
) -> None:
    _sent_back(store)
    new = 'c2' + '0' * 38
    _builder_says(store, new)
    assert _state(store, 'T-1') == 'checking'
    hold = _progress(store, 'T-1')['hold']
    store.set(
        'tickets',
        {'project': 'thing', 'key': 'T-1'},
        phase_steps={**_progress(store, 'T-1'), 'hold': {**hold, 'right': now() - 600}},
    )
    assert _checks_started(store) == 1  # ten minutes on, the machines still name c1: it is not judged again
    one = projects.get(store, 'thing')
    spec = projects.phase_of(one['settings'], 'checking')
    assert spec is not None
    why, _ = phases._turn(store, one, tickets.get(store, 'thing', 'T-1'), spec)
    assert 'until the machines see commit c200000' in why
    steps._head(store, 'box', 'story/T-1', new)
    assert _checks_started(store) == 2


def _hand_in_unseen(store: Store) -> str:
    """The builder of a ticket sent back on c1 hands in success on c2, which the machines do not name."""
    _sent_back(store)
    sessions.report(store, 'box', {**BOX, 'setup': {'thing': {'fetch': '', 'push': ''}}, 'repos': ALLOWS,
                                   'protocol': PROTOCOL, 'branches': {}})  # fmt: skip
    steps._head(store, 'box', 'story/T-1', C1)
    new = 'c2' + '0' * 38
    _builder_says(store, new)
    assert _checks_started(store) == 1 and _asked(store) == ['box']  # asked to look now, after the hand-in
    assert _checks_started(store) == 1 and _asked(store) == ['box']  # once
    return new


@pytest.mark.parametrize('commit', [C1, ''])
def test_a_commit_its_agent_never_pushed_goes_back_with_the_reason_once_a_machine_looked(
    store: Store, project: str, commit: str
) -> None:
    """`commit`: what the server has of the branch: the commit sent back, or no such branch."""
    _hand_in_unseen(store)
    _answers(store, 'box', ahead=1, commit=commit)
    assert _checks_started(store) == 1
    assert _state(store, 'T-1') == 'building'
    said = [row['text'] for row in store.all("SELECT text FROM activity WHERE ticket = 'T-1'")]
    assert any('handed in success on commit c200000, but' in text and 'as Box saw' in text for text in said)
    assert _progress(store, 'T-1')['fails'] == {'checking': 2}  # it counts: the third is the orchestrator's


def test_a_commit_never_pushed_ends_at_the_orchestrator_at_the_third_failure(
    store: Store, project: str
) -> None:
    _hand_in_unseen(store)
    _answers(store, 'box', ahead=1, commit=C1)
    phases.tick(store)
    _builder_says(store, 'c3' + '0' * 38)
    phases.tick(store)
    _answers(store, 'box', ahead=1, commit=C1)
    phases.tick(store)
    assert _progress(store, 'T-1')['stuck'] == 'checking'
    phases.tick(store)
    assert _asked(store) == []  # nobody is asked for a ticket the orchestrator has


def test_a_look_that_failed_sends_nothing_back_and_is_asked_again(store: Store, project: str) -> None:
    _hand_in_unseen(store)
    _answers(store, 'box', ahead=None)
    assert _checks_started(store) == 1 and _asked(store) == []  # not at once
    assert _state(store, 'T-1') == 'checking'
    store.run("UPDATE jobs SET created = created - ? WHERE kind = 'see'", looks.LOOK_AGAIN)
    assert _checks_started(store) == 1 and _asked(store) == ['box']


def test_a_new_commit_a_machine_saw_on_the_server_is_judged_though_another_still_names_the_old_one(
    store: Store, project: str
) -> None:
    new = _hand_in_unseen(store)
    _answers(store, 'box', ahead=1, commit=new)  # the reports still name c1 for the branch
    assert _checks_started(store) == 2 and _state(store, 'T-1') == 'checking'
