"""`make install` and `make back`, run on a copy of this repository in the test's own folder.

Nothing here reaches the live install: the home folder, the tool folder and the data are in the test's folder,
`make check` is a stand-in that writes outside the copy, `uv` is a fake that writes only in the test's folder,
and the restart of the services is a stand-in that writes a line to a file. The fixture `own_folder` sets the
home folder, so the state of an install is in the test's folder too.
"""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from kairos import floor
from kairos.store import Store

TOP = Path(__file__).resolve().parent.parent
FAKE_UV = """#!{python}
import json, os, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
with Path(os.environ['FAKE_LOG']).open('a') as log:
    log.write(json.dumps(args) + '\\n')
if args[:2] == ['tool', 'dir']:
    print(os.environ['UV_TOOL_DIR'])
elif args[0] == 'export':
    Path(args[args.index('-o') + 1]).write_text('aiofile==3.14.0\\n')
elif args[0] == 'build':
    out = Path(args[args.index('--out-dir') + 1])
    out.mkdir(parents=True, exist_ok=True)
    said = subprocess.run(
        [sys.executable, '-B', '-c', 'from build_version import version; print(version())'],
        capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    (out / f'kairos-{{said}}-py3-none-any.whl').write_text('a wheel')
elif args[:2] == ['tool', 'install']:
    if os.environ.get('FAKE_UV_FAIL') == 'install':
        sys.exit(1)
    env = Path(os.environ['UV_TOOL_DIR']) / 'kairos'
    version = Path(args[-1]).name.split('-')[1]
    if os.environ.get('FAKE_UV_WRONG'):
        version = '0.2.999+0000000'
    dist = env / 'lib' / 'python3.12' / 'site-packages' / f'kairos-{{version}}.dist-info'
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'METADATA').write_text(f'Metadata-Version: 2.4\\nName: kairos\\nVersion: {{version}}\\n')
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
with Path(sys.argv[1]).open('a') as log:
    log.write('restart\\n')
"""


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


@pytest.fixture
def world(own_folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A copy of the repository with its own origin, a fake `uv` first on the PATH, and its folders."""
    work, origin, bin_dir = tmp_path / 'work', tmp_path / 'origin.git', tmp_path / 'bin'
    work.mkdir()
    for name in ('build_version.py', 'pyproject.toml', 'uv.lock'):
        shutil.copy(TOP / name, work / name)
    shutil.copytree(TOP / 'scripts', work / 'scripts')
    real = (TOP / 'Makefile').read_text()
    stub = 'check:\n\techo checked >> ../checks.log\n\ttest ! -f ../failing\n\n'
    (work / 'Makefile').write_text(stub + real[real.index('install: ##') :])
    (work / '.gitignore').write_text('__pycache__/\n')
    _git(work, 'init', '-b', 'main')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-m', 'KAI-202 the copy')
    subprocess.run(['git', 'init', '--bare', '-b', 'main', str(origin)], check=True, capture_output=True)
    _git(work, 'remote', 'add', 'origin', str(origin))
    _git(work, 'push', 'origin', 'main')
    bin_dir.mkdir()
    uv = bin_dir / 'uv'
    uv.write_text(FAKE_UV.format(python=sys.executable))
    uv.chmod(0o755)
    stand_in = tmp_path / 'restart.py'
    stand_in.write_text(STAND_IN_RESTART)
    data = tmp_path / 'data'
    Store(data).close()  # the hub's own file, as far as the copy is concerned
    tools = tmp_path / 'tools'
    monkeypatch.setenv('PATH', f'{bin_dir}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('UV_TOOL_DIR', str(tools))
    monkeypatch.setenv('KAIROS_DATA', str(data))
    monkeypatch.setenv('INSTALL_RESTART', f'{sys.executable} {stand_in} {tmp_path / "restart.log"}')
    monkeypatch.setenv('FAKE_LOG', str(tmp_path / 'uv.log'))
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE', '1')
    monkeypatch.delenv('FAKE_UV_FAIL', raising=False)
    return {'work': work, 'tmp': tmp_path, 'tools': tools, 'data': data, 'home': own_folder}


def _make(world: dict[str, Path], target: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['make', target], cwd=world['work'], capture_output=True, text=True)


def _tool(world: dict[str, Path]) -> Path:
    return world['tools'] / 'kairos'


def _version(env: Path) -> str | None:
    for meta in env.glob('lib/python*/site-packages/kairos-*.dist-info/METADATA'):
        return next(line[9:] for line in meta.read_text().splitlines() if line.startswith('Version: '))
    return None


def _kept(world: dict[str, Path]) -> Path:
    return world['home'] / '.local' / 'state' / 'kairos' / 'install' / 'kept' / 'kairos'


def _restarts(world: dict[str, Path]) -> int:
    log = world['tmp'] / 'restart.log'
    return log.read_text().count('restart') if log.exists() else 0


def _uv_calls(world: dict[str, Path]) -> list[str]:
    log = world['tmp'] / 'uv.log'
    return [line for line in log.read_text().splitlines()] if log.exists() else []


def _sum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_a_folder_that_is_not_clean_is_refused(world: dict[str, Path]) -> None:
    (world['work'] / 'build_version.py').write_text('# changed by hand\n')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'not clean' in done.stderr + done.stdout
    assert not (world['tmp'] / 'checks.log').exists(), 'the check must not run for an unclean folder'
    assert not any('install' in call for call in _uv_calls(world))
    assert _restarts(world) == 0


def test_only_what_is_on_origin_main_is_installed(world: dict[str, Path]) -> None:
    _commit(world['work'], 'not-pushed.txt', push=False)
    done = _make(world, 'install')
    assert done.returncode != 0 and 'origin/main is at' in done.stderr + done.stdout
    assert not (world['tmp'] / 'checks.log').exists()
    assert not any('install' in call for call in _uv_calls(world))
    assert not _tool(world).exists()


def test_the_check_runs_first_and_its_failure_installs_nothing(world: dict[str, Path]) -> None:
    (world['tmp'] / 'failing').write_text('')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'nothing was installed' in done.stderr + done.stdout
    assert (world['tmp'] / 'checks.log').exists()
    assert _uv_calls(world) == [], 'no uv step may run before the check passes'
    assert not _tool(world).exists() and _restarts(world) == 0


def test_an_install_is_kept_before_and_back_puts_it_back(world: dict[str, Path]) -> None:
    work = world['work']
    assert _make(world, 'install').returncode == 0
    first = _version(_tool(world))
    assert (
        first
        == f'0.2.{_git(work, "rev-list", "--count", "HEAD")}+{_git(work, "rev-parse", "--short=7", "HEAD")}'
    )
    _commit(work, 'second.txt')
    assert _make(world, 'install').returncode == 0
    second = _version(_tool(world))
    assert second != first and second.split('+')[1] == _git(work, 'rev-parse', '--short=7', 'HEAD')
    assert _version(_kept(world)) == first
    assert _make(world, 'back').returncode == 0
    assert _version(_tool(world)) == first and _version(_kept(world)) == second
    assert _make(world, 'back').returncode == 0
    assert _version(_tool(world)) == second
    assert _restarts(world) == 4, 'every install and every back restarts the hub and the runner once'


def test_the_first_install_works_from_the_version_installed_now(world: dict[str, Path]) -> None:
    dist = _tool(world) / 'lib' / 'python3.12' / 'site-packages' / 'kairos-0.2.7.dist-info'
    dist.mkdir(parents=True)
    (dist / 'METADATA').write_text('Metadata-Version: 2.4\nName: kairos\nVersion: 0.2.7\n')
    (_tool(world) / 'bin').mkdir()
    (_tool(world) / 'bin' / 'kairos').write_text('')
    done = _make(world, 'install')
    assert done.returncode == 0, done.stderr
    assert _version(_kept(world)) == '0.2.7'
    assert _make(world, 'back').returncode == 0
    assert _version(_tool(world)) == '0.2.7'


def test_a_failed_install_puts_the_version_before_back(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    work = world['work']
    assert _make(world, 'install').returncode == 0
    before = _version(_tool(world))
    _commit(work, 'second.txt')
    monkeypatch.setenv('FAKE_UV_FAIL', 'install')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'in place again' in done.stderr + done.stdout
    assert _version(_tool(world)) == before, 'the version that was there is still the one there'
    assert not _kept(world).exists()
    assert _restarts(world) == 1, 'nothing restarted after a failed install'


def test_an_install_of_another_commit_is_undone(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _make(world, 'install').returncode == 0
    before = _version(_tool(world))
    _commit(world['work'], 'second.txt')
    monkeypatch.setenv('FAKE_UV_WRONG', '1')
    done = _make(world, 'install')
    assert done.returncode != 0 and 'not the commit' in done.stderr + done.stdout
    assert _version(_tool(world)) == before
    assert _restarts(world) == 1


def test_the_pins_are_the_ones_uv_lock_says(world: dict[str, Path]) -> None:
    assert _make(world, 'install').returncode == 0
    export = next(call for call in _uv_calls(world) if call.startswith('["export"'))
    assert '"--locked"' in export and '"--no-dev"' in export and '"--no-emit-project"' in export
    assert (_tool(world) / 'pins.txt').read_text() == 'aiofile==3.14.0\n'


def test_back_with_nothing_kept_is_refused(world: dict[str, Path]) -> None:
    done = _make(world, 'back')
    assert done.returncode != 0 and 'Nothing is kept' in done.stderr + done.stdout
    assert _restarts(world) == 0


def test_the_data_is_copied_before_and_never_changed(world: dict[str, Path]) -> None:
    file = world['data'] / 'kairos.sqlite'
    before = _sum(file)
    assert _make(world, 'install').returncode == 0
    copies = list(
        (world['home'] / '.local' / 'state' / 'kairos' / 'install' / 'before').glob('kairos-*.tar.gz')
    )
    assert len(copies) == 1, 'a copy of the data from before the install'
    assert _sum(file) == before
    _commit(world['work'], 'second.txt')
    assert _make(world, 'install').returncode == 0
    assert _make(world, 'back').returncode == 0
    assert _sum(file) == before


@pytest.mark.parametrize(
    ('has', 'want', 'same'),
    [
        ('0.2.5', '0.2.5+abc1234', True),  # a runner from before the commit was in the version
        ('0.2.5+abc1234', '0.2.5+abc1234', True),
        ('0.2.5+abc1234', '0.2.5+def5678', False),  # the same count, another commit: a branch
        ('0.2.5+abc1234.dirty', '0.2.5+abc1234', False),
        ('0.2.4', '0.2.5+abc1234', False),
        ('', '0.2.5+abc1234', False),
    ],
)
def test_a_runner_is_the_same_version_by_count_or_by_commit(has: str, want: str, same: bool) -> None:
    assert floor._same_version(has, want) is same
