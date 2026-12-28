"""`make install` and `make back`, run on a copy of this repository in the test's own folder.

Nothing here reaches the live install: the home folder, the tool folders and the data are in the test's
folder,
`make check` is a stand-in that writes outside the copy, and the restart of the services is a stand-in that
writes a line to a file. The copy's `scripts/install.py` is changed in the test's folder only: its restart
command is the stand-in, and a run can be cut off at a named place (a kill of the whole process group, as a
power cut would). `uv` is a fake that writes only in the test's folders.

The real-`uv` tests (`test_real_uv_...`) run in `make check` whenever this machine has a uv and a uv cache
that can serve them offline: they read the locked packages and the build backend from that cache, with
`UV_OFFLINE=1`, and write only in the test's own folders (and in uv's cache, as uv does). A machine whose
cache cannot serve them skips them, and the skip says why.
"""

import fcntl
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest
from conftest import commit_led_by_zero

from kairos import __version__ as running_version
from kairos.store import Store

TOP = Path(__file__).resolve().parent.parent
REAL_UV = shutil.which('uv')  # taken at import, before any test changes the path
# the cache of this machine, read by the real uv: `UV_CACHE_DIR`, else uv's default, from the real home
_CACHE_HOME = os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
REAL_CACHE = Path(os.environ.get('UV_CACHE_DIR') or Path(_CACHE_HOME) / 'uv')
REAL_FILES = ['pyproject.toml', 'uv.lock', 'build_version.py', 'README.md']
# the fake uv: it logs each call with the uv folders it was given, and makes a tool folder like uv does
FAKE_UV = r"""#!__PY__
import json, os, shutil, subprocess, sys, zipfile
from pathlib import Path

args = sys.argv[1:]
with Path(os.environ['FAKE_LOG']).open('a') as log:
    seen = {'args': args, 'tools': os.environ.get('UV_TOOL_DIR'), 'bin': os.environ.get('UV_TOOL_BIN_DIR')}
    log.write(json.dumps(seen) + '\n')
if args[0] == 'export':
    Path(args[args.index('-o') + 1]).write_text('aiofile==3.14.0\n')
elif args[0] == 'build':
    out = Path(args[args.index('--out-dir') + 1])
    out.mkdir(parents=True, exist_ok=True)
    said = subprocess.run(
        [sys.executable, '-B', '-c', 'from build_version import version; print(version())'],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    with zipfile.ZipFile(out / f'kairos-{said}-py3-none-any.whl', 'w') as wheel:
        for path in sorted(Path('src/kairos').rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts:
                wheel.write(path, path.relative_to('src').as_posix())
elif args[:2] == ['tool', 'install']:
    if os.environ.get('FAKE_UV_FAIL') == 'install':
        sys.exit(1)
    tools, bins = Path(os.environ['UV_TOOL_DIR']), Path(os.environ['UV_TOOL_BIN_DIR'])
    env = tools / 'kairos'
    shutil.rmtree(env, ignore_errors=True)
    version = Path(args[-1]).name.split('-')[1]
    if os.environ.get('FAKE_UV_WRONG'):
        version = '0.2.999+0000000'
    dist = env / 'lib' / 'python3.12' / 'site-packages' / f'kairos-{version}.dist-info'
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'METADATA').write_text(f'Metadata-Version: 2.4\nName: kairos\nVersion: {version}\n')
    (env / 'bin').mkdir(exist_ok=True)
    kairos = env / 'bin' / 'kairos'
    program = (
        '#!__PY__\nimport sys\nif sys.argv[1:] == ["--version"]:\n'
        '    print("kairos VERSION")\n    sys.exit(0)\n'
        'if sys.argv[1:] == ["--help"]:\n    print("usage: kairos")\n    sys.exit(0)\nsys.exit(2)\n'
    )
    kairos.write_text(program.replace('__PY__', sys.executable).replace('VERSION', version))
    kairos.chmod(0o755)
    if os.environ.get('FAKE_UV_NOHUB'):
        (env / 'bin' / 'python').write_text('#!/bin/sh\nexit 1\n')
        (env / 'bin' / 'python').chmod(0o755)
    else:
        shim = '#!/bin/sh\nPYTHONPATH=__SRC__ exec __PY__ "$@"\n'.replace('__PY__', sys.executable)
        (env / 'bin' / 'python').write_text(shim)  # its __SRC__ is set when the fake is written
        (env / 'bin' / 'python').chmod(0o755)
    bins.mkdir(parents=True, exist_ok=True)
    (bins / 'kairos').unlink(missing_ok=True)
    (bins / 'kairos').symlink_to(kairos)
    pins = args[args.index('-c') + 1]
    (env / 'pins.txt').write_text(Path(pins).read_text())
elif args[0] == 'run':
    rest = args[args.index('python') + 1 :]
    sys.exit(subprocess.run([sys.executable, *rest]).returncode)
else:
    sys.exit(2)
"""

STAND_IN_RESTART = """import sys
from pathlib import Path
log = Path(sys.argv[1])
with log.open('a') as out:
    out.write('restart\\n')
sys.exit(3 if (log.parent / 'restart-fails').exists() else 0)
"""

HOOK = 'def _break_at(name: str) -> None:\n'
# where a run can be cut off: before the link moves, the cut leaves the version in use as it was
POINTS = ('data', 'wheel', 'uv-running', 'uv-done', 'checked', 'switch', 'restart')
BEFORE_THE_SWITCH = POINTS[:-1]
UNFINISHED_POINTS = ('wheel', 'uv-running', 'uv-done', 'checked')  # a folder marked unfinished is left


def _git(work: Path, *args: str) -> str:
    done = subprocess.run(
        ['git', '-C', str(work), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _commit(work: Path, name: str, push: bool = True) -> None:
    """A commit on main; pushed, it is on origin/main, which is what the install takes."""
    (work / name).write_text(name + '\n')
    _git(work, 'add', name)
    _git(work, 'commit', '-m', f'KAI-202 {name}')
    if push:
        _git(work, 'push', 'origin', 'main')


def _copy_repo(dest: Path, files: list[str] | None) -> None:
    """The files of the copy: a small stand-in package, or the files a real build reads."""
    if files is None:
        for name in ('build_version.py', 'pyproject.toml', 'uv.lock'):
            shutil.copy(TOP / name, dest / name)
        shutil.copytree(TOP / 'scripts', dest / 'scripts')
        (dest / 'src' / 'kairos').mkdir(parents=True)
        (dest / 'src' / 'kairos' / '__init__.py').write_text('"""the copy"""\n')
        return
    for name in files:
        shutil.copy(TOP / name, dest / name)


def _check_stub(tmp: Path) -> str:
    """The stand-in for make check: it notes the folder it runs in, runs `move` when a test put one there (a
    pull in the owner's folder while the check runs), and fails when a test put `failing` there."""
    return (
        'check:\n'
        f'\tpwd >> {tmp}/checks.log\n'
        f'\tif [ -f {tmp}/move ]; then sh {tmp}/move; fi\n'
        f'\ttest ! -f {tmp}/failing\n\n'
    )


def _checked_in(world: dict[str, Path | str]) -> list[Path]:
    """The folders make check ran in, one line for each run."""
    return [Path(line) for line in (Path(world['tmp']) / 'checks.log').read_text().splitlines()]


def _restart_command(tmp: Path) -> str:
    """The command the copy's install runs in place of the restart of the services: a stand-in that logs."""
    stand_in = tmp / 'restart.py'
    stand_in.write_text(STAND_IN_RESTART)
    return shlex.join([sys.executable, str(stand_in), str(tmp / 'restart.log')])


def _with_restart(work: Path, restart: str) -> str:
    """Puts the stand-in for the restart into the copy's install, and returns the script as it now reads."""
    script = work / 'scripts' / 'install.py'
    text = script.read_text()
    text = text.replace(
        "RESTART = 'systemctl --user try-restart kairos-hub kairos-runner'", f'RESTART = {restart!r}', 1
    )
    script.write_text(text)
    return text


def _setup_repo(work: Path, origin: Path) -> None:
    _git(work, 'init', '-b', 'main')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-m', 'KAI-202 the copy')
    subprocess.run(['git', 'init', '--bare', '-b', 'main', str(origin)], check=True, capture_output=True)
    _git(work, 'remote', 'add', 'origin', str(origin))
    _git(work, 'push', 'origin', 'main')


@pytest.fixture
def world(own_folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path | str]:
    """A copy of the repository with its own origin, a fake `uv` first on the PATH, and its folders."""
    work, origin, bin_dir = tmp_path / 'work', tmp_path / 'origin.git', tmp_path / 'bin'
    work.mkdir()
    _copy_repo(work, None)
    real = (TOP / 'Makefile').read_text()
    stub = _check_stub(tmp_path)
    (work / 'Makefile').write_text(stub + real[real.index('install: ##') :])
    (work / '.gitignore').write_text('__pycache__/\n')
    clean = _with_restart(work, _restart_command(tmp_path))
    _setup_repo(work, origin)
    bin_dir.mkdir()
    uv = bin_dir / 'uv'
    uv.write_text(FAKE_UV.replace('__PY__', sys.executable).replace('__SRC__', str(TOP / 'src')))
    uv.chmod(0o755)
    data = tmp_path / 'data'
    Store(data).close()
    monkeypatch.setenv('PATH', f'{bin_dir}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('KAIROS_DATA', str(data))
    monkeypatch.setenv('FAKE_LOG', str(tmp_path / 'uv.log'))
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE', '1')
    for name in ('FAKE_UV_FAIL', 'FAKE_UV_WRONG', 'FAKE_UV_NOHUB'):
        monkeypatch.delenv(name, raising=False)
    assert Path.home() == own_folder, 'the home folder must be the test folder'
    return {'work': work, 'tmp': tmp_path, 'data': data, 'home': own_folder, 'clean': clean}


def _arm(world: dict[str, Path | str], point: str | None) -> None:
    """Makes the copy's install stop, its whole process group killed, at `point`; None takes that away."""
    text = str(world['clean'])
    if point:
        text = text.replace(
            HOOK, HOOK + f'    if name == {point!r}:\n        os.killpg(os.getpgid(0), 9)\n', 1
        )
    work = Path(world['work'])
    (work / 'scripts' / 'install.py').write_text(text)
    _git(work, 'add', 'scripts/install.py')
    if subprocess.run(['git', '-C', str(work), 'diff', '--cached', '--quiet']).returncode:
        _git(work, 'commit', '-m', 'KAI-202 the stand-in for the cut')
        _git(work, 'push', 'origin', 'main')


def _make(world: dict[str, Path | str], target: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['make', target],
        cwd=world['work'],
        capture_output=True,
        text=True,
        start_new_session=True,
        env=dict(os.environ, **env),
    )


def _out(done: subprocess.CompletedProcess[str]) -> str:
    return done.stdout + done.stderr


def _home(world: dict[str, Path | str]) -> Path:
    return Path(world['home'])


def _link(world: dict[str, Path | str]) -> Path:
    return _home(world) / '.local' / 'bin' / 'kairos'


def _state(world: dict[str, Path | str]) -> Path:
    return _home(world) / '.local' / 'state' / 'kairos' / 'install'


def _in_use(world: dict[str, Path | str]) -> Path | None:
    """The program the link points to, as the hub and the runner start it."""
    link = _link(world)
    return Path(os.readlink(link)) if link.is_symlink() else None


def _running(world: dict[str, Path | str]) -> str:
    """What the link starts says when asked its version: the version the hub and the runner run."""
    done = subprocess.run([str(_link(world)), '--version'], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _expected(work: Path) -> str:
    count = _git(work, 'rev-list', '--count', 'HEAD')
    return f'kairos 0.2.{count}+g{_git(work, "rev-parse", "--short=7", "HEAD")}'


def _versions(world: dict[str, Path | str]) -> list[str]:
    folder = _state(world) / 'versions'
    if not folder.exists():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_dir())


def _unfinished(world: dict[str, Path | str]) -> list[str]:
    folder = _state(world) / 'versions'
    return sorted(p.name for p in folder.glob('*.unfinished')) if folder.exists() else []


def _restarts(world: dict[str, Path | str]) -> int:
    log = Path(world['tmp']) / 'restart.log'
    return log.read_text().count('restart') if log.exists() else 0


def _uv_calls(world: dict[str, Path | str]) -> list[dict[str, object]]:
    log = Path(world['tmp']) / 'uv.log'
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _tool_installs(world: dict[str, Path | str]) -> list[dict[str, object]]:
    """The calls of `uv tool install`: the only step that puts a new Kairos on disk."""
    return [call for call in _uv_calls(world) if call['args'][:2] == ['tool', 'install']]  # type: ignore[index]


def _sum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _before_recorded(world: dict[str, Path | str]) -> Path | None:
    """The version before the one in use, as the folder of the one in use recorded it."""
    program = _in_use(world)
    assert program is not None
    text = (program.parents[3] / 'previous').read_text().strip()
    return Path(text) if text else None


def _installed_files(world: dict[str, Path | str]) -> list[str]:
    """The files in the wheel of the version in use: what was built for it."""
    program = _in_use(world)
    assert program is not None
    (wheel,) = (program.parents[3] / 'wheel').glob('*.whl')
    with zipfile.ZipFile(wheel) as zipped:
        return zipped.namelist()


def _commit_and_install(world: dict[str, Path | str], name: str) -> str:
    """Commits and installs; returns what the link starts says afterwards."""
    _commit(Path(world['work']), name)
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    return _running(world)


def test_a_folder_that_is_not_clean_is_refused(world: dict[str, Path | str]) -> None:
    (Path(world['work']) / 'build_version.py').write_text('# changed by hand\n')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'not clean' in _out(done)
    assert not (Path(world['tmp']) / 'checks.log').exists(), 'the check must not run for an unclean folder'
    assert not _tool_installs(world) and _in_use(world) is None


def test_a_file_that_is_not_shown_by_git_settings_still_refuses_the_install(
    world: dict[str, Path | str],
) -> None:
    work = Path(world['work'])
    _git(work, 'config', 'status.showUntrackedFiles', 'no')
    (work / 'stray.txt').write_text('left here\n')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'stray.txt' in _out(done) and 'not clean' in _out(done)
    assert not (Path(world['tmp']) / 'checks.log').exists()


def test_only_what_is_on_origin_main_is_installed(world: dict[str, Path | str]) -> None:
    _commit(Path(world['work']), 'not-pushed.txt', push=False)
    done = _make(world, 'install')
    assert done.returncode != 0 and 'origin/main is at' in _out(done)
    assert not (Path(world['tmp']) / 'checks.log').exists()
    assert not _tool_installs(world) and _in_use(world) is None


def test_a_local_branch_named_origin_main_does_not_stand_for_origin_main(
    world: dict[str, Path | str],
) -> None:
    work = Path(world['work'])
    _commit(work, 'not-pushed.txt', push=False)
    _git(work, 'branch', 'origin/main')  # a local branch with the same name, at the unpushed commit
    done = _make(world, 'install')
    assert done.returncode != 0 and 'origin/main is at' in _out(done)
    assert not _tool_installs(world)


def test_a_detached_checkout_exactly_at_origin_main_is_installed(world: dict[str, Path | str]) -> None:
    _git(Path(world['work']), 'checkout', '--detach', 'origin/main')
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert _running(world) == _expected(Path(world['work']))


def test_the_check_runs_first_and_its_failure_installs_nothing(world: dict[str, Path | str]) -> None:
    (Path(world['tmp']) / 'failing').write_text('')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'nothing was installed' in _out(done)
    assert (Path(world['tmp']) / 'checks.log').exists()
    assert _uv_calls(world) == [], 'no uv step may run before the check passes'
    assert _in_use(world) is None and _restarts(world) == 0


def test_the_check_runs_in_a_folder_of_its_own_that_goes_also_after_a_failure(
    world: dict[str, Path | str],
) -> None:
    work = Path(world['work'])
    (Path(world['tmp']) / 'failing').write_text('')
    assert _make(world, 'install').returncode != 0
    (folder,) = _checked_in(world)
    assert folder.resolve() != work.resolve() and not folder.exists(), 'the folder of the check must go'
    assert _git(work, 'worktree', 'list', '--porcelain').count('worktree ') == 1
    (Path(world['tmp']) / 'failing').unlink()
    assert _make(world, 'install').returncode == 0
    second = _checked_in(world)[1]
    assert second.resolve() != work.resolve() and not second.exists()
    assert _git(work, 'worktree', 'list', '--porcelain').count('worktree ') == 1


def test_a_pull_in_the_folder_during_the_check_does_not_change_what_is_installed(
    world: dict[str, Path | str],
) -> None:
    """The owner's folder moves to a newer commit while the check runs, as a pull from an editor does. The
    install goes on, and installs the commit it began with: in the name of the version and in its files."""
    work, tmp = Path(world['work']), Path(world['tmp'])
    began = _expected(work)
    (tmp / 'move').write_text(
        f'echo \'"""newer"""\' > {work}/src/kairos/__init__.py\n'
        f'git -C {work} -c user.name=t -c user.email=t@example.com commit -qam "KAI-403 newer"\n'
    )
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert _expected(work) != began, 'the folder moved during the check'
    assert _running(world) == began
    (wheel,) = (_in_use(world).parents[3] / 'wheel').glob('*.whl')  # type: ignore[union-attr]
    with zipfile.ZipFile(wheel) as zipped:
        assert zipped.read('kairos/__init__.py').decode() == '"""the copy"""\n', (
            'the files of the newer commit'
        )


def test_no_chromium_stops_the_install_with_its_sentence_and_changes_nothing(
    world: dict[str, Path | str],
) -> None:
    """On a machine where no Chromium starts, make check fails with the sentence of KAI-247. The install
    shows it, and stops before it changes anything: a leftover marked folder is still there, and no link,
    uv or restart."""
    work = Path(world['work'])
    real = (work / 'Makefile').read_text()
    sentence = (
        'FAILED tests/test_a.py::test_b - Failed: no Chromium that starts here: run...'  # as pytest cuts it
    )
    stand_in = f'check:\n\techo "{sentence}" >&2\n\texit 1\n\n'
    (work / 'Makefile').write_text(stand_in + real[real.index('install: ##') :])
    _git(work, 'add', 'Makefile')
    _git(work, 'commit', '-m', 'KAI-202 the stand-in for a machine with no Chromium')
    _git(work, 'push', 'origin', 'main')
    folder = _state(world) / 'versions' / '0.2.0+dead-aaaa'
    folder.mkdir(parents=True)
    marker = folder.with_name(folder.name + '.unfinished')
    marker.touch()
    done = _make(world, 'install')
    out = _out(done)
    assert done.returncode != 0 and 'no Chromium that starts here' in out, out
    assert 'Run `make browser`' in out, out
    assert 'Nothing was installed' in out
    assert folder.exists() and marker.exists() and 'did not finish' not in out
    assert _uv_calls(world) == [] and _in_use(world) is None and _restarts(world) == 0


def test_files_git_does_not_track_are_not_installed(world: dict[str, Path | str]) -> None:
    """The build is made in a checkout of the commit, so a file the owner's folder holds and git does not
    track never reaches it."""
    work = Path(world['work'])
    (work / 'src' / 'kairos' / 'stray.py').write_text('x = 1\n')
    with (work / '.git' / 'info' / 'exclude').open('a') as exclude:
        exclude.write('src/kairos/stray.py\n')  # excluded only here: not in the tree, so the tree is clean
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert 'kairos/__init__.py' in _installed_files(world)
    assert 'kairos/stray.py' not in _installed_files(world)


def test_install_starts_a_version_folder_of_its_own_and_moves_the_link(world: dict[str, Path | str]) -> None:
    work = Path(world['work'])
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert _running(world) == _expected(work)
    program = _in_use(world)
    assert program is not None and program.is_relative_to(_state(world) / 'versions')
    folder = program.parents[3]
    assert (folder / 'previous').read_text() == '', 'the first install here has no version before it'
    assert _unfinished(world) == []
    assert _restarts(world) == 1
    # uv was given the folder of this version, not uv's own: the default folders are not written
    (call,) = _tool_installs(world)
    assert call['tools'] == str(folder / 'tools') and call['bin'] == str(folder / 'bin')
    assert not (_home(world) / '.local' / 'share' / 'uv').exists()


def test_the_pins_are_the_ones_uv_lock_says(world: dict[str, Path | str]) -> None:
    assert _make(world, 'install').returncode == 0
    exports = [call['args'] for call in _uv_calls(world) if call['args'][0] == 'export']  # type: ignore[index]
    assert exports and '--locked' in exports[0]
    (call,) = _tool_installs(world)
    assert str(call['args'][call['args'].index('-c') + 1]).endswith('constraints.txt')  # type: ignore[index]
    folder = Path(str(call['tools'])).parent
    assert (folder / 'tools' / 'kairos' / 'pins.txt').read_text() == 'aiofile==3.14.0\n'


def test_install_then_back_then_install_again(world: dict[str, Path | str]) -> None:
    work = Path(world['work'])
    assert _make(world, 'install').returncode == 0
    first = _running(world)
    assert first == _expected(work)
    second = _commit_and_install(world, 'second.txt')
    assert second == _expected(work) and second != first
    done = _make(world, 'back')
    assert done.returncode == 0, _out(done)
    assert _running(world) == first
    third = _commit_and_install(world, 'third.txt')
    assert third == _expected(work)
    assert _make(world, 'back').returncode == 0
    assert _running(world) == first, 'the version in use was first: its version before is first'


def test_back_twice_goes_to_the_version_before_that(world: dict[str, Path | str]) -> None:
    work = Path(world['work'])
    assert _make(world, 'install').returncode == 0
    a = _running(world)
    _commit_and_install(world, 'b.txt')
    b = _commit_and_install(world, 'c.txt')
    assert b == _expected(work)
    assert _make(world, 'back').returncode == 0
    assert _running(world) != b
    assert _make(world, 'back').returncode == 0
    assert _running(world) == a


def test_the_first_install_from_plain_uv_is_kept_and_back_starts_it(world: dict[str, Path | str]) -> None:
    """A Kairos installed with plain uv, in its default folders, has no version folder of its own. The first
    install leaves it where it is, and back starts it again."""
    home = _home(world)
    plain = home / '.local' / 'share' / 'uv' / 'tools' / 'kairos' / 'bin' / 'kairos'
    plain.parent.mkdir(parents=True)
    plain.write_text(f'#!{sys.executable}\nimport sys\nprint("kairos 0.2.288+8acae4b")\n')
    plain.chmod(0o755)
    _link(world).parent.mkdir(parents=True, exist_ok=True)
    _link(world).symlink_to(plain)
    before = plain.read_bytes()
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert plain.read_bytes() == before, 'the plain install is not written to'
    assert f'The version before it, {plain}, is kept' in _out(done)
    assert _running(world) == _expected(Path(world['work']))
    assert _make(world, 'back').returncode == 0
    assert _in_use(world) == plain
    assert _running(world) == 'kairos 0.2.288+8acae4b'


def test_back_with_nothing_kept_is_refused_and_changes_nothing(world: dict[str, Path | str]) -> None:
    done = _make(world, 'back')
    assert done.returncode != 0 and 'Nothing is kept' in _out(done)
    assert _in_use(world) is None


def test_the_data_is_copied_before_and_never_changed(world: dict[str, Path | str]) -> None:
    data = Path(world['data']) / 'kairos.sqlite'
    assert data.is_file()
    digest = _sum(data)
    assert _make(world, 'install').returncode == 0
    assert _sum(data) == digest
    kept = _state(world) / 'before'
    assert any(kept.iterdir()), 'a copy of the data is kept before the install'
    _commit(Path(world['work']), 'second.txt')
    assert _make(world, 'install').returncode == 0
    assert _make(world, 'back').returncode == 0
    assert _sum(data) == digest, 'back never changes the data'


def test_a_restart_that_fails_is_a_failed_exit_and_the_link_has_moved(world: dict[str, Path | str]) -> None:
    (Path(world['tmp']) / 'restart-fails').write_text('')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'start the hub and the runner by hand' in _out(done)
    assert _running(world) == _expected(Path(world['work']))


def test_a_second_run_is_refused_while_one_holds_the_lock(world: dict[str, Path | str]) -> None:
    state = _state(world)
    state.mkdir(parents=True)
    with (state / 'lock').open('a') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        done = _make(world, 'install')
        assert done.returncode != 0 and 'Another make install or make back is running' in _out(done)
        assert _in_use(world) is None and not _tool_installs(world)
        back = _make(world, 'back')
        assert back.returncode != 0 and 'Another make install or make back is running' in _out(back)


def test_a_new_version_that_does_not_say_its_commit_is_not_installed(world: dict[str, Path | str]) -> None:
    assert _make(world, 'install').returncode == 0
    first = _running(world)
    _commit(Path(world['work']), 'second.txt')
    done = _make(world, 'install', FAKE_UV_WRONG='1')
    assert done.returncode != 0 and 'says' in _out(done)
    assert _in_use(world) is not None and _running(world) == first
    assert _unfinished(world) == [], 'the folder that failed is removed'


def test_a_hub_that_does_not_import_is_not_installed(world: dict[str, Path | str]) -> None:
    assert _make(world, 'install').returncode == 0
    first = _running(world)
    _commit(Path(world['work']), 'second.txt')
    done = _make(world, 'install', FAKE_UV_NOHUB='1')
    assert done.returncode != 0 and 'does not import the hub' in _out(done)
    assert _running(world) == first


def test_kairos_version_gives_the_commit() -> None:
    done = subprocess.run([sys.executable, '-m', 'kairos.cli', '--version'], capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout.strip() == f'kairos {running_version}'


def test_the_folders_kept_are_the_newest_and_the_ones_in_use_and_before(world: dict[str, Path | str]) -> None:
    names = []
    for number in range(6):
        _commit_and_install(world, f'n{number}.txt')
        names.append(_in_use(world).parents[3].name)  # type: ignore[union-attr]
    kept = _versions(world)
    assert names[-1] in kept and names[-2] in kept, 'the one in use and the one before are never deleted'
    assert names[0] not in kept, 'the oldest is let go'
    assert len(kept) <= 3 + 2


@pytest.mark.parametrize('point', POINTS)
def test_an_install_cut_off_at_any_point_leaves_the_version_in_use_running(
    world: dict[str, Path | str], point: str
) -> None:
    work = Path(world['work'])
    assert _make(world, 'install').returncode == 0
    first, before_target = _running(world), _in_use(world)
    _arm(world, point)
    _commit(work, 'second.txt')
    done = _make(world, 'install')
    assert done.returncode == -9, _out(done)
    if point in BEFORE_THE_SWITCH:
        assert _in_use(world) == before_target, 'a cut before the switch leaves the link as it was'
        assert _running(world) == first
    else:
        assert _running(world) == _expected(work), 'the switch was made before the cut'
    _arm(world, None)
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    if point in UNFINISHED_POINTS:
        assert 'did not finish' in _out(done)
    assert _unfinished(world) == [], 'an unfinished folder is removed by the next run'
    assert _running(world) == _expected(work)
    recorded = _before_recorded(world)
    assert _make(world, 'back').returncode == 0
    assert _in_use(world) == recorded


@pytest.mark.parametrize('point', ['back-switch'])
def test_a_back_cut_off_before_its_switch_leaves_the_version_in_use_running(
    world: dict[str, Path | str], point: str
) -> None:
    assert _make(world, 'install').returncode == 0
    first = _running(world)
    _commit_and_install(world, 'second.txt')
    second = _running(world)
    _arm(world, point)
    done = _make(world, 'back')
    assert done.returncode == -9, _out(done)
    assert _running(world) == second
    _arm(world, None)
    assert _make(world, 'back').returncode == 0
    assert _running(world) == first


def test_back_refuses_a_version_that_does_not_start_and_changes_nothing(world: dict[str, Path | str]) -> None:
    assert _make(world, 'install').returncode == 0
    _commit_and_install(world, 'second.txt')
    second, restarts = _in_use(world), _restarts(world)
    before = _before_recorded(world)
    assert before is not None
    before.write_text(f'#!{sys.executable}\nimport kairos_library_that_is_gone\n')  # a folder part removed
    done = _make(world, 'back')
    assert done.returncode != 0 and 'does not start' in _out(done)
    assert _in_use(world) == second and _restarts(world) == restarts


def test_a_cut_inside_the_removal_of_an_old_version_leaves_it_marked_and_back_goes_past_it(
    world: dict[str, Path | str],
) -> None:
    work = Path(world['work'])
    assert _make(world, 'install').returncode == 0
    oldest = _in_use(world).parents[3].name  # type: ignore[union-attr]  # the first install: removed by the 4th
    _commit_and_install(world, 'second.txt')
    _commit_and_install(world, 'third.txt')
    third = _running(world)
    folder = _state(world) / 'versions' / oldest
    whole = len(list(folder.rglob('*')))
    _arm(world, 'prune')
    _commit(work, 'fourth.txt')
    done = _make(world, 'install')
    assert done.returncode == -9, _out(done)
    assert _running(world) == _expected(work), 'the switch was made before the cut'
    marker = folder.with_name(oldest + '.unfinished')
    assert marker.exists() and folder.exists()
    assert len(list(folder.rglob('*'))) < whole, 'the cut came while the folder was being removed'
    _arm(world, None)
    done = _make(world, 'back')
    assert done.returncode == 0, _out(done)
    assert 'did not finish' in _out(done) and not folder.exists() and not marker.exists()
    assert _running(world) == third, 'back goes to the version before, which is whole and was kept'


# ---- the real uv: its own home and folders, the same steps ----


@functools.cache
def _offline_problem() -> str:
    """Why the real uv cannot serve these tests here, offline, or '' when it can. It runs the steps the
    install takes that need packages: the export of the lock, its resolution, and the build of the wheel."""
    if REAL_UV is None:
        return 'no uv on the PATH: the real-uv tests need one'
    if not REAL_CACHE.is_dir():
        return f'no uv cache at {REAL_CACHE}: the real-uv tests read the locked packages from it, offline'
    env = dict(os.environ, UV_CACHE_DIR=str(REAL_CACHE), UV_OFFLINE='1')
    export = ['export', '--locked', '--no-dev', '--no-hashes', '--no-emit-project']
    steps = [
        [*export, '--format', 'requirements-txt', '-o', 'req.txt'],
        ['pip', 'compile', 'req.txt', '-o', 'pinned.txt', '--quiet'],
        ['build', '--wheel', '--out-dir', 'out'],
    ]
    with tempfile.TemporaryDirectory(prefix='kai202-probe-') as folder:
        work = Path(folder)
        _copy_repo(work, REAL_FILES)
        shutil.copytree(TOP / 'src', work / 'src', ignore=shutil.ignore_patterns('__pycache__'))
        for step in steps:
            done = subprocess.run([REAL_UV or 'uv', *step], cwd=work, env=env, capture_output=True, text=True)
            if done.returncode:
                first = (done.stderr.strip().splitlines() or ['no message'])[0]
                return f'the uv cache cannot serve the real-uv tests offline, so they are skipped: {first}'
    return ''


@pytest.fixture
def real_world(own_folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path | str]:
    problem = _offline_problem()
    if problem:
        pytest.skip(problem)
    work, origin = tmp_path / 'work', tmp_path / 'origin.git'
    work.mkdir()
    _copy_repo(work, REAL_FILES)
    for folder in ('src', 'scripts'):
        shutil.copytree(TOP / folder, work / folder, ignore=shutil.ignore_patterns('__pycache__'))
    real = (TOP / 'Makefile').read_text()
    stub = _check_stub(tmp_path)
    (work / 'Makefile').write_text(stub + real[real.index('install: ##') :])
    (work / '.gitignore').write_text('__pycache__/\n.venv/\n')
    clean = _with_restart(work, _restart_command(tmp_path))
    _setup_repo(work, origin)
    data = tmp_path / 'data'
    Store(data).close()
    monkeypatch.setenv('UV_CACHE_DIR', str(REAL_CACHE))  # read offline: the packages are already in it
    monkeypatch.setenv('UV_OFFLINE', '1')
    for name in ('XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CONFIG_HOME'):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))  # the real ones are not written to
    monkeypatch.setenv('KAIROS_DATA', str(data))
    monkeypatch.delenv('PYTHONDONTWRITEBYTECODE', raising=False)
    assert Path.home() == own_folder
    return {'work': work, 'tmp': tmp_path, 'data': data, 'home': own_folder, 'clean': clean}


def _locked_pins(env: Path, lock: Path) -> list[str]:
    """The installed versions that differ from what uv.lock names. Empty: the pins are the ones it says."""
    wanted = dict(re.findall(r'name = "([^"]+)"\nversion = "([^"]+)"', lock.read_text()))
    differ = []
    for meta in env.glob('lib/python*/site-packages/*.dist-info/METADATA'):
        text = meta.read_text()
        name = re.search(r'^Name: (.+)$', text, re.MULTILINE).group(1)  # type: ignore[union-attr]
        version = re.search(r'^Version: (.+)$', text, re.MULTILINE).group(1)  # type: ignore[union-attr]
        key = next((k for k in wanted if k.replace('_', '-').lower() == name.replace('_', '-').lower()), None)
        if key and wanted[key] != version:
            differ.append(f'{name} {version} != {wanted[key]}')
    return differ


def _real_env(world: dict[str, Path | str]) -> Path:
    """The folder of the version in use, as the real uv made it."""
    program = _in_use(world)
    assert program is not None
    return program.parents[2]  # bin, kairos, tools -> the tools folder; its kairos is the environment


def test_real_uv_install_back_and_install_again(real_world: dict[str, Path | str]) -> None:
    work = Path(real_world['work'])
    assert _make(real_world, 'install').returncode == 0
    first = _running(real_world)
    assert first == _expected(work)
    assert _locked_pins(_real_env(real_world) / 'kairos', work / 'uv.lock') == []
    _commit(work, 'second.txt')
    assert _make(real_world, 'install').returncode == 0
    assert _make(real_world, 'back').returncode == 0
    assert _running(real_world) == first
    _commit(work, 'third.txt')
    done = _make(real_world, 'install')
    assert done.returncode == 0, _out(done)
    assert _running(real_world) == _expected(work)
    assert _locked_pins(_real_env(real_world) / 'kairos', work / 'uv.lock') == []


@pytest.mark.parametrize('point', POINTS)
def test_real_uv_install_cut_off_leaves_the_version_in_use_running(
    real_world: dict[str, Path | str], point: str
) -> None:
    work = Path(real_world['work'])
    assert _make(real_world, 'install').returncode == 0
    first = _running(real_world)
    _arm(real_world, point)
    _commit(work, 'second.txt')
    assert _make(real_world, 'install').returncode == -9
    _arm(real_world, None)
    if point in BEFORE_THE_SWITCH:
        assert _running(real_world) == first
    done = _make(real_world, 'install')
    assert done.returncode == 0, _out(done)
    assert _running(real_world) == _expected(work)


def test_real_uv_back_cut_off_leaves_the_version_in_use_running(real_world: dict[str, Path | str]) -> None:
    work = Path(real_world['work'])
    assert _make(real_world, 'install').returncode == 0
    first = _running(real_world)
    _commit(work, 'second.txt')
    assert _make(real_world, 'install').returncode == 0
    second = _running(real_world)
    _arm(real_world, 'back-switch')
    assert _make(real_world, 'back').returncode == -9
    assert _running(real_world) == second
    _arm(real_world, None)
    assert _make(real_world, 'back').returncode == 0
    assert _running(real_world) == first


def test_real_uv_leaves_out_a_file_git_does_not_track(real_world: dict[str, Path | str]) -> None:
    work = Path(real_world['work'])
    (work / 'src' / 'kairos' / 'stray.py').write_text('x = 1\n')
    with (work / '.git' / 'info' / 'exclude').open('a') as exclude:
        exclude.write('src/kairos/stray.py\n')
    done = _make(real_world, 'install')
    assert done.returncode == 0, _out(done)
    assert 'kairos/stray.py' not in _installed_files(real_world)
    assert not list(_real_env(real_world).glob('kairos/lib/python*/site-packages/kairos/stray.py'))


def test_real_uv_a_commit_of_digits_alone_starting_with_zero_is_installed_and_put_back(
    real_world: dict[str, Path | str],
) -> None:
    """KAI-256: a short commit of digits alone that starts with 0 (0528704) is installed like any other. uv
    reads a local version of digits alone as a number and drops its zeros, so the version has a letter in
    front of the commit, which uv keeps. The commit is made on purpose, by a search, not by luck."""
    work = Path(real_world['work'])
    assert _make(real_world, 'install').returncode == 0
    first = _running(real_world)
    short = commit_led_by_zero(work)
    assert re.fullmatch(r'0[0-9]{6}', short)
    _git(work, 'push', 'origin', 'main')
    done = _make(real_world, 'install')
    assert done.returncode == 0, _out(done)
    assert _running(real_world) == _expected(work)
    assert _running(real_world).endswith(f'+g{short}'), 'the version names the commit, zeros and all'
    assert _make(real_world, 'back').returncode == 0
    assert _running(real_world) == first
    assert _make(real_world, 'install').returncode == 0
    assert _running(real_world) == _expected(work)


def test_real_uv_git_install_says_its_commit_and_is_not_dirty(real_world: dict[str, Path | str]) -> None:
    """uv's own checkout of a git address holds an untracked file of its own (`.ok`): that is not a change, so
    the version of such an install is its commit, and not `.dirty`."""
    work, tmp = Path(real_world['work']), Path(real_world['tmp'])
    sha = _git(work, 'rev-parse', 'HEAD')
    tools, bins = tmp / 'git-tools', tmp / 'git-bins'
    env = dict(os.environ, UV_TOOL_DIR=str(tools), UV_TOOL_BIN_DIR=str(bins))
    done = subprocess.run(
        ['uv', 'tool', 'install', f'git+file://{tmp / "origin.git"}@{sha}'],
        capture_output=True,
        text=True,
        env=env,
    )
    assert done.returncode == 0, done.stderr
    said = subprocess.run([str(bins / 'kairos'), '--version'], capture_output=True, text=True)
    assert said.returncode == 0 and said.stdout.strip() == _expected(work), said.stdout


def test_real_uv_plain_288_is_kept_back_starts_it_and_install_again(
    real_world: dict[str, Path | str],
) -> None:
    """The first install replaces a plain `uv tool install` of 0.2.288 (8acae4b), which has no `--version` (it
    exits 2). `make back` starts it with `--help`, and the next install starts the new version again. Real uv,
    in the test's own home: the plain install puts its link in the home's bin folder, as a user's does."""
    work, tmp = Path(real_world['work']), Path(real_world['tmp'])
    clone = tmp / 'plain.git'
    subprocess.run(['git', 'clone', '-q', '--bare', str(TOP), str(clone)], check=True, capture_output=True)
    bins = _link(real_world).parent  # the home's bin folder, where a user's plain install puts its link
    env = dict(os.environ, UV_TOOL_BIN_DIR=str(bins))
    done = subprocess.run(
        ['uv', 'tool', 'install', f'git+file://{clone}@8acae4b'], capture_output=True, text=True, env=env
    )
    assert done.returncode == 0, done.stderr
    plain = _in_use(real_world)
    assert plain is not None and _link(real_world).is_symlink(), 'uv put the plain install in the bin folder'
    assert subprocess.run([str(plain), '--version'], capture_output=True).returncode == 2, 'no --version here'
    assert subprocess.run([str(plain), '--help'], capture_output=True).returncode == 0
    plain_bytes, data = plain.read_bytes(), Path(real_world['data']) / 'kairos.sqlite'
    digest = _sum(data)

    assert _make(real_world, 'install').returncode == 0
    assert _running(real_world) == _expected(work)
    done = _make(real_world, 'back')
    assert done.returncode == 0, _out(done)
    assert _in_use(real_world) == plain, 'back starts the plain install again'
    assert subprocess.run([str(plain), '--help'], capture_output=True).returncode == 0
    assert plain.read_bytes() == plain_bytes, 'the plain install is not written to'
    assert _sum(data) == digest, 'back does not touch the data'

    assert _make(real_world, 'install').returncode == 0
    assert _running(real_world) == _expected(work)
