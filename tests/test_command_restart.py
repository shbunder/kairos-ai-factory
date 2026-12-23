"""A restart of the runner while a command is taken (KAI-315): nothing is left without an outcome. The
runner is stopped during the fresh checkout, before the command starts, and the next runner hands in that
it could not run."""

from pathlib import Path

import pytest

from kairos.runner import command, config
from kairos.runner.run import Runner
from kairos.store import Row, Store
from kairos.who import make_key


def _runner(store: Store, address: str, root: Path) -> Runner:
    key = make_key(store, 'machine', 'box')
    told = config.Config(address, key, (), name='Box', kind='server', root=root, room='3')  # type: ignore[arg-type]
    runner = Runner(told, {})
    runner._projects = [{'id': 'thing', 'repo': 'https://github.com/server.git'}]
    return runner


JOB: Row = {'id': 'job-7', 'kind': 'command', 'project': 'thing', 'base': 'main', 'command': 'exit 0'}


def test_a_runner_stopped_during_the_checkout_leaves_a_command_the_next_runner_hands_in(
    store: Store, address: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _runner(store, address, tmp_path)

    def stopped(*_: object) -> None:
        raise KeyboardInterrupt  # the runner is stopped while the checkout is made: no command has started

    monkeypatch.setattr(first.spaces, 'for_once', stopped)
    with pytest.raises(KeyboardInterrupt):
        first._command({**JOB, 'minutes': 1, 'commit': ''})
    folder = command.folder_of(tmp_path, 'job-7')
    assert command.unreported(tmp_path) == [folder]  # the next runner finds it

    later = _runner(store, address, tmp_path)
    sent: list[tuple[str, Row]] = []
    monkeypatch.setattr(later, 'post', lambda path, body, shaped=None: sent.append((path, body)))
    later._hand_in(folder)
    assert len(sent) == 1
    path, body = sent[0]
    assert path == 'jobs/job-7'
    assert body['result']['outcome'] == 'could not run'
    assert body['result']['sentence'] == 'The runner stopped before the command started, so it could not run.'
    assert command.unreported(tmp_path) == []  # handed in: not again


def test_a_command_that_could_not_be_started_keeps_its_outcome_for_a_lost_report(
    store: Store, address: str, tmp_path: Path
) -> None:
    runner = _runner(store, address, tmp_path)
    runner._command({**JOB, 'project': 'nowhere', 'minutes': 1, 'commit': ''})
    folder = command.folder_of(tmp_path, 'job-7')
    kept = runner._results['job-7']
    assert kept['outcome'] == 'could not run'
    assert command.resume(folder) == kept  # the next runner hands in the same outcome, not a second try
