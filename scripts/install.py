"""Puts this checkout of Kairos on this machine, or puts back the version before it.

`install`: the folder must be clean and exactly at origin/main, and `make check` must pass. Then the data is
copied (nothing in it is changed), the version now installed is copied aside, the commit is built and
installed with the versions uv.lock names, and the hub and the runner are restarted. The copy aside is the
version before: it is let go only once the new one is in place and checked. If the install fails, the version
before is put back.

`back`: the kept version goes back in place, and the hub and the runner are restarted. The data is not
touched. A version may not read what a newer one wrote, so the copy made before the install is kept in
`~/.local/state/kairos/install/before`: restoring it is the owner's choice, and loses what came since.

A run that is cut off (a kill, a power cut) leaves a journal or a folder. The next run finds it at its start,
puts right what it can, says what it did, and names the one command for what it cannot. Only one run at a
time: a lock. Standard library only, so `back` works from any folder. Nothing here reads a key or a sign-in.
"""

import contextlib
import fcntl
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESTART = 'systemctl --user try-restart kairos-hub kairos-runner'
STATE = Path.home() / '.local' / 'state' / 'kairos' / 'install'
LOCK = STATE / 'lock'
JOURNAL = STATE / 'journal.json'  # present while an install is between its first change and its last
KEPT = STATE / 'kept' / 'kairos'  # the tool environment of the version before the one installed
NEW_KEPT = STATE / 'kept-new' / 'kairos'  # a copy of the installed version, while an install is under way
AWAY = STATE / 'away' / 'kairos'  # where back keeps the version it takes out, between its moves
BEFORE = STATE / 'before'  # copies of the data, from before each install
WHEELS = STATE / 'wheels'  # the wheels built; the receipt of the installed tool names one
COPY = (
    'import sys\n'
    'from pathlib import Path\n'
    'from kairos.backup import copy_to\n'
    'print(copy_to(Path(sys.argv[1]), Path(sys.argv[2]), 14))\n'
)
MISSING = (
    'The installed Kairos is missing or broken here, and there is no copy of the version before it. '
    'Run `make install` to install it again.'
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
        said, _missing = _recover()
        for line in said:
            print(line)
        _git('fetch', 'origin')
        head = _git('rev-parse', 'HEAD')
        short = head[:7]
        _must_be_main(head)
        if subprocess.run(['make', 'check'], cwd=ROOT).returncode:
            raise Stop(
                '`make check` failed, so nothing was installed. Fix what it says, then run make install '
                'again.'
            )
        BEFORE.mkdir(parents=True, exist_ok=True)
        BEFORE.chmod(0o700)
        work = Path(tempfile.mkdtemp(prefix='build-', dir=STATE))
        try:
            constraints = work / 'constraints.txt'
            _uv('export', '--locked', '--no-dev', '--no-hashes', '--no-emit-project', '--format',
                'requirements-txt', '-o', str(constraints), cwd=ROOT)  # fmt: skip
            wheel = _build(work, short)
            if (_data() / 'kairos.sqlite').is_file():
                _uv('run', '--locked', 'python', '-c', COPY, str(_data()), str(BEFORE), cwd=ROOT)
            _swap_in(wheel, constraints, short)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        installed = _version_of(tool_dir())
        kept = _version_of(KEPT) if KEPT.exists() else None
        _break_at('restart')
        restarted = _restart()
        JOURNAL.unlink(missing_ok=True)
        print(
            f'Installed Kairos {installed}. The version before it, {kept or "none"}, is kept: '
            '`make back` puts it back.'
        )
        if not restarted:
            raise Stop(
                'Kairos is installed, but the restart did not work: start the hub and the runner by hand.'
            )


def back() -> None:
    with _locked():
        said, missing = _recover()
        for line in said:
            print(line)
        if missing:
            raise Stop(MISSING)
        if said:
            return  # what was put right is what was asked for: going back further is a second command
        if not KEPT.exists():
            raise Stop('Nothing is kept to go back to: no install of this kind has been made here.')
        tool = tool_dir()
        was = _version_of(tool) if tool.exists() else None
        _swap(tool)
        now = _version_of(tool)
        restarted = _restart()
        print(
            f'Back to Kairos {now}, from {was or "nothing"}. The data is as it is now, and is not restored: '
            'an older version may not read what a newer one wrote. A copy from before the last install is in '
            f'{BEFORE}; restoring it loses what came after it.'
        )
        if not restarted:
            raise Stop(
                f'Back to Kairos {now}, but the restart did not work: start the hub and the runner by hand.'
            )


def _recover() -> tuple[list[str], bool]:
    """Puts right what an earlier run left unfinished. Returns what it did, and whether the installed Kairos
    is missing with nothing to put back."""
    said: list[str] = []
    missing = False
    changed = False
    for leftover in STATE.glob('build-*'):
        shutil.rmtree(leftover, ignore_errors=True)
    for leftover in BEFORE.glob('tmp*'):  # a copy of the data that was cut off
        shutil.rmtree(leftover, ignore_errors=True)
    if AWAY.exists():
        _swap(tool_dir())
        changed = True
        said.append(
            f'An earlier `make back` did not finish. It is finished now: {_version_of(tool_dir())} is in '
            'place.'
        )
    if JOURNAL.exists():
        journal = json.loads(JOURNAL.read_text())
        tool = tool_dir()
        if journal['step'] == 'copy':  # the copy of the installed version was cut off: nothing had changed
            shutil.rmtree(NEW_KEPT, ignore_errors=True)
            JOURNAL.unlink()
            said.append(
                'An earlier install stopped while it copied the version it replaces. Nothing was changed.'
            )
        elif _commit_of(tool) == journal['commit']:  # installed and checked; only the last steps were missed
            _retire()
            JOURNAL.unlink()
            changed = True
            said.append(f'An earlier install of {journal["commit"]} did not finish. It is finished now.')
        elif NEW_KEPT.exists():  # the install was cut off: the version it replaced is put back from its copy
            if tool.exists():
                shutil.rmtree(tool)
            shutil.move(NEW_KEPT, tool)
            JOURNAL.unlink()
            changed = True
            said.append(
                f'An earlier install did not finish. The version it replaced, {_version_of(tool)}, is back '
                'in place.'
            )
        else:
            JOURNAL.unlink()
            missing = True
    if changed and not _restart():
        said.append('The restart did not work: start the hub and the runner by hand.')
    return said, missing


def _swap_in(wheel: Path, constraints: Path, short: str) -> None:
    """Copies the installed version aside, installs the wheel in its place, and checks it. If that fails, the
    copy is put back. The version before the one before is let go only after the new one is checked."""
    tool = tool_dir()
    had = tool.exists()
    copied = False
    try:
        if had:
            _journal('copy', short)
            _break_at('copy')
            shutil.rmtree(NEW_KEPT, ignore_errors=True)
            NEW_KEPT.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(tool, NEW_KEPT, symlinks=True)
            copied = True
            _break_at('copied')
        _journal('uv', short)
        _uv('tool', 'install', '--force', '-c', str(constraints), str(wheel), cwd=ROOT, during='uv-running')
        _break_at('uv-done')
        if _commit_of(tool) != short:
            raise Stop(f'The installed version is {_version_of(tool) or "none"}, not the commit {short}.')
    except BaseException as failed:
        back_in = _put_back(tool, had, copied)
        JOURNAL.unlink(missing_ok=True)
        if isinstance(failed, Stop):
            raise Stop(f'The install failed. {failed} {back_in}') from None
        raise
    _break_at('retire')
    _retire()


def _put_back(tool: Path, had: bool, copied: bool) -> str:
    if not had:
        return 'There was no version before it to put back.'
    if not copied:
        shutil.rmtree(NEW_KEPT, ignore_errors=True)
        return 'The version before it is still in place.'
    if tool.exists():
        shutil.rmtree(tool)
    shutil.move(NEW_KEPT, tool)
    return 'The version before it is in place again.'


def _retire() -> None:
    """The version before the one installed is the one kept now. The one kept before goes only here, once the
    new one is in place and checked."""
    if NEW_KEPT.exists():
        if KEPT.exists():
            shutil.rmtree(KEPT)
        KEPT.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(NEW_KEPT, KEPT)
        with contextlib.suppress(OSError):
            NEW_KEPT.parent.rmdir()


def _swap(tool: Path) -> None:
    """The moves of back: the installed version to away, the kept one in place, the away one kept. Each step
    is told by the folders that are there, so a back that was cut off is finished from where it stopped."""
    if AWAY.exists():  # an earlier back stopped between its moves
        if KEPT.exists() and tool.exists():
            raise Stop(
                f'Three folders hold versions: {tool}, {KEPT} and {AWAY}. Nothing was changed. Look at them, '
                'and move one of the two that are not the one you want out of the way.'
            )
        if KEPT.exists():
            shutil.move(KEPT, tool)
            _break_at('back-in')
        elif not tool.exists():
            raise Stop(
                f'{AWAY} holds the version that was in place, and {tool} is missing: move {AWAY} to {tool}.'
            )
    else:
        if not KEPT.exists():
            raise Stop('Nothing is kept to go back to.')
        if tool.exists():
            AWAY.parent.mkdir(parents=True, exist_ok=True)  # a rename, not a copy: the same folder tree
            shutil.move(tool, AWAY)
            _break_at('back-away')
        shutil.move(KEPT, tool)
        _break_at('back-in')
    if AWAY.exists():
        shutil.move(AWAY, KEPT)


def _journal(step: str, short: str) -> None:
    """Writes where the install is, so that a run cut off after this point is found and put right."""
    partial = JOURNAL.with_name('journal.partial')
    with partial.open('w') as out:
        out.write(json.dumps({'step': step, 'commit': short}))
        out.flush()
        os.fsync(out.fileno())
    os.replace(partial, JOURNAL)
    _sync(STATE)


def _sync(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _build(work: Path, short: str) -> Path:
    _uv('build', '--wheel', '--no-cache', '--out-dir', str(work / 'out'), cwd=ROOT)
    found = list((work / 'out').glob('kairos-*.whl'))
    if len(found) != 1 or short not in found[0].name:
        raise Stop(f'The build did not make the wheel of {short}.')
    _only_tracked(found[0])
    WHEELS.mkdir(parents=True, exist_ok=True)
    final = WHEELS / found[0].name
    shutil.move(found[0], final)  # kept: the receipt of the installed tool names it
    return final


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


def _uv(*args: str, cwd: Path, during: str = '') -> None:
    try:
        proc = subprocess.Popen(['uv', *args], cwd=cwd)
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


def tool_dir() -> Path:
    """Where uv keeps the installed kairos: the same place its own command uses."""
    done = subprocess.run(['uv', 'tool', 'dir'], capture_output=True, text=True, check=True)
    return Path(done.stdout.strip()) / 'kairos'


def _version_of(env: Path) -> str | None:
    for meta in env.glob('lib/python*/site-packages/kairos-*.dist-info/METADATA'):
        for line in meta.read_text().splitlines():
            if line.startswith('Version: '):
                return line.removeprefix('Version: ').strip()
    return None


def _commit_of(env: Path) -> str:
    """The commit in the installed version, or '' when there is none."""
    return (_version_of(env) or '').partition('+')[2].partition('.')[0]


def _restart() -> bool:
    try:
        return subprocess.run(shlex.split(RESTART)).returncode == 0
    except OSError:
        return False


def _break_at(name: str) -> None:
    """A place where a cut-off run may stop. The tests stop a copy of this file here, to see what is left."""


if __name__ == '__main__':
    main(sys.argv[1:])
