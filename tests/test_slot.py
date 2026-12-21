"""The slot of a session user (KAI-227): what the slot starts, and what a session in a slot does.

The first tests need no systemd. The rest run a session in a systemd scope of this user, which stands in for a
slot: they are skipped where this user has no systemd scope. Each rule below has a test that fails without it.
"""

import io
import json
import os
import pwd
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, until

from kairos import asks, floor, tickets
from kairos.errors import Refused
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


def test_the_slot_passes_words_on_to_claude_and_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin, folder = tmp_path / 'bin', tmp_path / 'one'
    bin.mkdir()
    folder.mkdir()
    (bin / 'claude').write_text('#!/bin/sh\nexec cat\n')  # what it hears, it says back
    (bin / 'claude').chmod(0o755)
    monkeypatch.setenv('PATH', f'{bin}:{os.environ["PATH"]}')  # the slot finds claude on its own path
    request = start(folder, ['claude', '--print'], {})
    out = io.StringIO()
    code = slot.serve(io.StringIO(json.dumps(request) + '\nhello\n'), out, listing(tmp_path, folder))
    assert (code, out.getvalue()) == (0, 'hello\n')


def test_a_place_gives_its_program_its_own_home_and_path_and_not_the_runners(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A session user's program finds its own sign-in and its own claude: the runner's home, its XDG folders
    and its path are not handed on, and what the runner sends for everything else is."""
    monkeypatch.setenv('PATH', '/the/places/bin')
    env = slot.given(
        {
            'HOME': '/home/runner',
            'USER': 'runner',
            'XDG_CACHE_HOME': '/home/runner/.cache',
            'PATH': '/the/runners/bin',
            'HTTPS_PROXY': 'http://proxy.test',
            'KAIROS_KEY': 'made-up',
        }
    )
    account = pwd.getpwuid(os.getuid())
    assert env['HOME'] == account.pw_dir and env['USER'] == account.pw_name
    assert 'XDG_CACHE_HOME' not in env
    assert env['PATH'] == '/the/places/bin'
    assert env['HTTPS_PROXY'] == 'http://proxy.test' and env['KAIROS_KEY'] == 'made-up'


def test_a_one_off_look_is_checked_and_its_wait_is_bounded(tmp_path: Path) -> None:
    folder = tmp_path / 'one'
    folder.mkdir()
    listed = listing(tmp_path, folder)
    asked = {**start(folder, ['claude', '--version']), 'once': True, 'wait': 10}
    assert slot.check(asked, listed)['once'] is True
    for bad in ({'once': True, 'wait': 0}, {'once': True, 'wait': 500}, {'once': True}, {'once': 'yes'}):
        with pytest.raises(Refused):
            slot.check({**start(folder, ['claude']), **bad}, listed)
    with pytest.raises(Refused, match='listed'):  # a look is in a folder the runner listed, as a session is
        slot.check({**asked, 'folder': str(tmp_path)}, listed)


def test_a_one_off_look_says_what_claude_prints_and_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin, folder = tmp_path / 'bin', tmp_path / 'one'
    bin.mkdir()
    folder.mkdir()
    (bin / 'claude').write_text('#!/bin/sh\necho "2.1.0 (Claude Code)"\n')
    (bin / 'claude').chmod(0o755)
    monkeypatch.setenv('PATH', f'{bin}:{os.environ["PATH"]}')
    asked = {**start(folder, ['claude', '--version']), 'once': True, 'wait': 10}
    out = io.StringIO()
    code = slot.serve(io.StringIO(json.dumps(asked) + '\n'), out, listing(tmp_path, folder))
    assert (code, out.getvalue()) == (0, '2.1.0 (Claude Code)\n')


def test_a_look_that_fails_or_does_not_end_in_time_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin, folder = tmp_path / 'bin', tmp_path / 'one'
    bin.mkdir()
    folder.mkdir()
    (bin / 'claude').write_text('#!/bin/sh\necho "half"\nexit 3\n')
    (bin / 'claude').chmod(0o755)
    monkeypatch.setenv('PATH', f'{bin}:{os.environ["PATH"]}')
    out = io.StringIO()
    asked = {**start(folder, ['claude', '--version']), 'once': True, 'wait': 10}
    assert slot.serve(io.StringIO(json.dumps(asked) + '\n'), out, listing(tmp_path, folder)) == 3
    (bin / 'claude').write_text('#!/bin/sh\nsleep 5\n')
    out = io.StringIO()
    slow = {**start(folder, ['claude', '--version']), 'once': True, 'wait': 1}
    assert slot.serve(io.StringIO(json.dumps(slow) + '\n'), out, listing(tmp_path, folder)) == 1
    assert out.getvalue() == ''  # a look that did not end says nothing: not what it had printed by then


def test_a_claude_the_place_cannot_find_is_said_in_one_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / 'one'
    folder.mkdir()
    empty = tmp_path / 'empty'
    empty.mkdir()
    monkeypatch.setenv('PATH', str(empty))  # no claude on the place's path
    request = io.StringIO(json.dumps(start(folder, ['claude', '--print'])) + '\n')
    assert slot.serve(request, io.StringIO(), listing(tmp_path, folder)) == 2
    said = capsys.readouterr().err
    assert said.startswith('The slot could not start claude') and said.count('. ') == 0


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
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1', words='please take long')['id']
    it.reaches(id, 'working')
    child = int(until(lambda: slotted_claude.exists() and slotted_claude.read_text()))
    unit = (it.root / 'sessions' / id / 'program').read_text().removeprefix('unit ')
    assert slots.active(unit)
    assert running(child)
    assert (
        unit in Path(f'/proc/{child}/cgroup').read_text()
    )  # it is in the slot's control group, not left out

    floor.stop(it.store, OWNER, id)
    it.reaches(id, 'ended')
    assert not slots.active(unit)
    until(lambda: not running(child))


def test_the_owner_answers_a_question_of_a_session_in_a_slot(go: Callable[..., Floor], stand: Stand) -> None:
    it = go(seats=stand)
    tickets.add(it.store, OWNER, 'thing', 'please ask', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1')['id']
    ask = until(lambda: asks.waiting(it.store, OWNER))[0]
    assert it.session(id)['state'] == 'waiting'
    asks.answer(it.store, OWNER, ask['id'], 'Deny')
    assert it.reaches(id, 'ended')['said'] == 'permission: deny'


def test_a_session_in_a_slot_goes_on_after_a_runner_restart(go: Callable[..., Floor], stand: Stand) -> None:
    it = go(seats=stand)
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(id, 'ended')
    assert not (it.root / 'sessions' / id / 'program').exists()  # it ended by itself: nothing is left at work

    it.runner.over.set()  # the runner stops: its sessions stop with it
    it.thread.join(30)
    again = go(key=it.runner.config.key, seats=stand)
    floor.say(again.store, OWNER, id, 'One more coat')
    assert again.reaches(id, 'ended')
    assert 'heard: One more coat' in again.lines(id)
    # The sessions' starts only, not the runner's own asks. The first began the session; each later one
    # resumes it: the runner's note that the machine restarted, and the owner's words.
    starts = [one for one in again.started() if '--input-format' in one['args']]
    assert '--session-id' in starts[0]['args']
    for start in starts[1:]:
        assert start['args'][start['args'].index('--resume') + 1] == id


def test_a_session_in_a_place_reads_its_notes_and_commits_in_its_own_folder(
    go: Callable[..., Floor], stand: Stand
) -> None:
    """The session user's side of a session: the notes it reads are readable by the group, and not writable by
    it; its folder is the shared one, set-group-ID, and it commits there."""
    it = go(seats=stand)
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1', words='please look round')['id']
    assert it.reaches(id, 'ended')
    notes = it.root / 'sessions' / id
    for name in ('prompt.md', 'tools.json'):
        assert stat.S_IMODE((notes / name).stat().st_mode) == 0o640, name  # read by the session user
    assert notes.stat().st_mode & stat.S_ISVTX  # and removed by nobody but the runner
    folder = Path(it.session(id)['folder'])
    assert folder.stat().st_gid == os.getgid() and folder.stat().st_mode & stat.S_ISGID
    made = subprocess.run(
        ['git', '-C', str(folder), 'log', '-1', '--format=%s'], capture_output=True, text=True, check=True
    )
    assert made.stdout.strip() == 'Changed'  # the commit the session made in its folder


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
