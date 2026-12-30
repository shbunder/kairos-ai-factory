"""A command of a project, run by a machine as a step with no session (KAI-315): the hub's rules. What a
machine holds, who may ask, which machine takes it, what its outcome is, and what a restart or an install does
to it."""

import pytest
from conftest import REPO, Hub
from fastapi.testclient import TestClient

from kairos import PROTOCOL, hearing
from kairos.errors import Refused
from kairos.floor import commands, jobs, machines, sessions
from kairos.store import Store

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
ALLOWS = ['github.com/someone/*']


def _box(store: Store, **fields: object) -> None:
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS, **fields})


def _ask(store: Store, command: str = 'make land', minutes: int = 30) -> dict[str, str]:
    return commands.ask(store, 'thing', command, minutes)


def _taken_by_box(store: Store) -> str:
    """Takes the newest command as the machine does, and returns its job."""
    jobs.take(store, 'box')
    (row,) = store.all("SELECT id FROM jobs WHERE kind = 'command' ORDER BY rowid DESC LIMIT 1")
    return row['id']


def test_a_command_goes_to_a_machine_that_takes_the_repository(store: Store, project: str) -> None:
    _box(store)
    sent = _ask(store)
    assert sent['machine'] == 'Box'
    (row,) = store.all("SELECT * FROM jobs WHERE kind = 'command'")
    assert row['machine'] == 'box' and row['session'] == ''
    assert row['payload']['command'] == 'make land' and row['payload']['minutes'] == 30
    assert row['payload']['repo'] == REPO and row['payload']['base'] == 'main'


def test_no_machine_that_does_not_take_the_repository_gets_it(store: Store, project: str) -> None:
    _box(store, repos=['github.com/other/*'])
    with pytest.raises(Refused, match='No machine can run this command now'):
        _ask(store)
    assert store.all("SELECT id FROM jobs WHERE kind = 'command'") == []


def test_an_older_runner_gets_no_command_and_its_page_says_to_upgrade(store: Store, project: str) -> None:
    _box(store, protocol=PROTOCOL - 1)
    with pytest.raises(Refused, match='No machine can run this command now'):
        _ask(store)
    (box,) = machines.machines(store)
    assert 'Upgrade Kairos on this machine' in box['refused']


def test_a_runner_of_protocol_4_gets_no_command_because_it_ignores_the_ref(
    store: Store, project: str
) -> None:
    """A runner of protocol 4 reads no `ref`: it checks out the project's main branch, so a ticket's
    command would be judged on main. Refused by the hub, and its page says to upgrade. Fails if PROTOCOL is
    still 4."""
    _box(store, protocol=4)
    with pytest.raises(Refused, match='No machine can run this command now'):
        _ask(store)
    (box,) = machines.machines(store)
    assert 'Upgrade Kairos on this machine' in box['refused']


def test_a_machine_under_an_install_gets_no_command_until_it_is_done(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _box(store)
    _ask(store)
    monkeypatch.setattr(jobs, 'is_installing', lambda store, name: True)
    assert jobs.take(store, 'box') == []
    monkeypatch.setattr(jobs, 'is_installing', lambda store, name: False)
    (taken,) = jobs.take(store, 'box')
    assert taken['kind'] == 'command' and taken['command'] == 'make land'


def test_a_command_is_only_for_a_known_project_with_a_repository(store: Store, project: str) -> None:
    _box(store)
    with pytest.raises(Refused, match='minutes'):
        commands.ask(store, 'thing', 'make land', 0)
    with pytest.raises(Refused, match='minutes'):
        commands.ask(store, 'thing', 'make land', True)
    with pytest.raises(Refused, match='Say which command'):
        commands.ask(store, 'thing', '  ', 30)


def test_only_the_owner_runs_a_command(hub: Hub) -> None:
    """Signed in as a machine, not as the owner: neither asks nor reads."""
    as_machine = TestClient(hub.web.app, headers={'X-Kairos': '1', **hub.key('machine', 'box')})
    asked = as_machine.post('/api/projects/thing/commands', json={'command': 'x', 'minutes': 5})
    assert asked.status_code == 403
    assert as_machine.get('/api/projects/thing/commands').status_code == 403
    assert hub.store.all("SELECT id FROM jobs WHERE kind = 'command'") == []


def test_a_take_names_its_commands_as_a_list_of_job_ids(hub: Hub, store: Store, project: str) -> None:
    """Over the route: a take that names what it holds as anything but a list of job ids is refused. A take
    that names another job is offered the command at once. A held one waits out the long poll instead."""
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    store.set('jobs', {'id': job}, taken=0)
    as_box = TestClient(hub.web.app, headers={'X-Kairos': '1', **hub.key('machine', 'box')})
    assert as_box.post('/api/runner/take', json={'commands': [1]}).status_code == 400
    assert as_box.post('/api/runner/take', json={'commands': ['other']}).json()[0]['id'] == job


def test_a_result_is_kept_with_the_job_and_only_success_is_done(store: Store, project: str) -> None:
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    jobs.finished(store, 'box', job, result=_result('success', 'The command exited with code 0.', 'ok'))
    (row,) = store.all('SELECT * FROM jobs WHERE id = ?', job)
    assert row['state'] == 'done'
    assert row['payload']['result']['output'] == 'ok'
    assert row['payload']['result']['outcome'] == 'success'


def test_a_failed_command_says_its_sentence_on_the_job(store: Store, project: str) -> None:
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    jobs.finished(store, 'box', job, result=_result('failed', 'The command exited with code 3.', 'boom'))
    (row,) = store.all('SELECT * FROM jobs WHERE id = ?', job)
    assert row['state'] == 'failed'
    assert row['error'] == 'The command exited with code 3.'


def test_a_machine_that_says_no_outcome_gives_could_not_run(store: Store, project: str) -> None:
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    jobs.finished(store, 'box', job, error='The runner could not start it.')
    (row,) = store.all('SELECT * FROM jobs WHERE id = ?', job)
    assert row['state'] == 'failed'
    assert row['payload']['result']['outcome'] == 'could not run'
    assert row['payload']['result']['sentence'] == 'The runner could not start it.'


def test_three_could_not_run_in_a_row_stop_the_command(store: Store, project: str) -> None:
    _box(store)
    for _ in range(commands.TRIES):
        _ask(store)
        job = _taken_by_box(store)
        jobs.finished(store, 'box', job, result=_result('could not run', 'It asked to be tried again.', ''))
    with pytest.raises(Refused, match='could not run 3 times in a row'):
        _ask(store)
    _ask(store, command='make land --other')  # another command is not stopped by it


def test_a_success_between_starts_the_count_again(store: Store, project: str) -> None:
    _box(store)
    for outcome in ('could not run', 'could not run', 'success', 'could not run', 'could not run'):
        _ask(store)
        job = _taken_by_box(store)
        jobs.finished(store, 'box', job, result=_result(outcome, 'x', ''))
    _ask(store)  # two in a row since the success: still allowed


def test_a_command_that_runs_is_busy_for_an_install(store: Store, project: str) -> None:
    _box(store)
    _ask(store)
    _taken_by_box(store)
    assert sessions.busy(store, 'box') == ['a command of thing']


def test_a_restart_does_not_hand_a_running_command_on(store: Store, project: str) -> None:
    """The runner that started a command is gone: the command is not offered to the next one, which finds it
    by its folder and hands in its outcome (runner/command.py)."""
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS})
    (row,) = store.all('SELECT * FROM jobs WHERE id = ?', job)
    assert row['state'] == 'taken'
    assert jobs.take(store, 'box', lambda: True) == []


def test_a_taken_command_is_never_offered_twice_even_when_late(store: Store, project: str) -> None:
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    store.set('jobs', {'id': job}, taken=0)  # taken long ago, and never answered
    assert hearing.offered(store, 'box', 1e12) == []


def test_a_command_whose_take_was_answered_to_nobody_is_offered_again_once_its_runner_does_not_hold_it(
    store: Store, project: str
) -> None:
    """The answer to the take is lost on the way: the runner never gets the command, and holds no folder of
    it. After the time AGAIN the hub offers it again; until then it is not, and a held one never is."""
    _box(store)
    _ask(store)
    jobs.take(store, 'box')  # the take is answered to nobody
    (row,) = store.all("SELECT id, state FROM jobs WHERE kind = 'command'")
    assert row['state'] == 'taken'
    assert jobs.take(store, 'box', lambda: True, []) == []  # not yet: AGAIN has not passed
    store.set('jobs', {'id': row['id']}, taken=0)  # taken long ago, and never answered
    (again,) = jobs.take(store, 'box', lambda: True, [])
    assert again['id'] == row['id'] and again['taken'] > 0  # taken again, with the stamp of this take
    (kept,) = store.all('SELECT state FROM jobs WHERE id = ?', row['id'])
    assert kept['state'] == 'taken'
    assert sessions.busy(store, 'box') == ['a command of thing']  # it runs now, and is not taken twice


def test_a_taken_command_the_runner_holds_is_not_offered_again(store: Store, project: str) -> None:
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    store.set('jobs', {'id': job}, taken=0)
    assert jobs.take(store, 'box', lambda: True, [job]) == []
    assert hearing.offered(store, 'box', 1e12, [job]) == []


def test_a_take_that_says_nothing_of_its_commands_offers_none_again(store: Store, project: str) -> None:
    """A runner that does not say what it holds: the command taken before is not offered, as before."""
    _box(store)
    _ask(store)
    job = _taken_by_box(store)
    store.set('jobs', {'id': job}, taken=0)
    assert jobs.take(store, 'box') == []
    assert hearing.offered(store, 'box', 1e12) == []


def test_a_command_result_must_have_the_shape_it_is_sent_in(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='not what it should be'):
        commands.checked({'outcome': 'success'})
    with pytest.raises(Refused, match='no known outcome'):
        commands.checked({**_result('success', 'x', ''), 'outcome': 'landed'})
    with pytest.raises(Refused, match='at most'):
        commands.checked({**_result('success', 'x', ''), 'output': 'x' * (commands.OUTPUT + 1)})
    assert commands.checked(None) is None


def _result(outcome: str, sentence: str, output: str) -> dict[str, str]:
    return {'outcome': outcome, 'sentence': sentence, 'output': output, 'commit': 'abc123'}


def test_a_command_is_not_given_to_a_runner_whose_last_report_refuses_it(store: Store, project: str) -> None:
    """A take waiting when a newer hello of an older protocol is refused: the newer report stands, so the
    command offered in the meantime is not given to that machine."""
    _box(store)
    _ask(store)
    with pytest.raises(Refused):
        machines.check_version(store, 'box', {**BOX, 'protocol': PROTOCOL - 1, 'repos': ALLOWS})
    assert jobs.take(store, 'box') == []
    (row,) = store.all("SELECT state FROM jobs WHERE kind = 'command'")
    assert row['state'] in hearing.OFFERED  # still for a machine that may take it
