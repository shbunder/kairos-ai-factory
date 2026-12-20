"""`make install` and `make back`, run on a copy of this repository in the test's own folder.

Nothing here reaches the live install: the home folder, the tool folder and the data are in the test's folder,
`make check` is a stand-in that writes outside the copy, and the restart of the services is a stand-in that
writes a line to a file. The copy's `scripts/install.py` is changed in the test's folder only: its restart
command is the stand-in, and a run can be cut off at a named place (a kill of the whole process group, as a
power cut would). `uv` is a fake that writes only in the test's folder, except in the real-`uv` tests, which
run only when `KAIROS_INSTALL_REAL_UV=1` is set, and use their own uv folders.
"""

import hashlib
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from kairos import floor
from kairos.store import Store

TOP = Path(__file__).resolve().parent.parent
REAL = pytest.mark.skipif(
    not os.environ.get('KAIROS_INSTALL_REAL_UV'), reason='real uv: KAIROS_INSTALL_REAL_UV=1'
)
FAKE_UV = r"""#!__PY__
import json, os, shutil, subprocess, sys, time, zipfile
from pathlib import Path

args = sys.argv[1:]
with Path(os.environ['FAKE_LOG']).open('a') as log:
    log.write(json.dumps(args) + '\n')
if args[:2] == ['tool', 'dir']:
    print(os.environ['UV_TOOL_DIR'])
elif args[0] == 'export':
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
    if os.environ.get('FAKE_UV_HANG'):
        time.sleep(60)
    if os.environ.get('FAKE_UV_FAIL') == 'install':
        sys.exit(1)
    env = Path(os.environ['UV_TOOL_DIR']) / 'kairos'
    shutil.rmtree(env, ignore_errors=True)  # as uv --force does: the old environment is removed first
    version = Path(args[-1]).name.split('-')[1]
    if os.environ.get('FAKE_UV_WRONG'):
        version = '0.2.999+0000000'
    dist = env / 'lib' / 'python3.12' / 'site-packages' / f'kairos-{version}.dist-info'
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'METADATA').write_text(f'Metadata-Version: 2.4\nName: kairos\nVersion: {version}\n')
    (env / 'bin').mkdir(exist_ok=True)
    (env / 'bin' / 'kairos').write_text('')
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
POINTS = ('copy', 'copied', 'uv-running', 'uv-done', 'retire', 'restart')  # where an install can be cut off
# after a cut-off install of C over B (kept A), the version kept once the next install of C is done
KEPT_AFTER_CUT = {
    'copy': 'B',
    'copied': 'B',
    'uv-running': 'B',
    'uv-done': 'C',
    'retire': 'C',
    'restart': 'C',
}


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


def _copy_repo(dest: Path, tracked: list[str] | None) -> None:
    """The files of the copy: the ones the tests need, or every tracked file that a real build reads."""
    if tracked is None:
        for name in ('build_version.py', 'pyproject.toml', 'uv.lock'):
            shutil.copy(TOP / name, dest / name)
        shutil.copytree(TOP / 'scripts', dest / 'scripts')
        (dest / 'src' / 'kairos').mkdir(parents=True)
        (dest / 'src' / 'kairos' / '__init__.py').write_text('"""the copy"""\n')
        return
    for name in tracked:
        source, target = TOP / name, dest / name
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)


def _restart_command(tmp: Path) -> str:
    """The command the copy's install runs in place of the restart of the services: a stand-in that logs."""
    stand_in = tmp / 'restart.py'
    stand_in.write_text(STAND_IN_RESTART)
    return shlex.join([sys.executable, str(stand_in), str(tmp / 'restart.log')])


def _with_restart(work: Path, restart: str) -> str:
    """Puts the stand-in for the restart into the copy's install, and returns the script as it now reads."""
    script = work / 'scripts' / 'install.py'
    text = re.sub(
        r'^RESTART = .*$', f'RESTART = {restart!r}', script.read_text(), count=1, flags=re.MULTILINE
    )
    script.write_text(text)
    return text


@pytest.fixture
def world(own_folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path | str]:
    """A copy of the repository with its own origin, a fake `uv` first on the PATH, and its folders."""
    work, origin, bin_dir = tmp_path / 'work', tmp_path / 'origin.git', tmp_path / 'bin'
    work.mkdir()
    _copy_repo(work, None)
    real = (TOP / 'Makefile').read_text()
    stub = 'check:\n\techo checked >> ../checks.log\n\ttest ! -f ../failing\n\n'
    (work / 'Makefile').write_text(stub + real[real.index('install: ##') :])
    (work / '.gitignore').write_text('__pycache__/\n')
    clean = _with_restart(work, _restart_command(tmp_path))
    _git(work, 'init', '-b', 'main')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-m', 'KAI-202 the copy')
    subprocess.run(['git', 'init', '--bare', '-b', 'main', str(origin)], check=True, capture_output=True)
    _git(work, 'remote', 'add', 'origin', str(origin))
    _git(work, 'push', 'origin', 'main')
    bin_dir.mkdir()
    uv = bin_dir / 'uv'
    uv.write_text(FAKE_UV.replace('__PY__', sys.executable))
    uv.chmod(0o755)
    data = tmp_path / 'data'
    Store(data).close()  # the hub's own file, as far as the copy is concerned
    tools = tmp_path / 'tools'
    monkeypatch.setenv('PATH', f'{bin_dir}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('UV_TOOL_DIR', str(tools))
    monkeypatch.setenv('KAIROS_DATA', str(data))
    monkeypatch.setenv('FAKE_LOG', str(tmp_path / 'uv.log'))
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE', '1')
    for name in ('FAKE_UV_FAIL', 'FAKE_UV_WRONG', 'FAKE_UV_HANG'):
        monkeypatch.delenv(name, raising=False)
    return {'work': work, 'tmp': tmp_path, 'tools': tools, 'data': data, 'home': own_folder, 'clean': clean}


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


def _make(world: dict[str, Path | str], target: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['make', target], cwd=world['work'], capture_output=True, text=True, start_new_session=True
    )


def _out(done: subprocess.CompletedProcess[str]) -> str:
    return done.stdout + done.stderr


def _tool(world: dict[str, Path | str]) -> Path:
    return Path(world['tools']) / 'kairos'


def _state(world: dict[str, Path | str]) -> Path:
    return Path(world['home']) / '.local' / 'state' / 'kairos' / 'install'


def _version(env: Path) -> str | None:
    for meta in env.glob('lib/python*/site-packages/kairos-*.dist-info/METADATA'):
        return next(line[9:] for line in meta.read_text().splitlines() if line.startswith('Version: '))
    return None


def _kept(world: dict[str, Path | str]) -> Path:
    return _state(world) / 'kept' / 'kairos'


def _restarts(world: dict[str, Path | str]) -> int:
    log = Path(world['tmp']) / 'restart.log'
    return log.read_text().count('restart') if log.exists() else 0


def _uv_calls(world: dict[str, Path | str]) -> list[str]:
    log = Path(world['tmp']) / 'uv.log'
    return log.read_text().splitlines() if log.exists() else []


def _tool_installs(world: dict[str, Path | str]) -> list[str]:
    """The calls of `uv tool install`: the only step that changes the installed Kairos."""
    return [call for call in _uv_calls(world) if call.startswith('["tool", "install"')]


def _sum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _commit_name(work: Path) -> str:
    return f'0.2.{_git(work, "rev-list", "--count", "HEAD")}+{_git(work, "rev-parse", "--short=7", "HEAD")}'


def _install_a_and_b(world: dict[str, Path | str]) -> tuple[str, str]:
    """Installs commit A, then commit B: the tool is B, and the kept version is A."""
    work = Path(world['work'])
    assert _make(world, 'install').returncode == 0
    first = _version(_tool(world))
    _commit(work, 'second.txt')
    assert _make(world, 'install').returncode == 0
    assert _version(_kept(world)) == first
    return first, _version(_tool(world))


def test_a_folder_that_is_not_clean_is_refused(world: dict[str, Path | str]) -> None:
    (Path(world['work']) / 'build_version.py').write_text('# changed by hand\n')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'not clean' in _out(done)
    assert not (Path(world['tmp']) / 'checks.log').exists(), 'the check must not run for an unclean folder'
    assert not _tool_installs(world)
    assert _restarts(world) == 0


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
    assert not _tool_installs(world)
    assert not _tool(world).exists()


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


def test_the_check_runs_first_and_its_failure_installs_nothing(world: dict[str, Path | str]) -> None:
    (Path(world['tmp']) / 'failing').write_text('')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'nothing was installed' in _out(done)
    assert (Path(world['tmp']) / 'checks.log').exists()
    assert _uv_calls(world) == [], 'no uv step may run before the check passes'
    assert not _tool(world).exists() and _restarts(world) == 0


def test_files_git_does_not_track_are_not_installed(world: dict[str, Path | str]) -> None:
    work = Path(world['work'])
    (work / 'src' / 'kairos' / 'stray.py').write_text('x = 1\n')
    with (work / '.git' / 'info' / 'exclude').open('a') as exclude:
        exclude.write('src/kairos/stray.py\n')  # excluded only here: not in the tree, so the tree is clean
    done = _make(world, 'install')
    assert done.returncode != 0 and 'does not track' in _out(done) and 'stray.py' in _out(done)
    assert not _tool_installs(world)
    assert not _tool(world).exists()


def test_an_install_is_kept_before_and_back_puts_it_back(world: dict[str, Path | str]) -> None:
    work = Path(world['work'])
    assert _make(world, 'install').returncode == 0
    first = _version(_tool(world))
    assert first == _commit_name(work)
    _commit(work, 'second.txt')
    assert _make(world, 'install').returncode == 0
    second = _version(_tool(world))
    assert second != first and second.split('+')[1] == _git(work, 'rev-parse', '--short=7', 'HEAD')
    assert _version(_kept(world)) == first
    done = _make(world, 'back')
    assert done.returncode == 0 and 'may not read' in _out(done)
    assert _version(_tool(world)) == first and _version(_kept(world)) == second
    assert _make(world, 'back').returncode == 0
    assert _version(_tool(world)) == second
    assert _restarts(world) == 4, 'every install and every back restarts the hub and the runner once'


def test_the_first_install_works_from_the_version_installed_now(world: dict[str, Path | str]) -> None:
    dist = _tool(world) / 'lib' / 'python3.12' / 'site-packages' / 'kairos-0.2.7.dist-info'
    dist.mkdir(parents=True)
    (dist / 'METADATA').write_text('Metadata-Version: 2.4\nName: kairos\nVersion: 0.2.7\n')
    (_tool(world) / 'bin').mkdir()
    (_tool(world) / 'bin' / 'kairos').write_text('')
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert _version(_kept(world)) == '0.2.7'
    assert _make(world, 'back').returncode == 0
    assert _version(_tool(world)) == '0.2.7'


def test_a_failed_install_puts_the_version_before_back(
    world: dict[str, Path | str], monkeypatch: pytest.MonkeyPatch
) -> None:
    work = Path(world['work'])
    assert _make(world, 'install').returncode == 0
    before = _version(_tool(world))
    _commit(work, 'second.txt')
    monkeypatch.setenv('FAKE_UV_FAIL', 'install')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'in place again' in _out(done)
    assert _version(_tool(world)) == before, 'the version that was there is still the one there'
    assert not _kept(world).exists()
    assert _restarts(world) == 1, 'nothing restarted after a failed install'


def test_an_install_of_another_commit_is_undone(
    world: dict[str, Path | str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _make(world, 'install').returncode == 0
    before = _version(_tool(world))
    _commit(Path(world['work']), 'second.txt')
    monkeypatch.setenv('FAKE_UV_WRONG', '1')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'not the commit' in _out(done)
    assert _version(_tool(world)) == before
    assert _restarts(world) == 1


def test_a_failed_install_keeps_the_version_kept_before_it(
    world: dict[str, Path | str], monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _install_a_and_b(world)
    _commit(Path(world['work']), 'third.txt')
    monkeypatch.setenv('FAKE_UV_WRONG', '1')
    assert _make(world, 'install').returncode != 0
    assert _version(_tool(world)) == second
    assert _version(_kept(world)) == first, 'the kept version is let go only once the new one is checked'


def test_the_pins_are_the_ones_uv_lock_says(world: dict[str, Path | str]) -> None:
    assert _make(world, 'install').returncode == 0
    export = next(call for call in _uv_calls(world) if call.startswith('["export"'))
    assert '"--locked"' in export and '"--no-dev"' in export and '"--no-emit-project"' in export
    assert (_tool(world) / 'pins.txt').read_text() == 'aiofile==3.14.0\n'


def test_back_with_nothing_kept_is_refused(world: dict[str, Path | str]) -> None:
    done = _make(world, 'back')
    assert done.returncode != 0 and 'Nothing is kept' in _out(done)
    assert _restarts(world) == 0


def test_the_data_is_copied_before_and_never_changed(world: dict[str, Path | str]) -> None:
    file = Path(world['data']) / 'kairos.sqlite'
    before = _sum(file)
    assert _make(world, 'install').returncode == 0
    copies = list((_state(world) / 'before').glob('kairos-*.tar.gz'))
    assert len(copies) == 1, 'a copy of the data from before the install'
    assert _sum(file) == before
    _commit(Path(world['work']), 'second.txt')
    assert _make(world, 'install').returncode == 0
    assert _make(world, 'back').returncode == 0
    assert _sum(file) == before


def test_the_copy_of_the_data_is_in_a_folder_only_its_owner_reads(world: dict[str, Path | str]) -> None:
    assert _make(world, 'install').returncode == 0
    folder = _state(world) / 'before'
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_a_restart_that_fails_is_a_failed_exit(world: dict[str, Path | str]) -> None:
    (Path(world['tmp']) / 'restart-fails').write_text('')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'restart did not work' in _out(done)
    assert _version(_tool(world))  # it is installed; only the restart failed


def test_a_second_run_is_refused_while_one_holds_the_lock(world: dict[str, Path | str]) -> None:
    lock = _state(world) / 'lock'
    lock.parent.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen(
        [
            sys.executable,
            '-c',
            'import fcntl,sys,time\n'
            'f = open(sys.argv[1], "a")\n'
            'fcntl.flock(f, fcntl.LOCK_EX)\n'
            'print("held", flush=True)\n'
            'time.sleep(120)\n',
            str(lock),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == 'held'
        for target in ('install', 'back'):
            done = _make(world, target)
            assert done.returncode != 0 and 'Another make install or make back is running' in _out(done)
        assert not _tool(world).exists() and not _tool_installs(world)
    finally:
        holder.kill()
        holder.wait()


def test_a_lock_is_let_go_by_a_run_that_is_cut_off(world: dict[str, Path | str]) -> None:
    _arm(world, 'uv-done')
    assert _make(world, 'install').returncode == -9
    _arm(world, None)
    done = _make(world, 'back')  # the run that was cut off let go of the lock: this one is not refused
    assert done.returncode == 0 and 'Another make' not in _out(done)


def test_leftovers_of_a_cut_off_run_are_cleaned_at_the_start(world: dict[str, Path | str]) -> None:
    state = _state(world)
    (state / 'build-junk').mkdir(parents=True)
    (state / 'before').mkdir(parents=True, exist_ok=True)
    (state / 'before' / 'tmpjunk').mkdir()
    assert _make(world, 'install').returncode == 0
    assert not (state / 'build-junk').exists() and not (state / 'before' / 'tmpjunk').exists()


@pytest.mark.parametrize('point', POINTS)
def test_an_install_cut_off_at_any_point_is_put_right_by_the_next_run(
    world: dict[str, Path | str], point: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _first, second = _install_a_and_b(world)
    work = Path(world['work'])
    _commit(work, 'third.txt')
    if point == 'uv-running':
        monkeypatch.setenv('FAKE_UV_HANG', '1')  # the tool install is still running when the power goes
    _arm(world, point)  # a commit: the run that is cut off installs this one, C
    cut = _commit_name(work)
    assert _make(world, 'install').returncode == -9, 'the whole run is killed'
    _arm(world, None)  # the next run installs the commit after it, D
    final = _commit_name(work)
    assert _tool(world).exists(), 'the installed path is not left empty'

    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert 'An earlier install' in _out(done), 'the next run says what it put right'
    assert _version(_tool(world)) == final
    assert _version(_kept(world)) == {'B': second, 'C': cut}[KEPT_AFTER_CUT[point]]
    state = _state(world)
    assert not (state / 'journal.json').exists()
    assert not (state / 'kept-new').exists()
    assert not any(state.glob('build-*'))


@pytest.mark.parametrize('point', ['back-away', 'back-in'])
def test_a_back_cut_off_between_its_moves_is_finished_by_the_next_back(
    world: dict[str, Path | str], point: str
) -> None:
    first, second = _install_a_and_b(world)
    _arm(world, point)
    assert _make(world, 'back').returncode == -9
    _arm(world, None)
    done = _make(world, 'back')
    assert done.returncode == 0, _out(done)
    assert 'did not finish' in _out(done), 'the next back says what it finished'
    assert _version(_tool(world)) == first and _version(_kept(world)) == second
    assert _make(world, 'back').returncode == 0
    assert _version(_tool(world)) == second and _version(_kept(world)) == first


def test_an_install_after_a_back_cut_off_finishes_the_back_first(world: dict[str, Path | str]) -> None:
    first, _second = _install_a_and_b(world)
    _arm(world, 'back-away')
    assert _make(world, 'back').returncode == -9
    _arm(world, None)
    _commit(Path(world['work']), 'third.txt')
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert _version(_kept(world)) == first, 'the version the back went back to is kept under the new install'


def test_a_first_install_cut_off_leaves_a_missing_version_that_is_named(world: dict[str, Path | str]) -> None:
    _arm(world, 'uv-running')
    assert _make(world, 'install').returncode == -9
    _arm(world, None)
    done = _make(world, 'back')
    assert done.returncode != 0 and 'Run `make install`' in _out(done), 'the next command names the repair'
    done = _make(world, 'install')
    assert done.returncode == 0, _out(done)
    assert _version(_tool(world)) == _commit_name(Path(world['work']))


def test_a_runner_is_the_same_version_by_count_or_by_commit() -> None:
    cases = [
        ('0.2.5', '0.2.5+abc1234', True),  # a runner from before the commit was in the version
        ('0.2.5+abc1234', '0.2.5+abc1234', True),
        ('0.2.5+abc1234', '0.2.5+def5678', False),  # the same count, another commit: a branch
        ('0.2.5+abc1234.dirty', '0.2.5+abc1234', False),
        ('0.2.4', '0.2.5+abc1234', False),
        ('', '0.2.5+abc1234', False),
    ]
    for has, want, same in cases:
        assert floor._same_version(has, want) is same, (has, want)


# The real `uv`: its own folders, a copy with the files git tracks, and the same stand-in for the restart.

REAL_FILES = ['pyproject.toml', 'uv.lock', 'build_version.py', 'README.md', '.python-version']


@pytest.fixture
def real_world(own_folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path | str]:
    work, origin = tmp_path / 'work', tmp_path / 'origin.git'
    work.mkdir()
    _copy_repo(work, REAL_FILES)
    for folder in ('src', 'scripts'):
        shutil.copytree(TOP / folder, work / folder, ignore=shutil.ignore_patterns('__pycache__'))
    real = (TOP / 'Makefile').read_text()
    stub = 'check:\n\techo checked >> ../checks.log\n\ttest ! -f ../failing\n\n'
    (work / 'Makefile').write_text(stub + real[real.index('install: ##') :])
    (work / '.gitignore').write_text('__pycache__/\n.venv/\n')
    clean = _with_restart(work, _restart_command(tmp_path))
    _git(work, 'init', '-b', 'main')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-m', 'KAI-202 the copy')
    subprocess.run(['git', 'init', '--bare', '-b', 'main', str(origin)], check=True, capture_output=True)
    _git(work, 'remote', 'add', 'origin', str(origin))
    _git(work, 'push', 'origin', 'main')
    data = tmp_path / 'data'
    Store(data).close()
    monkeypatch.setenv('UV_TOOL_DIR', str(tmp_path / 'tools'))
    monkeypatch.setenv('UV_TOOL_BIN_DIR', str(tmp_path / 'bin'))
    monkeypatch.setenv('UV_CACHE_DIR', str(tmp_path / 'cache'))
    monkeypatch.setenv('KAIROS_DATA', str(data))
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE', '1')
    return {
        'work': work,
        'tmp': tmp_path,
        'tools': tmp_path / 'tools',
        'data': data,
        'home': own_folder,
        'clean': clean,
    }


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


@REAL
def test_real_uv_install_back_and_install_again(real_world: dict[str, Path | str]) -> None:
    work = Path(real_world['work'])
    assert _make(real_world, 'install').returncode == 0
    first = _version(_tool(real_world))
    assert first == _commit_name(work)
    assert _locked_pins(_tool(real_world), work / 'uv.lock') == []
    _commit(work, 'second.txt')
    assert _make(real_world, 'install').returncode == 0
    assert _make(real_world, 'back').returncode == 0
    assert _version(_tool(real_world)) == first
    _commit(work, 'third.txt')
    done = _make(real_world, 'install')
    assert done.returncode == 0, _out(done)
    assert _version(_tool(real_world)) == _commit_name(work)
    assert _version(_kept(real_world)) == first, 'the version backed from is kept under the new install'
    assert _locked_pins(_tool(real_world), work / 'uv.lock') == []


@REAL
def test_real_uv_install_cut_off_during_the_tool_install_is_put_right(
    real_world: dict[str, Path | str],
) -> None:
    work = Path(real_world['work'])
    assert _make(real_world, 'install').returncode == 0
    first = _version(_tool(real_world))
    _commit(work, 'second.txt')
    _arm(real_world, 'uv-running')
    assert _make(real_world, 'install').returncode == -9
    _arm(real_world, None)
    installed_during = _tool(real_world).exists()
    done = _make(real_world, 'install')
    assert done.returncode == 0, _out(done)
    assert 'An earlier install' in _out(done)
    assert _version(_tool(real_world)) == _commit_name(work)
    assert _version(_kept(real_world)) == first
    print(f'real uv: installed path present right after the cut: {installed_during}')


@REAL
def test_real_uv_refuses_a_file_git_does_not_track(real_world: dict[str, Path | str]) -> None:
    work = Path(real_world['work'])
    (work / 'src' / 'kairos' / 'stray.py').write_text('x = 1\n')
    with (work / '.git' / 'info' / 'exclude').open('a') as exclude:
        exclude.write('src/kairos/stray.py\n')
    done = _make(real_world, 'install')
    assert done.returncode != 0 and 'does not track' in _out(done)
    assert not _tool(real_world).exists()
