"""The slot of a session user (KAI-227): what the slot starts, and what a session in a slot does.

The first tests need no systemd. The rest run a session in a systemd scope of this user, which stands in for a
slot: they are skipped where this user has no systemd scope. Each rule below has a test that fails without it.
"""

import io
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, until

from kairos import asks, tickets_write
from kairos.errors import Refused
from kairos.floor import orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.runner import slot, slots
from kairos.runner.session import end_left_behind
from kairos.runner.slots import Stand
from kairos.who import OWNER

FAKE = Path(__file__).parent / 'fake_claude.py'


def listing(tmp_path: Path, *folders: Path) -> Path:
    listed = tmp_path / 'listed'
    listed.write_text(''.join(f'{folder}\n' for folder in folders))
    return listed


def start(folder: Path, argv: list[str], env: dict[str, str] | None = None) -> dict[str, object]:
    return {'folder': str(folder), 'argv': argv, 'env': env or {'PATH': os.environ['PATH']}}


def test_the_slot_starts_only_a_folder_the_runner_listed(tmp_path: Path) -> None:
    listed_folder, other = tmp_path / 'one', tmp_path / 'two'
    listed = listing(tmp_path, listed_folder)
    assert slot.check(start(listed_folder, ['claude']), listed)['folder'] == str(listed_folder)
    with pytest.raises(Refused, match='listed'):
        slot.check(start(other, ['claude']), listed)


def test_the_slot_refuses_a_start_that_skips_the_permission_checks(tmp_path: Path) -> None:
    folder = tmp_path / 'one'
    listed = listing(tmp_path, folder)
    for argv in (
        ['claude', '--permission-mode', 'bypassPermissions'],
        ['claude', '--dangerously-skip-permissions'],
        ['claude', '--allow-dangerously-skip-permissions'],
        ['claude', '--permission-mode', 'nonsense'],
        ['claude', '--permission-mode'],
    ):
        with pytest.raises(Refused):
            slot.check(start(folder, argv), listed)
    # What a project uses is let through: the refusals are not a refusal of every start.
    assert slot.check(start(folder, ['claude', '--permission-mode', 'auto']), listed)


def test_the_slot_starts_only_claude(tmp_path: Path) -> None:
    folder = tmp_path / 'one'
    listed = listing(tmp_path, folder)
    with pytest.raises(Refused, match='only claude'):
        slot.check(start(folder, ['sh', '-c', 'echo hi']), listed)


def test_the_slot_passes_words_on_to_claude_and_back(tmp_path: Path) -> None:
    bin, folder = tmp_path / 'bin', tmp_path / 'one'
    bin.mkdir()
    folder.mkdir()
    (bin / 'claude').write_text('#!/bin/sh\nexec cat\n')  # what it hears, it says back
    (bin / 'claude').chmod(0o755)
    request = start(folder, ['claude', '--print'], {'PATH': f'{bin}:{os.environ["PATH"]}'})
    out = io.StringIO()
    code = slot.serve(io.StringIO(json.dumps(request) + '\nhello\n'), out, listing(tmp_path, folder))
    assert (code, out.getvalue()) == (0, 'hello\n')


def test_a_refused_start_starts_nothing_and_says_why(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bin, folder = tmp_path / 'bin', tmp_path / 'one'
    bin.mkdir()
    folder.mkdir()
    marker = tmp_path / 'started'
    (bin / 'claude').write_text(f'#!/bin/sh\ntouch "{marker}"\nexec cat\n')
    (bin / 'claude').chmod(0o755)
    request = start(
        folder, ['claude', '--permission-mode', 'bypassPermissions'], {'PATH': f'{bin}:{os.environ["PATH"]}'}
    )
    code = slot.serve(io.StringIO(json.dumps(request) + '\n'), io.StringIO(), listing(tmp_path, folder))
    assert code == 2
    assert 'skips the permission checks' in capsys.readouterr().err
    assert not marker.exists()


def running(pid: int) -> bool:
    """Whether a process of this user is alive: a zombie is not."""
    try:
        state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state != 'Z'


@pytest.fixture
def slotted_claude(fake: Path, tmp_path: Path) -> Path:
    """The stand-in Claude, which for a session (not for the runner's own asks, such as `--version`) starts a
    child that leaves the program's process group with `setsid`. The child's number is written to the file
    returned here."""
    child = tmp_path / 'child.pid'
    (tmp_path / 'bin' / 'claude').write_text(
        f'#!/bin/sh\ncase "$*" in *--input-format*) setsid sleep 600 </dev/null >/dev/null 2>&1 &\n'
        f'echo $! > "{child}";; esac\nexec "{sys.executable}" "{FAKE}" "$@"\n'
    )
    return child


def test_a_session_in_a_slot_is_stopped_with_all_it_started(
    go: Callable[..., Floor], stand: Stand, slotted_claude: Path
) -> None:
    it = go(seats=stand)
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1', words='please take long')['id']
    it.reaches(id, 'working')
    child = int(until(lambda: slotted_claude.exists() and slotted_claude.read_text()))
    unit = (it.root / 'sessions' / id / 'program').read_text().removeprefix('unit ')
    assert slots.active(unit)
    assert running(child)
    assert (
        unit in Path(f'/proc/{child}/cgroup').read_text()
    )  # it is in the slot's control group, not left out

    floor_sessions.stop(it.store, OWNER, id)
    it.reaches(id, 'ended')
    assert not slots.active(unit)
    until(lambda: not running(child))


def test_the_owner_answers_a_question_of_a_session_in_a_slot(go: Callable[..., Floor], stand: Stand) -> None:
    it = go(seats=stand)
    tickets_write.add(it.store, OWNER, 'thing', 'please ask', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    ask = until(lambda: asks.waiting(it.store, OWNER))[0]
    assert it.session(id)['state'] == 'waiting'
    asks.answer(it.store, OWNER, ask['id'], 'Deny')
    assert it.reaches(id, 'ended')['said'] == 'permission: deny'


def test_a_session_in_a_slot_goes_on_after_a_runner_restart(go: Callable[..., Floor], stand: Stand) -> None:
    it = go(seats=stand)
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(id, 'ended')
    assert not (it.root / 'sessions' / id / 'program').exists()  # it ended by itself: nothing is left at work

    it.runner.over.set()  # the runner stops: its sessions stop with it
    it.thread.join(30)
    again = go(key=it.runner.config.key, seats=stand)
    orchestrator.say(again.store, OWNER, id, 'One more coat')
    assert again.reaches(id, 'ended')
    # The session reads as ended before the agent's answer is in the transcript: the answer comes a moment
    # later (KAI-270). It is waited for, and the test fails when it never comes.
    # The answer to the owner's words, after the restart. A job the first runner took as it stopped is offered
    # again on the restart, and then its words come with the note that they may have been told before
    # (KAI-306): so the answer ends with the words, and does not have to begin with them.
    until(
        lambda: any(line.startswith('heard:') and line.endswith('One more coat') for line in again.lines(id))
    )
    # The sessions' starts only, not the runner's own asks. The first began the session; each later one
    # resumes it: the runner's note that the machine restarted, and the owner's words.
    starts = [one for one in again.started() if '--input-format' in one['args']]
    assert '--session-id' in starts[0]['args']
    for start in starts[1:]:
        assert start['args'][start['args'].index('--resume') + 1] == id


def test_a_scope_left_by_a_runner_that_is_gone_is_ended(stand: Stand, tmp_path: Path) -> None:
    """What end_left_behind does for a session of a runner that was killed: the slot's unit is stopped."""
    notes, folder, bin = tmp_path / 'notes', tmp_path / 'folder', tmp_path / 'bin'
    notes.mkdir()
    folder.mkdir()
    bin.mkdir()
    errors = (notes / 'errors.txt').open('w')
    (bin / 'claude').write_text('#!/bin/sh\nexec cat\n')  # it stays until its input is closed
    (bin / 'claude').chmod(0o755)
    env = {'PATH': f'{bin}:{os.environ["PATH"]}'}
    seat = stand.start(folder, notes, ['claude', '--print'], env, errors)
    (notes / 'program').write_text(seat.marker)
    assert until(lambda: slots.active(seat.unit))
    assert end_left_behind(notes)
    assert not slots.active(seat.unit)
    assert not (notes / 'program').exists()
    errors.close()
