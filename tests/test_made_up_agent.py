"""The made-up agent and its hooks: a hook that runs past its wait leaves no program behind, and a made-up
agent that outlives its life says where it stood, in the output of the check, and ends."""

import os
import subprocess
import sys
from pathlib import Path

import fake_claude
import pytest
from conftest import until


def alive(pid: int) -> bool:
    """A program that has ended is gone, or a zombie that waits to be taken away."""
    try:
        state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):  # it ended before the open, or during the read
        return False
    return state != 'Z'


def test_a_program_that_ends_during_the_read_of_its_stat_file_is_not_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The program is there when its stat file is opened and gone when it is read: the read raises, and the
    program counts as gone, as it would had it ended a moment earlier."""
    real_read_text = Path.read_text

    def ends_during_the_read(self: Path, *args: object, **kwargs: object) -> str:
        if self == Path('/proc/4242/stat'):
            raise ProcessLookupError(3, 'No such process')
        return real_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, 'read_text', ends_during_the_read)
    assert alive(4242) is False


def test_a_hook_that_runs_past_its_wait_leaves_no_program_behind(tmp_path: Path) -> None:
    child = tmp_path / 'child'
    # The hook starts a program of its own, in the background, and then waits: the program is the hook's too.
    with pytest.raises(subprocess.TimeoutExpired):
        fake_claude.hook_says(f'sleep 300 & echo $! > {child}; sleep 300', '', wait=2)
    assert until(lambda: child.exists() and not alive(int(child.read_text())), wait=5)


def test_a_made_up_agent_ended_hard_leaves_its_hooks_to_the_test(fake: Path) -> None:
    """A made-up agent killed hard ends no hook of its own: its hook lives on. The test's clean-up ends it by
    the group's number, and checks that none of it is alive."""
    hooks = Path(os.environ['FAKE_HOOKS'])
    agent = subprocess.Popen(
        [
            sys.executable, '-c',
            'import sys, time; sys.path.insert(0, sys.argv[1]); import fake_claude\n'
            'print(fake_claude.start(["sleep", "300"]).pid, flush=True); time.sleep(300)',
            str(Path(fake_claude.__file__).parent),
        ],
        stdout=subprocess.PIPE, text=True, start_new_session=True,
    )  # fmt: skip
    group = int(agent.stdout.readline())  # a hook's group is its own program's number
    agent.kill()
    agent.wait()
    assert fake_claude.group_alive(group)  # the hook outlived its made-up agent
    fake_claude.end_recorded(hooks)  # the clean-up of the test
    assert not fake_claude.group_alive(group)


def test_a_made_up_agent_that_outlives_its_life_shows_where_it_stood(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    prompt, log = tmp_path / 'prompt.txt', tmp_path / 'log'
    prompt.write_text('A role.\n')
    notes = tmp_path / 'stood.txt'  # its stderr: the stacks, when it writes them
    env = {**os.environ, 'FAKE_LOG': str(log), 'FAKE_LIFE': '1'}
    with notes.open('w') as stderr:
        # Its input is never closed: it waits for words, as a session does, and so it stands still.
        agent = subprocess.Popen(
            [sys.executable, fake_claude.__file__, '--append-system-prompt-file', str(prompt)],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=stderr, start_new_session=True,
        )  # fmt: skip
        try:
            assert agent.wait(timeout=60) == 1  # it ends itself with status 1, after its life of one second
        finally:
            fake_claude.end_group(agent)
    text = notes.read_text()
    assert 'Timeout (0:00:01)!' in text and 'fake_claude.py' in text
    # The check's output shows the stacks: the capture is switched off for this print only.
    with capfd.disabled():
        print(f'\nThe made-up agent, after its life of 1 s, wrote its stacks:\n{text}', file=sys.stderr)
