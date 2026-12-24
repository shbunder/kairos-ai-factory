"""What reads an agent's output goes on after a line of an odd shape and after a full disk. When there is
nothing left to read while the program lives, the program ends and the session failed, with the reason."""

import json
import sys
from pathlib import Path

import pytest
from conftest import until

from kairos.runner import session as session_module
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.session import Running
from kairos.store import Row

DONE = json.dumps({'type': 'result', 'total_cost_usd': 1})


def begun(tmp_path: Path, program: str) -> tuple[Running, list[Row], list[BaseException]]:
    """A session whose program is this Python, once it got its first message."""

    class Prints(ClaudeCode):
        def command(self, order: Order) -> list[str]:
            return [sys.executable, '-c', f'import os, sys, time\nfirst = sys.stdin.readline()\n{program}']

        def environment(self, order: Order) -> dict[str, str]:
            return {'PATH': '/usr/bin:/bin'}

    told: list[Row] = []
    faults: list[BaseException] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return 'working'

    order = Order('s', 'n', 'builder', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {})
    one = Running(Prints(), order, tell, faults.append)
    one.say('Go', 'job-1')
    return one, told, faults


@pytest.mark.parametrize(
    'line',
    [
        '[]',
        '"text"',
        '{"type": "assistant", "message": null}',
        '{"type": "assistant", "message": {"content": "text where a list was expected"}}',
    ],
)
def test_a_line_of_an_odd_shape_is_logged_and_the_next_one_is_heard(tmp_path: Path, line: str) -> None:
    one, told, faults = begun(tmp_path, f'print({line!r}); print({DONE!r}, flush=True); sys.stdin.read()')
    try:
        until(lambda: told[-1].get('state') == 'turn', 5)
        assert len(faults) == 1 and one.alive
    finally:
        one.stop(2)


def test_the_end_of_a_turn_with_an_odd_cost_still_ends_the_turn(tmp_path: Path) -> None:
    odd = json.dumps({'type': 'result', 'total_cost_usd': {'much': 1}, 'is_error': True, 'errors': 5})
    one, told, _ = begun(tmp_path, f'print({odd!r}, flush=True); sys.stdin.read()')
    try:
        until(lambda: told[-1].get('state') == 'turn', 5)
    finally:
        one.stop(2)


def test_bytes_that_are_no_text_do_not_end_the_reading(tmp_path: Path) -> None:
    program = f'os.write(1, b"\\xff\\xfe\\n"); print({DONE!r}, flush=True); sys.stdin.read()'
    one, told, _ = begun(tmp_path, program)
    try:
        until(lambda: told[-1].get('state') == 'turn', 5)
    finally:
        one.stop(2)


def test_a_full_disk_does_not_cost_the_end_of_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The total and the open messages cannot be kept then. The hub hears the end of the turn, and its
    cost. The log says it once, not at every line."""
    real = Path.write_text

    def full(path: Path, *words: object, **more: object) -> int:
        if path.suffix == '.new':
            raise OSError(28, 'No space left on device')
        return real(path, *words, **more)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, 'write_text', full)
    # It says that it read the message, which is a note, and then ends the turn, which is two more.
    program = (
        'import json\n'
        'id = json.loads(first)["uuid"]\n'
        'print(json.dumps({"type": "user", "isReplay": True, "uuid": id}))\n'
        f'print({DONE!r}, flush=True); sys.stdin.read()'
    )
    one, told, faults = begun(tmp_path, program)
    try:
        until(lambda: told[-1].get('state') == 'turn', 5)
        assert told[-1]['costs'][0]['amount'] == 1 and one.quiet_since
        assert [str(fault) for fault in faults] == ['[Errno 28] No space left on device']
    finally:
        one.stop(2)


def test_a_program_that_lives_on_with_its_output_closed_is_ended_and_the_session_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_module, 'PATIENCE', 0.3)
    one, told, _ = begun(tmp_path, 'os.close(1); time.sleep(60)')
    try:
        until(lambda: told[-1].get('state') == 'failed', 5)
        assert one.gone and 'could not be read any more' in told[-1]['waiting']
    finally:
        one.stop(2)
