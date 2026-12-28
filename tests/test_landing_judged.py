"""A landing is judged on what a machine saw of the server after its command ended (KAI-382).

Seen on a landing: `make land` said it put the work on main, and 90 seconds later it was judged failed, as no
machine had fetched from the server since. A machine fetches only every few minutes. Each test fails without
the repair."""

from pathlib import Path

import pytest
import test_phase_steps as steps
from conftest import git
from test_phase_steps import _progress
from test_phases import (
    ALLOWS,
    BOX,
    PROTOCOL,
    SHED,
    _command_jobs,
    _flow,
    _machine,
    _state,
    _take,
    _ticket,
)

from kairos import projects, tickets
from kairos.floor import commands, jobs, phases, results, sessions, shared
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who

C1 = 'c1' + '0' * 38
SUCCESS = {'outcome': 'success', 'sentence': 'The command exited with code 0.', 'output': '', 'commit': 'm1'}


def _sees(store: Store, machine: str, ahead: int, ago: float | None = None, there: bool = True) -> None:
    """The machine's report of story/T-1: `ahead` commits of it on the server not on main. `ago`: how many
    seconds before the report it fetched from the server; None: it does not say."""
    one = {'commit': 'c1', 'at': 1, 'ahead': ahead, 'landed': not ahead, 'behind': 0, 'files': []}
    branch = {'name': 'story/T-1', **one, 'remote': there, 'pushed': there, 'dirty': False}
    setup = {'fetch': '', 'push': ''} | ({'ago': ago} if ago is not None else {})
    fields = SHED if machine == 'shed' else BOX
    told = {**fields, 'setup': {'thing': setup}, 'branches': {'thing': [branch]}}
    sessions.report(store, machine, {**told, 'repos': ALLOWS, 'protocol': PROTOCOL})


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
    _sees(store, 'box', ahead=1, ago=1000)
    _sees(store, 'shed', ahead=1, ago=1000)
    return store


def test_a_landing_its_machine_saw_on_the_server_passes_while_the_others_looked_before(
    landing: Store,
) -> None:
    _land(landing, _looked(landed=True), before=200)  # longer ago than the 90 seconds of before
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'done'


def test_without_a_look_of_its_own_a_landing_waits_for_a_fetch_after_it_however_long(landing: Store) -> None:
    _land(landing, before=200)  # its machine could not reach the server just after
    for _ in range(2):
        phases.settle(landing)
        assert _state(landing, 'T-1') == 'landing'  # every machine looked before: it waits, and fails not
    asked = landing.all("SELECT machine FROM jobs WHERE kind = 'see' ORDER BY machine")
    assert [one['machine'] for one in asked] == ['box', 'shed']  # asked to fetch now, once each
    _sees(landing, 'box', ahead=1, ago=300)  # a report now, of a fetch from before the command
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'landing'
    _sees(landing, 'box', ahead=0, ago=1)  # box fetched after it and sees the work on main; shed is behind
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'done'


@pytest.mark.parametrize('shed', ['behind', 'off'])
def test_a_second_machine_that_is_behind_or_off_does_not_make_it_fail(landing: Store, shed: str) -> None:
    if shed == 'off':
        landing.set('machines', {'id': 'shed'}, seen=now() - 3600)
    _sees(landing, 'shed', ahead=1, ago=1)  # shed says its look is new, and sees story/T-1 not on main
    if shed == 'behind':
        landing.set('machines', {'id': 'shed'}, report=_fetched_at(landing, 'shed', now() - 1000))
    _land(landing, _looked(landed=True), before=200)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'done'


def _fetched_at(store: Store, machine: str, at: float) -> Row:
    report = store.one('SELECT report FROM machines WHERE id = ?', machine)['report']
    return {**report, 'setup': {'thing': {**report['setup']['thing'], 'fetched': at}}}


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
        'The command exited with code 0, but its work is not on main: 1 commit of story/T-1 on the server'
        ' not on main, as Box saw it as soon as the command ended.'
    )


def test_a_branch_the_server_does_not_have_is_not_on_main(landing: Store) -> None:
    _land(landing, _looked(landed=False, commit=''))
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'building'
    (job,) = _command_jobs(landing)
    assert 'story/T-1 is not on the server' in job['payload']['result']['sentence']


def test_without_a_look_of_its_own_a_fetch_after_it_that_shows_it_not_on_main_fails_it(
    landing: Store,
) -> None:
    _land(landing)
    _sees(landing, 'box', ahead=2, ago=0)
    phases.settle(landing)
    assert _state(landing, 'T-1') == 'building'
    (job,) = _command_jobs(landing)
    assert '2 commits of story/T-1 on the server not on main, as Box sees it.' in job['error']


def test_a_machine_says_how_long_ago_it_fetched_and_the_hub_keeps_when_by_its_own_clock(
    landing: Store,
) -> None:
    _sees(landing, 'box', ahead=0, ago=30)
    setup = landing.one("SELECT report FROM machines WHERE id = 'box'")['report']['setup']['thing']
    assert 'ago' not in setup and now() - 31 < setup['fetched'] <= now() - 29
    told = {**BOX, 'setup': {'thing': {'fetched': now() + 999}}, 'repos': ALLOWS, 'protocol': PROTOCOL}
    sessions.report(landing, 'box', told)  # a machine does not say when by its own clock
    assert (
        'fetched'
        not in landing.one("SELECT report FROM machines WHERE id = 'box'")['report']['setup']['thing']
    )


def test_a_look_that_does_not_read_is_left_out(landing: Store) -> None:
    assert commands.looked(_looked(landed=True)) == _looked(landed=True)
    for wrong in (None, 'yes', {**_looked(True), 'more': 1}, {**_looked(True), 'landed': 'yes'}):
        assert commands.looked(wrong) is None


# The runner looks at the server once the command is over.


def test_the_runner_sees_on_the_server_whether_a_branch_is_on_main(tmp_path: Path, repo: Path) -> None:
    work = tmp_path / 'dev'
    git(tmp_path, 'clone', '-q', str(repo), str(work))
    git(work, 'checkout', '-q', '-b', 'story/T-1')
    (work / 'a.txt').write_text('a\n')
    git(work, 'add', 'a.txt')
    git(work, 'commit', '-q', '-m', 'A')
    git(work, 'push', '-q', 'origin', 'story/T-1')
    spaces = Workspaces(tmp_path / 'runner')
    spaces.refresh('thing', str(repo))
    pushed = git(work, 'rev-parse', 'HEAD')
    assert spaces.on_server('thing', 'story/T-1', 'main') == {
        'branch': 'story/T-1', 'to': 'main', 'commit': pushed, 'ahead': 1, 'landed': False,
    }  # fmt: skip
    git(work, 'push', '-q', 'origin', 'story/T-1:main')  # landed
    spaces.refresh('thing', str(repo))
    assert spaces.on_server('thing', 'story/T-1', 'main')['landed'] is True
    git(work, 'push', '-q', 'origin', ':story/T-1')  # the server deletes it once merged
    spaces.refresh('thing', str(repo))
    assert spaces.on_server('thing', 'story/T-1', 'main', started=pushed)['landed'] is True
    assert spaces.on_server('thing', 'story/T-1', 'main')['commit'] == ''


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
