"""Puts this checkout of Kairos on this machine, or puts back the version before it.

`install`: the folder must be exactly at origin/main with nothing changed, and `make check` must pass. Then
the data is copied (nothing in it is changed), the version that is installed now is moved aside and kept,
the commit is built and installed with the versions uv.lock names, and the hub and the runner are restarted.
If anything fails before the restart, the version that was there is put back.

`back`: the kept version is put back in place, and the hub and the runner are restarted. The data is not
touched. A version may not read what a newer one wrote, so the copy made before the install is kept in
`~/.local/state/kairos/install/before`: restoring it is the owner's choice, and loses what came since.

Standard library only, so `back` works from any folder. `INSTALL_RESTART` replaces the restart command,
for the tests. It is not a KAIROS name, so no session is given it. Nothing here reads a key or a sign-in.
"""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESTART = 'systemctl --user try-restart kairos-hub kairos-runner'
STATE = Path.home() / '.local' / 'state' / 'kairos' / 'install'
KEPT = STATE / 'kept' / 'kairos'  # the tool environment of the version before the one installed
AWAY = STATE / 'away'  # where `back` keeps the one it takes out, for the moment it takes to put the other in
BEFORE = STATE / 'before'  # copies of the data, from before each install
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
        print(f'Not done: {stop}', file=sys.stderr)
        sys.exit(1)


def install() -> None:
    _git('fetch', 'origin')
    head = _git('rev-parse', 'HEAD')
    short = head[:7]
    _must_be_main(head)
    checked = subprocess.run(['make', 'check'], cwd=ROOT)
    if checked.returncode:
        raise Stop(
            '`make check` failed, so nothing was installed. Fix what it says, then run make install again.'
        )
    BEFORE.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='build-', dir=STATE))
    try:
        constraints = work / 'constraints.txt'
        _uv('export', '--locked', '--no-dev', '--no-hashes', '--no-emit-project', '--format',
            'requirements-txt', '-o', str(constraints), cwd=ROOT)  # fmt: skip
        wheel = _build(work, short)
        data = _data()
        if (data / 'kairos.sqlite').is_file():
            _uv('run', '--locked', 'python', '-c', COPY, str(data), str(BEFORE), cwd=ROOT)
        _swap_in(wheel, constraints, short)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    installed = _version_of(tool_dir())
    kept = _version_of(KEPT) if KEPT.exists() else None
    _restart()
    print(
        f'Installed Kairos {installed}. The version before it, {kept or "none"}, is kept: '
        '`make back` puts it back.'
    )


def back() -> None:
    if not KEPT.exists():
        raise Stop('Nothing is kept to go back to: no install of this kind has been made here.')
    if AWAY.exists():
        raise Stop(f'{AWAY} is there from an install that did not finish. Look at it before going on.')
    tool = tool_dir()
    was = _version_of(tool) if tool.exists() else None
    if tool.exists():
        shutil.move(tool, AWAY)
    shutil.move(KEPT, tool)
    if AWAY.exists():
        shutil.move(AWAY, KEPT)
    _restart()
    print(
        f'Back to Kairos {_version_of(tool)}, from {was or "nothing"}. The data is as it is now. A copy from '
        f'before the last install is in {BEFORE}; restoring it loses what came after it.'
    )


def _swap_in(wheel: Path, constraints: Path, short: str) -> None:
    """Moves the installed version aside, installs the wheel, and puts the old one back if that fails."""
    tool = tool_dir()
    if KEPT.exists():
        shutil.rmtree(KEPT)  # the one before the one before: code that git has, not data
    previous = None
    if tool.exists():
        KEPT.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(tool, KEPT)
        previous = KEPT
    try:
        _uv('tool', 'install', '--force', '-c', str(constraints), str(wheel), cwd=ROOT)
        got = _version_of(tool)
        if not got or got.partition('+')[2].partition('.')[0] != short:
            raise Stop(f'The installed version is {got}, not the commit {short}.')
    except (Stop, subprocess.CalledProcessError, OSError) as failed:
        if tool.exists():
            shutil.rmtree(tool)
        if previous is not None:
            shutil.move(previous, tool)
        raise Stop(f'The install failed, and the version before it is in place again. {failed}') from None
    if previous is not None and not any(KEPT.parent.iterdir()):
        KEPT.parent.rmdir()


def _build(work: Path, short: str) -> Path:
    _uv('build', '--wheel', '--no-cache', '--out-dir', str(work / 'out'), cwd=ROOT)
    found = list((work / 'out').glob('kairos-*.whl'))
    if len(found) != 1 or short not in found[0].name:
        raise Stop(f'The build did not make the wheel of {short}.')
    final = STATE / 'wheels' / found[0].name
    final.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(found[0], final)  # kept: the receipt of the installed tool names it
    return final


def _must_be_main(head: str) -> None:
    try:
        main = _git('rev-parse', '--verify', 'origin/main')
    except subprocess.CalledProcessError:
        raise Stop('There is no origin/main to install from.') from None
    if head != main:
        raise Stop(
            f'This folder is at {head[:7]}, and origin/main is at {main[:7]}. Only what is on origin/main is '
            'installed. Put the folder there: `git switch main && git merge --ff-only origin/main`.'
        )
    changed = _git('status', '--porcelain')
    if changed:
        raise Stop(
            'This folder is not clean. Only a commit that is on origin/main is installed, so commit or take '
            'away these first, then run make install again:\n' + changed
        )


def _git(*args: str) -> str:
    try:
        done = subprocess.run(
            ['git', '-C', str(ROOT), *args], capture_output=True, text=True, check=True
        )  # fmt: skip
    except subprocess.CalledProcessError as failed:
        raise Stop(f'git {args[0]} failed: {failed.stderr.strip()}') from None
    return done.stdout.strip()


def _uv(*args: str, cwd: Path) -> None:
    try:
        subprocess.run(['uv', *args], cwd=cwd, check=True)
    except FileNotFoundError:
        raise Stop('uv is not on the PATH.') from None
    except subprocess.CalledProcessError:
        raise Stop(f'uv {args[0]} failed.') from None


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


def _restart() -> None:
    command = shlex.split(os.environ.get('INSTALL_RESTART') or RESTART)
    if subprocess.run(command).returncode:
        print('The restart did not work: start the hub and the runner by hand.', file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1:])
