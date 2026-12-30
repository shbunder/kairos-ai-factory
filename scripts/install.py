"""Puts this checkout of Kairos on this machine, or puts back the version before it.

Each version has a tool folder of its own, made at its final path under
`~/.local/state/kairos/install/versions` and never written to again once it is checked. The hub and the runner
start `~/.local/bin/kairos`, a link into one of those folders. Changing that link is the only step that
changes what runs: one atomic rename.

`install`: the folder must be clean and exactly at origin/main. From then on this machine is held: the install
writes a hold file, which the runner on this machine reads, passes to the factory, and obeys: no new program
starts here and no words go to a running one, and the ticket says why. The hold is renewed while the install
runs, and it ends with the install, however that goes. The check and the build run in a checkout of that
commit of their own (`git worktree add --detach`), which goes when the install ends, however that goes: the
owner's folder may change meanwhile, by a pull or an editor, and what is checked, built and named stays the
commit the install began with. Then `make check` must pass, and the data is copied (nothing in it is
changed), and the commit is built with the versions uv.lock names into a new folder. The new
folder is checked (`kairos --version` gives the commit, and the hub can be imported). Before the link is
moved, the install waits until the runner says that no session here is in a turn (a session that waits for a
person holds nothing up). It waits at most the time given with `--wait MINUTES` (30 when not given). Then it
says what is still at work and stops, unless `--go-on` says to switch anyway. Only then is the link moved to
the new folder, and the hub and the runner are restarted. The folder the link pointed to is the version
before: `back` moves the link back to it.

`back`: the link moves to the version before the one in use, and the hub and the runner are restarted. That
version must be whole (not marked) and must start (`kairos --help` exits 0), or nothing is changed. The
data is not touched. A version may not read what a newer one wrote, so the copy made before each install is
kept in `~/.local/state/kairos/install/before`: restoring it is the owner's choice, and loses what came since.

A folder that is removed (an old version, by the cleaning after an install) is marked unfinished before its
first file goes, and the mark goes only when it is gone. So a folder that is part gone is always marked, and a
marked folder is never a target. A run that is cut off (a kill, a power cut) leaves at most such a folder, and
nothing that runs has changed: the link moves last. The next run removes a marked folder and says so. Only one
run at a time: a lock. Standard library only, so `back` works from any folder. Nothing here reads a key or a
sign-in.
"""

import contextlib
import fcntl
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RESTART = 'systemctl --user try-restart kairos-hub kairos-runner'
STATE = Path.home() / '.local' / 'state' / 'kairos' / 'install'
LOCK = STATE / 'lock'
VERSIONS = STATE / 'versions'  # one tool folder per version, at its final path; never written to once checked
BEFORE = STATE / 'before'  # copies of the data, from before each install
LINK = (
    Path.home() / '.local' / 'bin' / 'kairos'
)  # what the hub and the runner start: moved to switch versions
UNFINISHED = '.unfinished'  # a folder in VERSIONS beside its name while it is being made
KEEP = 3  # the newest versions kept, besides the one in use and the one before it
HOLD = (
    STATE / 'hold.json'
)  # the hold of an install: the runner on this machine reads it (runner/installing.py)
STATUS = STATE / 'status.json'  # what the runner says is in a turn here, while the hold stands
LEASE = 60.0  # a hold stands this long after its last renewal: a killed install holds nothing for longer
RENEW = 5.0  # how often the hold is renewed while the install runs
ANSWER = 60.0  # the runner has this long to say what is at work, after the hold begins
POLL = 1.0
WAIT = 30  # minutes the install waits for the sessions at work, when `--wait` does not say otherwise
RUNNER_CONFIG = Path(os.environ.get('KAIROS_RUNNER', '~/.config/kairos/runner.toml')).expanduser()
USAGE = 'Use: install [--wait MINUTES] [--go-on], or back.'
COPY = (
    'import sys\n'
    'from pathlib import Path\n'
    'from kairos.backup import copy_to\n'
    'print(copy_to(Path(sys.argv[1]), Path(sys.argv[2]), 14))\n'
)


class Stop(Exception):
    """Said to the owner as it is, and the command ends with it."""


def main(argv: list[str]) -> None:
    try:
        if argv[:1] == ['install']:
            wait, go_on = _install_args(argv[1:])
            install(wait, go_on)
        elif argv == ['back']:
            back()
        else:
            raise Stop(USAGE)
    except Stop as stop:
        print(stop, file=sys.stderr)
        sys.exit(1)


def _install_args(args: list[str]) -> tuple[float, bool]:
    """The seconds the install waits for the work at work, and whether it switches anyway after that."""
    wait, go_on = float(WAIT), False
    while args:
        word = args.pop(0)
        if word == '--go-on':
            go_on = True
        elif word == '--wait' and args:
            try:
                wait = float(args.pop(0))
            except ValueError:
                raise Stop(USAGE) from None
            if wait < 0:
                raise Stop(USAGE)
        else:
            raise Stop(USAGE)
    return wait * 60, go_on


def _ended(*_: object) -> None:
    """SIGTERM ends an install as an error does: the hold goes with it."""
    raise Stop('The install was stopped: nothing more was changed, and the hold on this machine is gone.')


NO_CHROMIUM = 'no Chromium that starts here'  # what make check says when the page tests cannot run (KAI-247)


def _run_check(tree: Path) -> None:
    """Runs make check in the folder of the install and shows what it prints. When it fails because no
    Chromium starts, the refusal says so, and names the command that puts one there."""
    run = subprocess.Popen(
        ['make', 'check'], cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    said: list[str] = []
    for line in run.stdout or []:
        sys.stdout.write(line)
        said.append(line)
    if run.wait() == 0:
        return
    # its own words, not the line: pytest cuts a line to the width of the screen, and the command with it
    if any(NO_CHROMIUM in line for line in said):
        raise Stop(
            f'make check stopped: {NO_CHROMIUM}. Nothing was installed. Run `make browser`, or set '
            'KAIROS_CHROME or LD_LIBRARY_PATH for the browser, then run make install again.'
        )
    raise Stop(
        '`make check` failed, so nothing was installed. Fix what it says, then run make install again.'
    )


def install(wait: float, go_on: bool) -> None:
    with _locked():
        _git('fetch', 'origin')
        head = _git('rev-parse', 'HEAD')
        _must_be_main(head)
        signal.signal(signal.SIGTERM, _ended)
        # the check and the build run in a folder of their own at this commit: the owner's folder may change
        # meanwhile, by a pull or an editor, and what is checked, built and named stays this commit (KAI-403)
        with _Hold() as hold, _own_tree(head) as tree:
            # before anything is changed: a refusal here leaves the versions and the link as they are
            _run_check(tree)
            _tidy()
            # as build_version.py: the g keeps a commit of digits alone from losing its zeros (KAI-256)
            version = f'0.2.{_git("rev-list", "--count", head)}+g{head[:7]}'
            BEFORE.mkdir(parents=True, exist_ok=True)
            BEFORE.chmod(0o700)
            work = Path(tempfile.mkdtemp(prefix='build-', dir=STATE))
            try:
                constraints = work / 'constraints.txt'
                _uv('export', '--locked', '--no-dev', '--no-hashes', '--no-emit-project', '--format',
                    'requirements-txt', '-o', str(constraints), cwd=tree)  # fmt: skip
                wheel = _build(work, version, tree)
                _break_at('data')
                if (_data() / 'kairos.sqlite').is_file():
                    _uv('run', '--locked', 'python', '-c', COPY, str(_data()), str(BEFORE), cwd=tree)
                target = _make_version(wheel, constraints, version)
            finally:
                shutil.rmtree(work, ignore_errors=True)
            before = _in_use()  # the version in use now: the one before the new one, whatever kind it is
            _wait_for_quiet(hold.since, wait, go_on)
            _break_at('switch')
            _switch(target)
            _prune(target, before)
            _break_at('restart')
            restarted = _restart()
            print(
                f'Installed Kairos {version} ({_folder_of(target).name}). The version before it, '
                f'{before or "none"}, is kept: `make back` puts it back.'
            )
            if not restarted:
                raise Stop(
                    'Kairos is installed, but the restart did not work: start the hub and the runner by hand.'
                )


@contextlib.contextmanager
def _own_tree(head: str) -> Iterator[Path]:
    """A checkout of `head` of its own, as `git worktree add --detach` makes it, in which the install checks
    and builds. It goes when the install ends, however that goes; one that a cut-off run left is taken away
    by the next install."""
    for leftover in STATE.glob('tree-*'):
        shutil.rmtree(leftover, ignore_errors=True)
    _git('worktree', 'prune')
    folder = Path(tempfile.mkdtemp(prefix='tree-', dir=STATE))
    try:
        _git('worktree', 'add', '--detach', str(folder), head)
        yield folder
    finally:
        with contextlib.suppress(Stop):
            _git('worktree', 'remove', '--force', str(folder))
        shutil.rmtree(folder, ignore_errors=True)
        with contextlib.suppress(Stop):
            _git('worktree', 'prune')


class _Hold:
    """The hold of this install on this machine: nothing new starts here while it stands. It is renewed in the
    background, so a long check or build keeps it. It ends when the install ends, however that goes; an
    install that was killed leaves a lease that runs out by itself."""

    def __init__(self) -> None:
        self.since = 0.0
        self._done = threading.Event()
        self._renewing = threading.Thread(target=self._renew, daemon=True)

    def __enter__(self) -> '_Hold':
        self.since = time.time()
        self._write()
        self._renewing.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._done.set()
        self._renewing.join()
        with contextlib.suppress(FileNotFoundError):
            HOLD.unlink()

    def _renew(self) -> None:
        while not self._done.wait(RENEW):
            self._write()

    def _write(self) -> None:
        _write_json(HOLD, {'since': self.since, 'lease': time.time() + LEASE})


def _wait_for_quiet(since: float, wait: float, go_on: bool) -> None:
    """Returns when the runner on this machine says, after the hold began, that no session here is in a turn.
    It waits at most `wait` seconds. Then it says what is still at work and stops, unless `go_on` says to
    switch anyway. A machine with no runner set up here has nothing at work, and nothing to wait for."""
    deadline = time.time() + wait
    while True:
        told = _status_since(since)
        if told is not None and told['answered'] and not told['busy']:
            return
        if told is None and not RUNNER_CONFIG.exists():
            print('No runner is set up on this machine, so no session here is at work.')
            return
        if told is None and time.time() - since > ANSWER:
            if go_on:
                print('The runner on this machine did not say what is at work: switching anyway.')
                return
            raise Stop(
                'The runner on this machine did not say what is at work within a minute, so nothing was '
                'installed. Start it, or run the install again with ARGS="--go-on".'
            )
        if time.time() >= deadline:
            busy = told['busy'] if told else []
            named = ', '.join(busy) if busy else 'nothing the runner has named'
            if go_on:
                print(f'Switching anyway, with {named} still at work.')
                return
            raise Stop(
                f'Still at work after {wait / 60:g} minutes: {named}. Nothing was switched, so the sessions '
                'go on. Run the install again with a longer --wait, or with --go-on to switch anyway.'
            )
        time.sleep(POLL)


def _status_since(since: float) -> dict[str, Any] | None:
    """What the runner said after the hold began, or None when it has said nothing since."""
    try:
        told = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        return None
    if type(told) is not dict or type(told.get('at')) not in (int, float) or told['at'] < since:
        return None
    busy = told.get('busy')
    if type(busy) is not list:
        return None
    return {'answered': told.get('answered') is True, 'busy': [str(one) for one in busy]}


def _write_json(path: Path, told: dict[str, Any]) -> None:
    fresh = path.with_suffix('.new')
    fresh.write_text(json.dumps(told))
    fresh.replace(path)  # one rename: a reader never sees half of it


def back() -> None:
    with _locked():
        _tidy()
        now = _in_use()
        before = _before_of(now)
        if before is None:
            raise Stop(
                'Nothing is kept to go back to: the version in use has no version before it here. '
                'Nothing was '
                'changed.'
            )
        if not before.exists():
            raise Stop(f'The version before it, {before}, is not there any more. Nothing was changed.')
        if _marked(before):
            raise Stop(
                f'The version before it, {before}, was not finished when it was removed. Nothing was changed.'
            )
        if not _starts(before):
            raise Stop(
                f'The version before it, {before}, does not start, so it is not put back. '
                'Nothing was changed.'
            )
        _break_at('back-switch')
        _switch(before)
        restarted = _restart()
        print(
            f'Back to {before}, from {now or "nothing"}. The data is as it is now, and is not restored: an '
            'older version may not read what a newer one wrote. A copy from before the last install is in '
            f'{BEFORE}; restoring it loses what came after it.'
        )
        if not restarted:
            raise Stop('Back, but the restart did not work: start the hub and the runner by hand.')


def _make_version(wheel: Path, constraints: Path, version: str) -> Path:
    """Makes the tool folder of this version at its final path, checks it, and returns its kairos program. The
    folder is marked unfinished until it is checked, and what is in use does not change here."""
    name = f'{version}-{uuid.uuid4().hex[:8]}'
    folder = VERSIONS / name
    marker = VERSIONS / (name + UNFINISHED)
    VERSIONS.mkdir(parents=True, exist_ok=True)
    marker.touch()
    _sync_file(marker)
    try:
        (folder / 'wheel').mkdir(parents=True)
        shipped = folder / 'wheel' / wheel.name
        shutil.move(wheel, shipped)  # the receipt of the installed tool names this path
        _break_at('wheel')
        env = dict(os.environ, UV_TOOL_DIR=str(folder / 'tools'), UV_TOOL_BIN_DIR=str(folder / 'bin'))
        _uv('tool', 'install', '-c', str(constraints), str(shipped), cwd=ROOT, env=env, during='uv-running')
        _break_at('uv-done')
        (folder / 'previous').write_text(str(_in_use() or ''))
        _check(folder, version)
        _break_at('checked')
        marker.unlink()
        _sync(VERSIONS)
    except BaseException:  # not a cut: the folder is not wanted, and the link was not moved
        _discard(folder)
        raise
    return folder / 'tools' / 'kairos' / 'bin' / 'kairos'


def _check(folder: Path, version: str) -> None:
    """The new version starts, says its commit, and its hub can be imported. Run from the folder itself."""
    bin_dir = folder / 'tools' / 'kairos' / 'bin'
    said = subprocess.run([str(bin_dir / 'kairos'), '--version'], capture_output=True, text=True, cwd=folder)
    if said.returncode or said.stdout.strip() != f'kairos {version}':
        raise Stop(f'The new version says {said.stdout.strip() or said.stderr.strip()!r}, not {version}.')
    imported = subprocess.run([str(bin_dir / 'python'), '-c', 'import kairos.hub'], cwd=folder)
    if imported.returncode:
        raise Stop('The new version does not import the hub.')


def _tidy() -> list[str]:
    """Removes what a cut-off run left. Nothing that runs is in these: the link is moved only after a folder
    checked and its mark is gone. Says what it removed, if anything."""
    said: list[str] = []
    for mark in sorted(VERSIONS.glob(f'*{UNFINISHED}')):
        name = mark.name.removesuffix(UNFINISHED)
        if _discard(VERSIONS / name):
            said.append(f'An earlier run did not finish. Its unfinished folder is removed: {name}.')
        else:
            said.append(
                f'An earlier run did not finish, and {name} could not be removed yet. It is marked, '
                'and is never used.'
            )
    for leftover in STATE.glob('build-*'):
        shutil.rmtree(leftover, ignore_errors=True)
    if BEFORE.exists():
        for leftover in BEFORE.glob('tmp*'):  # a copy of the data that was cut off
            shutil.rmtree(leftover, ignore_errors=True)
    LINK.with_name('.kairos-switch').unlink(missing_ok=True)
    for line in said:
        print(line)
    return said


def _in_use() -> Path | None:
    """The program the link points to: the version in use, or None when there is no link."""
    if not LINK.is_symlink():
        return None
    return Path(os.readlink(LINK))


def _folder_of(program: Path) -> Path:
    """The tool folder of this version, from its kairos program: versions/NAME/tools/kairos/bin/kairos."""
    return VERSIONS / program.relative_to(VERSIONS).parts[0]


def _before_of(target: Path | None) -> Path | None:
    """The version before the one at `target`, as its folder recorded it when it was made. None when there is
    none, or when `target` is not a version made here."""
    if target is None or not target.is_relative_to(VERSIONS):
        return None
    record = _folder_of(target) / 'previous'
    if not record.is_file() or not record.read_text().strip():
        return None
    return Path(record.read_text().strip())


def _switch(target: Path) -> None:
    """Moves the link to `target` with one rename. The hub and the runner start through the link, so from this
    rename on they start the other version; before it they start what they started before."""
    LINK.parent.mkdir(parents=True, exist_ok=True)
    moved = LINK.with_name('.kairos-switch')
    moved.unlink(missing_ok=True)
    moved.symlink_to(target)
    os.replace(moved, LINK)
    _sync(LINK.parent)


def _prune(current: Path, before: Path | None) -> None:
    """Keeps the newest few versions, and the one in use and the one before it. Nothing else is deleted."""
    folders = [
        folder
        for folder in VERSIONS.iterdir()
        if folder.is_dir() and not (VERSIONS / (folder.name + UNFINISHED)).exists()
    ]
    newest = sorted(folders, key=lambda folder: folder.stat().st_mtime, reverse=True)[:KEEP]
    protected = {_folder_of(current), *newest}
    if before is not None and before.is_relative_to(VERSIONS):
        protected.add(_folder_of(before))
    for folder in folders:
        if folder not in protected and not _discard(folder):
            print(f'{folder.name} could not be removed yet: it is marked, and is never used.')


def _discard(folder: Path) -> bool:
    """Removes a folder that is not kept any more, and says True when it is gone. The folder is marked
    unfinished before its first file goes, and the mark goes only when it is gone. So a cut at any point,
    or an error, leaves a marked folder, which is never a target and which the next run removes."""
    mark = VERSIONS / (folder.name + UNFINISHED)
    mark.touch()
    _sync_file(mark)
    try:
        _remove(folder)
    except OSError:
        return False
    mark.unlink()
    _sync(VERSIONS)
    return True


def _remove(folder: Path) -> None:
    """Removes a folder one entry at a time, each folder after what it holds. A cut after any entry leaves the
    folder part gone: that is the state `_discard` marks, and the test cuts here."""
    if not folder.exists():
        return
    for top, dirs, files in os.walk(folder, topdown=False):
        for name in [*files, *dirs]:
            path = Path(top) / name
            if path.is_dir() and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink()
            _break_at('prune')
    folder.rmdir()


def _marked(program: Path) -> bool:
    """True when the folder of this version is marked unfinished: it is part gone, or was not made whole."""
    if not program.is_relative_to(VERSIONS):
        return False
    return (VERSIONS / (_folder_of(program).name + UNFINISHED)).exists()


def _starts(program: Path) -> bool:
    """The program starts: what a version must do before `back` may move the link to it. It is asked for
    `--help`, not `--version`: a version from before `--version` existed (0.2.288) exits 2 on that. `--help`
    only prints the usage: it starts no hub, opens no port and writes no file, and a program that cannot
    start (an import that fails) exits 1."""
    try:
        said = subprocess.run(
            [str(program), '--help'], capture_output=True, text=True, cwd=program.parent, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return said.returncode == 0


def _build(work: Path, version: str, tree: Path) -> Path:
    # Not `--no-cache`: uv build runs the build backend every time (a new commit gives a new version, tested),
    # and the cache is what lets the build run offline, where the real-uv tests need it to.
    _uv('build', '--wheel', '--out-dir', str(work / 'out'), cwd=tree)
    found = list((work / 'out').glob('kairos-*.whl'))
    if len(found) != 1 or version.partition('+')[2] not in found[0].name:
        raise Stop(f'The build did not make the wheel of {version}: found {[f.name for f in found]}.')
    _only_tracked(found[0], tree)
    return found[0]


def _only_tracked(wheel: Path, tree: Path) -> None:
    """The wheel holds only files that git tracks. A file that is only excluded in .git/info/exclude is not
    left out by the build, so it is refused here."""
    tracked = {
        line.removeprefix('src/') for line in _git('ls-files', '--', 'src/kairos', cwd=tree).splitlines()
    }
    with zipfile.ZipFile(wheel) as zipped:
        shipped = {
            name for name in zipped.namelist() if name.startswith('kairos/') and not name.endswith('/')
        }
    extra = sorted(shipped - tracked)
    if extra:
        raise Stop(
            'The build holds files that git does not track, so nothing was installed: '
            + ', '.join(extra[:5])
            + (' and more' if len(extra) > 5 else '')
        )


def _must_be_main(head: str) -> None:
    try:
        main = _git('rev-parse', '--verify', '--quiet', 'refs/remotes/origin/main^{commit}')
    except Stop:
        raise Stop('There is no origin/main to install from: run `git fetch origin` first.') from None
    if head != main:
        raise Stop(
            f'This folder is at {head[:7]}, and origin/main is at {main[:7]}. Only what is on origin/main is '
            'installed. Put the folder there: `git switch main && git merge --ff-only origin/main`.'
        )
    changed = _git('-c', 'status.showUntrackedFiles=all', 'status', '--porcelain', '--untracked-files=all')
    if changed:
        raise Stop(
            'This folder is not clean. Only a commit that is on origin/main is installed, so commit or take '
            'away these first, then run make install again:\n' + changed
        )


def _git(*args: str, cwd: Path = ROOT) -> str:
    try:
        done = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as failed:
        raise Stop(f'git {args[0]} failed: {failed.stderr.strip()}') from None
    return done.stdout.strip()


def _uv(*args: str, cwd: Path, env: dict[str, str] | None = None, during: str = '') -> None:
    try:
        proc = subprocess.Popen(['uv', *args], cwd=cwd, env=env)
    except FileNotFoundError:
        raise Stop('uv is not on the PATH.') from None
    if during:
        _break_at(during)
    if proc.wait():
        raise Stop(f'uv {" ".join(args[:2])} failed.')


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """One run at a time. The lock is the kernel's: a run that is cut off lets go of it."""
    STATE.mkdir(parents=True, exist_ok=True)
    STATE.chmod(0o700)
    with LOCK.open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(
                'Another make install or make back is running here. Wait until it finishes, then run this '
                'again.'
            ) from None
        yield


def _data() -> Path:
    return Path(os.environ.get('KAIROS_DATA') or Path.home() / '.kairos').expanduser()


def _restart() -> bool:
    try:
        return subprocess.run(shlex.split(RESTART)).returncode == 0
    except OSError:
        return False


def _sync(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _sync_file(path: Path) -> None:
    with path.open('rb') as handle:
        os.fsync(handle.fileno())


def _break_at(name: str) -> None:
    """A place where a cut-off run may stop. The tests stop a copy of this file here, to see what is left."""


if __name__ == '__main__':
    main(sys.argv[1:])
