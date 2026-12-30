"""A command of a project on a runner (KAI-315), with a stand-in project: a folder with a shell script for
the command, run for real by `sh`. Each outcome is one of the rules: exit 0, another exit, the time limit,
`retry`, a missing result file, the environment with no key, and a runner that restarts while a command
runs."""

import json
import os
import signal
import time
from pathlib import Path

from kairos.runner import command

ENVIRONMENT = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(Path.home())}


def _run(tmp_path: Path, script: str, minutes: int = 1, environment: dict[str, str] | None = None):
    checkout = tmp_path / 'checkout'
    checkout.mkdir(parents=True)
    folder = command.folder_of(tmp_path / 'root', 'job1')
    spec = {'job': 'job1', 'command': script, 'commit': 'abc123', 'minutes': minutes}
    proc = command.start(folder, checkout, spec, environment or ENVIRONMENT)
    return folder, proc


def test_exit_zero_is_success_with_its_output(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'echo landed; exit 0')
    result = command.wait(folder, proc)
    assert result['outcome'] == 'success'
    assert result['output'].strip() == 'landed'
    assert result['commit'] == 'abc123'
    assert result['sentence'] == 'The command exited with code 0.'


def test_another_exit_is_failed_with_its_code_and_output(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'echo broke >&2; exit 3')
    result = command.wait(folder, proc)
    assert result['outcome'] == 'failed'
    assert result['sentence'] == 'The command exited with code 3.'
    assert 'broke' in result['output']


def test_the_time_limit_reached_is_failed_and_the_sentence_says_so(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'sleep 30', minutes=1)
    meta = json.loads((folder / 'meta.json').read_text())
    meta['until'] = time.time() + 0.5  # the limit, shortly: the owner's minutes are whole
    (folder / 'meta.json').write_text(json.dumps(meta))
    started = time.time()
    result = command.wait(folder, proc)
    assert result['outcome'] == 'failed'
    assert result['sentence'] == 'The time limit of 1 minute was reached, so the command was stopped: failed.'
    assert time.time() - started < 20  # it was stopped, not waited out


def test_retry_in_the_result_file_is_could_not_run_even_with_exit_zero(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'echo retry > "$KAIROS_RESULT"; exit 0')
    result = command.wait(folder, proc)
    assert result['outcome'] == 'could not run'
    assert result['sentence'] == 'The command asked to be tried again, so it could not run.'


def test_retry_counts_even_when_the_exit_code_is_another(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'printf retry > "$KAIROS_RESULT"; exit 2')
    assert command.wait(folder, proc)['outcome'] == 'could not run'


def test_a_missing_result_file_leaves_the_exit_code_to_decide(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'rm -f "$KAIROS_RESULT"; exit 0')
    assert command.wait(folder, proc)['outcome'] == 'success'
    folder, proc = _run(tmp_path / 'again', 'rm -f "$KAIROS_RESULT"; exit 4')
    assert command.wait(folder, proc)['outcome'] == 'failed'


def test_an_empty_result_file_leaves_the_exit_code_to_decide(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, ': > "$KAIROS_RESULT"; exit 0')
    assert command.wait(folder, proc)['outcome'] == 'success'


def test_the_command_gets_its_names_and_no_key_of_kairos(tmp_path: Path) -> None:
    """The names a session is given, and the KAIROS_ names of the command, and nothing else: a key that the
    runner has in its own environment is not passed on."""
    secret = 'sk-kairos-test-key-that-must-not-leak'
    environment = {**ENVIRONMENT, 'KAIROS_KEY': secret}  # what the factory would hold: not passed on
    spec = {
        'job': 'job1',
        'command': (
            'env > "$KAIROS_RESULT.env"; echo "$KAIROS_TICKETS|$KAIROS_BRANCHES|$KAIROS_COMMIT"; exit 0'
        ),
        'commit': 'abc123',
        'minutes': 1,
        'tickets': 'KAI-1',
        'branches': 'story/KAI-1',
    }
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    folder = command.folder_of(tmp_path / 'root', 'job1')
    proc = command.start(folder, checkout, spec, {k: v for k, v in environment.items() if k != 'KAIROS_KEY'})
    result = command.wait(folder, proc)
    assert result['output'].strip() == 'KAI-1|story/KAI-1|abc123'
    names = (folder / 'result.env').read_text()
    assert secret not in names
    assert 'KAIROS_KEY' not in names
    assert 'KAIROS_RESULT=' in names and 'KAIROS_COMMIT=abc123' in names


def test_a_restarted_runner_finds_a_running_command_and_hands_in_its_outcome(tmp_path: Path) -> None:
    """The runner that started the command is gone (its handle is dropped): the next one waits for it by its
    folder, and the outcome is what the command gave."""
    folder, proc = _run(tmp_path, 'sleep 1; echo still here; exit 0')
    del proc  # the runner that started it is gone; the command is not
    assert command.unreported(tmp_path / 'root') == [folder]
    result = command.resume(folder)
    assert result['outcome'] == 'success'
    assert 'still here' in result['output']


def test_a_command_that_ended_without_an_exit_code_is_could_not_run(tmp_path: Path) -> None:
    """Its program was killed with its runner: no exit code is written, so it could not run."""
    folder, proc = _run(tmp_path, 'sleep 30')
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    result = command.resume(folder)
    assert result['outcome'] == 'could not run'
    assert result['sentence'].startswith('The command ended without an exit code')


def test_a_reported_command_is_not_handed_in_again(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'exit 0')
    command.wait(folder, proc)
    assert command.unreported(tmp_path / 'root') == [folder]
    command.reported(folder)
    assert command.unreported(tmp_path / 'root') == []


def test_a_handed_in_outcome_is_kept_for_a_report_that_was_lost(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'echo once; exit 0')
    first = command.wait(folder, proc)
    assert command.resume(folder) == first  # the same outcome, not a second run


def test_the_command_runs_in_its_checkout(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'echo "$KAIROS_COMMIT" > "$KAIROS_RESULT.at"; exit 0')
    assert command.wait(folder, proc)['outcome'] == 'success'
    assert (folder / 'result.at').read_text().strip() == 'abc123'


def test_the_output_kept_is_the_last_part_of_the_log(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'i=0; while [ $i -lt 3000 ]; do echo line$i; i=$((i+1)); done; exit 0')
    result = command.wait(folder, proc)
    assert len(result['output']) <= command.TAIL
    assert 'line2999' in result['output']
    assert (folder / 'log').stat().st_size > command.TAIL  # the full log stays in the folder


def test_nothing_but_the_time_limit_ends_a_running_command(tmp_path: Path) -> None:
    folder, proc = _run(tmp_path, 'sleep 2; exit 0')
    assert proc.poll() is None  # still running: nothing ended it
    assert command.wait(folder, proc)['outcome'] == 'success'
