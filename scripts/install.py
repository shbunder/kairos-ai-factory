"""Puts this checkout of Kairos on this machine, or puts back the version before it.

Each version has a tool folder of its own, made at its final path under
`~/.local/state/kairos/install/versions` and never written to again once it is checked. The hub and the runner
start `~/.local/bin/kairos`, a link into one of those folders. Changing that link is the only step that
changes what runs: one atomic rename.

`install`: the folder must be clean and exactly at origin/main, and `make check` must pass. Then the data is
copied (nothing in it is changed), and the commit is built with the versions uv.lock names into a new folder.
The new folder is checked (`kairos --version` gives the commit, and the hub can be imported). Only then is the
link moved to it, and the hub and the runner are restarted. The folder the link pointed to is the version
before: `back` moves the link back to it.

`back`: the link moves to the version before the one in use, and the hub and the runner are restarted. The
data is not touched. A version may not read what a newer one wrote, so the copy made before each install is
kept in `~/.local/state/kairos/install/before`: restoring it is the owner's choice, and loses what came since.

A run that is cut off (a kill, a power cut) leaves at most a folder marked as unfinished, and nothing that
runs has changed: the link moves last. The next run removes such a folder and says so. Only one run at a time:
a lock. Standard library only, so `back` works from any folder. Nothing here reads a key or a sign-in.
"""

import contextlib
import fcntl
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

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
        if argv == ['install']:
            install()
        elif argv == ['back']:
            back()
        else:
            raise Stop('Use: install, or back.')
    except Stop as stop:
        print(stop, file=sys.stderr)
        sys.exit(1)


def install() -> None:
    with _locked():
        _tidy()
        _git('fetch', 'origin')
        head = _git('rev-parse', 'HEAD')
        _must_be_main(head)
        if subprocess.run(['make', 'check'], cwd=ROOT).returncode:
            raise Stop(
                '`make check` failed, so nothing was installed. Fix what it says, then run make install '
                'again.'
            )
        version = f'0.2.{_git("rev-list", "--count", "HEAD")}+{head[:7]}'
        BEFORE.mkdir(parents=True, exist_ok=True)
        BEFORE.chmod(0o700)
        work = Path(tempfile.mkdtemp(prefix='build-', dir=STATE))
        try:
            constraints = work / 'constraints.txt'
            _uv('export', '--locked', '--no-dev', '--no-hashes', '--no-emit-project', '--format',
                'requirements-txt', '-o', str(constraints), cwd=ROOT)  # fmt: skip
            wheel = _build(work, version)
            _break_at('data')
            if (_data() / 'kairos.sqlite').is_file():
                _uv('run', '--locked', 'python', '-c', COPY, str(_data()), str(BEFORE), cwd=ROOT)
            target = _make_version(wheel, constraints, version)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        before = _in_use()  # the version in use now: the one before the new one, whatever kind it is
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
        shutil.rmtree(folder, ignore_errors=True)
        marker.unlink(missing_ok=True)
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
    for mark in VERSIONS.glob(f'*{UNFINISHED}'):
        shutil.rmtree(VERSIONS / mark.name.removesuffix(UNFINISHED), ignore_errors=True)
        mark.unlink(missing_ok=True)
        said.append(f'An earlier install did not finish. Its unfinished folder is removed: {mark.name}.')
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
        if folder not in protected:
            shutil.rmtree(folder, ignore_errors=True)


def _build(work: Path, version: str) -> Path:
    _uv('build', '--wheel', '--no-cache', '--out-dir', str(work / 'out'), cwd=ROOT)
    found = list((work / 'out').glob('kairos-*.whl'))
    if len(found) != 1 or version.partition('+')[2] not in found[0].name:
        raise Stop(f'The build did not make the wheel of {version}: found {[f.name for f in found]}.')
    _only_tracked(found[0])
    return found[0]


def _only_tracked(wheel: Path) -> None:
    """The wheel holds only files that git tracks. A file that is only excluded in .git/info/exclude is not
    left out by the build, so it is refused here."""
    tracked = {line.removeprefix('src/') for line in _git('ls-files', '--', 'src/kairos').splitlines()}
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


def _git(*args: str) -> str:
    try:
        done = subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True, check=True)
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
