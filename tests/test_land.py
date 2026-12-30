"""`make land BRANCHES=...` (KAI-323): a reviewed branch is merged onto the newest main, checked, and pushed.

Each test runs the real scripts/land.py through a Makefile, in a stand-in factory: a clone of a bare origin in
the test's own folder. The stand-in Makefile's check and install are small programs, so no real main, remote
or install is reached. The check records the commit it ran on, so a test can hold main to exactly that commit.
"""

import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parent.parent
LAND_SOURCE = TOP / 'scripts' / 'land.py'

MAKEFILE = (
    '.PHONY: check install land\n'
    'check:\n'
    '\tpython3 check.py\n'
    'install:\n'
    '\ttouch installed.marker\n'
    'land:\n'
    '\tpython3 scripts/land.py $(BRANCHES)\n'
)

# Records the commit each check runs on. A branch with a file BROKEN fails. LAND_MOVE is a shell command that
# moves main while the first check runs (or every check, with LAND_MOVE_EVERY): the merge must then be made
# again on the new main. The names of the runner's command the check sees are written to LAND_LOG.seen, and it
# writes `retry` where KAIROS_RESULT points, as a test did in the real check (KAI-358).
CHECK = """\
import os
import subprocess
import sys
from pathlib import Path

log = Path(os.environ['LAND_LOG'])
seen = sorted(name for name in os.environ if name.startswith('KAIROS_'))
if seen:
    Path(str(log) + '.seen').write_text(' '.join(seen))
if os.environ.get('KAIROS_RESULT'):
    Path(os.environ['KAIROS_RESULT']).write_text('retry')
head = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
with log.open('a') as handle:
    handle.write(head + '\\n')
number = len(log.read_text().split())
move = os.environ.get('LAND_MOVE', '')
if move and (os.environ.get('LAND_MOVE_EVERY') or number == 1):
    subprocess.run(move, shell=True, check=True, env=dict(os.environ, LAND_N=str(number)))
if Path('BROKEN').exists():
    sys.exit(1)
"""

GIT_ENV = {
    'GIT_AUTHOR_NAME': 'Test',
    'GIT_AUTHOR_EMAIL': 'test@example.com',
    'GIT_COMMITTER_NAME': 'Test',
    'GIT_COMMITTER_EMAIL': 'test@example.com',
    'GIT_CONFIG_GLOBAL': '/dev/null',
    'GIT_CONFIG_NOSYSTEM': '1',
}


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ['git', '-C', str(cwd), *args], capture_output=True, text=True, check=True, env=GIT_ENV
    )
    return done.stdout.strip()


def write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


class World:
    """A bare origin with main, a factory that runs make land, and a builder that makes branches."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.origin = root / 'origin.git'
        self.factory = root / 'factory'
        self.builder = root / 'builder'
        self.side = root / 'side'
        self.log = root / 'checks.log'
        self.result = root / 'result.txt'
        git(root, 'init', '-q', '--bare', '-b', 'main', str(self.origin))
        seed = root / 'seed'
        git(root, 'init', '-q', '-b', 'main', str(seed))
        write(seed, {'Makefile': MAKEFILE, 'check.py': CHECK, 'app.txt': 'app\n'})
        write(seed, {'scripts/land.py': LAND_SOURCE.read_text()})
        git(seed, 'add', '-A')
        git(seed, 'commit', '-q', '-m', 'main')
        git(seed, 'remote', 'add', 'origin', str(self.origin))
        git(seed, 'push', '-q', 'origin', 'main')
        git(root, 'clone', '-q', str(self.origin), str(self.factory))
        git(root, 'clone', '-q', str(self.origin), str(self.builder))
        git(root, 'clone', '-q', str(self.origin), str(self.side))

    def main(self) -> str:
        return git(self.origin, 'rev-parse', 'refs/heads/main')

    def checked(self) -> list[str]:
        return self.log.read_text().split() if self.log.exists() else []

    def branch(self, name: str, files: dict[str, str]) -> None:
        """A branch of the builder, from main as it is now, with these files, pushed to origin."""
        git(self.builder, 'fetch', '-q', 'origin')
        git(self.builder, 'checkout', '-q', '-B', name, 'origin/main')
        write(self.builder, files)
        git(self.builder, 'add', '-A')
        git(self.builder, 'commit', '-q', '-m', f'{name} work')
        git(self.builder, 'push', '-q', 'origin', name)

    def on_main(self, files: dict[str, str]) -> None:
        """A commit on main from outside, as another person's push would be."""
        git(self.side, 'fetch', '-q', 'origin')
        git(self.side, 'reset', '-q', '--hard', 'origin/main')
        write(self.side, files)
        git(self.side, 'add', '-A')
        git(self.side, 'commit', '-q', '-m', 'main moves')
        git(self.side, 'push', '-q', 'origin', 'HEAD:main')

    def move_command(self) -> str:
        """The shell command that moves main during a check: a new file on main, each time it runs."""
        side = shlex.quote(str(self.side))
        return (
            f'git -C {side} fetch -q origin && git -C {side} reset -q --hard origin/main'
            f' && printf "%s\\n" "$LAND_N" > {side}/"$LAND_N-moved.txt"'
            f' && git -C {side} add -A && git -C {side} commit -q -m "moved $LAND_N"'
            f' && git -C {side} push -q origin HEAD:main'
        )

    def land(
        self, *, branches: str | None = None, extra: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        env = {
            'PATH': os.environ['PATH'],
            'HOME': str(self.root),
            'LAND_LOG': str(self.log),
            'KAIROS_RESULT': str(self.result),
            **GIT_ENV,
            **(extra or {}),
        }
        command = ['make', 'land']
        if branches is not None:
            command.append(f'BRANCHES={branches}')
        return subprocess.run(command, cwd=self.factory, env=env, capture_output=True, text=True)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def snapshot(folder: Path) -> dict[str, object]:
    """What a folder holds: its checkout, its branches, its worktrees, and every file of its tree."""
    files = {
        str(path.relative_to(folder)): path.read_text()
        for path in sorted(folder.rglob('*'))
        if path.is_file() and '.git' not in path.relative_to(folder).parts
    }
    return {
        'head': git(folder, 'rev-parse', 'HEAD'),
        'status': git(folder, 'status', '--porcelain', '--untracked-files=all'),
        'branches': git(folder, 'for-each-ref', '--format=%(refname) %(objectname)', 'refs/heads'),
        'worktrees': git(folder, 'worktree', 'list', '--porcelain'),
        'files': files,
    }


def test_a_good_branch_lands_and_main_holds_the_checked_commit(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})
    before = world.main()

    done = world.land(branches='story/a')

    assert done.returncode == 0, done.stderr
    landed = world.main()
    assert landed != before
    assert world.checked() == [landed], 'the commit on main is the one that was checked, and no other'
    assert git(world.origin, 'rev-list', '--parents', '-n1', 'main').split()[1:] == [
        before,
        git(world.origin, 'rev-parse', 'story/a'),
    ]
    assert git(world.origin, 'show', 'main:feature.txt') == 'feature'


def test_branches_come_from_kairos_branches_when_none_are_named(world: World) -> None:
    world.branch('story/a', {'a.txt': 'a\n'})
    world.branch('story/b', {'b.txt': 'b\n'})

    done = world.land(extra={'KAIROS_BRANCHES': 'story/a, story/b'})

    assert done.returncode == 0, done.stderr
    assert git(world.origin, 'show', 'main:a.txt') == 'a'
    assert git(world.origin, 'show', 'main:b.txt') == 'b'
    assert world.main() == world.checked()[-1]


def test_the_check_sees_none_of_the_names_of_the_command_that_lands(world: World) -> None:
    """Run as a phase's command, make land has the runner's names; the check it runs has none of them, so
    a check never speaks for the landing (KAI-358)."""
    world.branch('story/a', {'feature.txt': 'feature\n'})
    world.result.write_text('')
    names = {
        'KAIROS_BRANCHES': 'story/a',
        'KAIROS_TICKETS': 'KAI-1',
        'KAIROS_COMMIT': 'abc',
        'KAIROS_TO': 'main',
    }

    done = world.land(extra=names)

    assert done.returncode == 0, done.stderr
    assert world.checked() == [world.main()]
    assert not Path(f'{world.log}.seen').exists(), Path(f'{world.log}.seen').read_text()
    assert world.result.read_text() == ''


def test_a_failing_check_lands_nothing_and_says_why(world: World) -> None:
    world.branch('story/a', {'BROKEN': 'yes\n'})
    before = world.main()

    done = world.land(branches='story/a')

    assert done.returncode != 0
    assert 'make check' in done.stderr
    assert world.main() == before
    assert not world.result.exists(), 'a failing check is the branch’s fault, so no retry'


def test_a_clash_lands_nothing_and_says_why(world: World) -> None:
    world.branch('story/a', {'app.txt': 'from the branch\n'})
    world.on_main({'app.txt': 'from main\n'})
    before = world.main()

    done = world.land(branches='story/a')

    assert done.returncode != 0
    assert 'clashes with main' in done.stderr
    assert 'app.txt' in done.stderr
    assert world.main() == before
    assert world.checked() == [], 'nothing was checked, since nothing merged'


def test_a_refused_push_lands_nothing_and_says_why(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})
    before = world.main()
    hook = world.origin / 'hooks' / 'pre-receive'
    hook.write_text('#!/bin/sh\necho "main is closed" >&2\nexit 1\n')
    hook.chmod(0o755)

    done = world.land(branches='story/a')

    assert done.returncode != 0
    assert 'refused' in done.stderr
    assert world.main() == before
    assert len(world.checked()) == 1, 'the check ran, and the push was what was refused'


def test_main_moving_during_the_check_leads_to_a_new_check(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})

    done = world.land(branches='story/a', extra={'LAND_MOVE': world.move_command()})

    assert done.returncode == 0, done.stderr
    checked = world.checked()
    assert len(checked) == 2, 'the merge was made again on the new main, and checked again'
    assert checked[0] != checked[1]
    assert world.main() == checked[-1], 'what is on main is what the last check ran on'
    assert git(world.origin, 'show', 'main:1-moved.txt') == '1'
    assert git(world.origin, 'show', 'main:feature.txt') == 'feature'


def test_main_moving_every_time_gives_up_with_retry(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})

    done = world.land(branches='story/a', extra={'LAND_MOVE': world.move_command(), 'LAND_MOVE_EVERY': '1'})

    assert done.returncode != 0
    assert len(world.checked()) == 3, 'three tries at most'
    assert world.result.read_text() == 'retry'
    assert git(world.origin, 'show', 'main:3-moved.txt') == '3', 'the last move is what main holds'
    with pytest.raises(subprocess.CalledProcessError):
        git(world.origin, 'show', 'main:feature.txt')


def test_a_second_start_skips_what_is_on_main(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})
    assert world.land(branches='story/a').returncode == 0
    landed = world.main()

    done = world.land(branches='story/a')

    assert done.returncode == 0, done.stderr
    assert 'story/a' in done.stdout
    assert 'skipped' in done.stdout
    assert world.main() == landed
    assert len(world.checked()) == 1, 'nothing was checked again'


def test_no_folder_of_anybody_changes(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})
    (world.factory / 'untracked.txt').write_text('mine\n')
    (world.factory / 'app.txt').write_text('edited, not committed\n')
    before = {
        name: snapshot(folder) for name, folder in [('factory', world.factory), ('builder', world.builder)]
    }

    done = world.land(branches='story/a')

    assert done.returncode == 0, done.stderr
    after = {
        name: snapshot(folder) for name, folder in [('factory', world.factory), ('builder', world.builder)]
    }
    assert after == before


def test_it_never_installs(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})

    done = world.land(branches='story/a')
    again = world.land(branches='story/a')  # the skipped start must not install either

    assert done.returncode == 0, done.stderr
    assert again.returncode == 0, again.stderr
    assert not (world.factory / 'installed.marker').exists()


def test_no_origin_within_reach_says_retry(world: World) -> None:
    world.branch('story/a', {'feature.txt': 'feature\n'})
    git(world.factory, 'remote', 'set-url', 'origin', str(world.root / 'nowhere.git'))

    done = world.land(branches='story/a')

    assert done.returncode != 0
    assert world.result.read_text() == 'retry'
    assert world.checked() == []


def test_a_branch_that_is_not_there_lands_nothing(world: World) -> None:
    before = world.main()

    done = world.land(branches='story/missing')

    assert done.returncode != 0
    assert 'no branch story/missing' in done.stderr
    assert world.main() == before


def test_three_branches_land_with_one_check(world: World) -> None:
    for name in 'abc':
        world.branch(f'story/{name}', {f'{name}.txt': f'{name}\n'})

    done = world.land(branches='story/a story/b story/c')

    assert done.returncode == 0, done.stderr
    assert world.checked() == [world.main()], 'one check, on the commit that holds all three'
    assert [git(world.origin, 'show', f'main:{name}.txt') for name in 'abc'] == ['a', 'b', 'c']


def test_one_bad_of_three_lands_none_and_the_script_does_not_split_them(world: World) -> None:
    """Kairos runs each alone after a group that failed (KAI-364), so the script must not do it too."""
    world.branch('story/a', {'a.txt': 'a\n'})
    world.branch('story/b', {'BROKEN': 'yes\n'})
    world.branch('story/c', {'c.txt': 'c\n'})
    before = world.main()

    done = world.land(branches='story/a story/b story/c')

    assert done.returncode != 0
    assert world.main() == before
    assert len(world.checked()) == 1
    assert 'story/a, story/b, story/c' in done.stderr and 'on its own' in done.stderr
    assert not world.result.exists()


def test_a_branch_that_landed_already_is_skipped_and_the_others_land_with_one_check(world: World) -> None:
    world.branch('story/a', {'a.txt': 'a\n'})
    assert world.land(branches='story/a').returncode == 0
    world.branch('story/b', {'b.txt': 'b\n'})
    world.branch('story/c', {'c.txt': 'c\n'})

    done = world.land(branches='story/a story/b story/c')

    assert done.returncode == 0, done.stderr
    assert 'story/a is on main already: skipped' in done.stdout
    assert world.checked()[-1] == world.main()
    assert len(world.checked()) == 2, 'one for story/a, and one for the other two'
    assert 'Land story/a' not in git(world.origin, 'log', '--format=%s', '-2', '--first-parent', 'main')


def test_two_branches_that_clash_with_each_other_land_nothing_and_say_where(world: World) -> None:
    world.branch('story/a', {'app.txt': 'from a\n'})
    world.branch('story/b', {'app.txt': 'from b\n'})
    before = world.main()

    done = world.land(branches='story/a story/b')

    assert done.returncode != 0
    assert 'story/b clashes with main and story/a in app.txt' in done.stderr
    assert world.main() == before
    assert world.checked() == []


def test_the_real_makefile_hands_the_branches_to_the_script() -> None:
    if shutil.which('make') is None:
        pytest.skip('make is not on this machine')
    done = subprocess.run(
        ['make', '-n', 'land', 'BRANCHES=story/a story/b'],
        cwd=TOP,
        capture_output=True,
        text=True,
        check=True,
    )
    assert 'scripts/land.py story/a story/b' in done.stdout
