"""A project of two branches on real git (KAI-320): a ticket's branch starts from `next`, and what its session
is told stays main's. The runner tells where each branch is on the branches the project lists, and where main
is. Each rule is held by a test that fails without it."""

from collections.abc import Callable
from pathlib import Path

from conftest import Floor, git, until

from kairos import projects, tickets_write
from kairos.floor import sessions
from kairos.runner.workspace import Workspaces
from kairos.who import OWNER

RULE = 'House rule for the stand-in: the word is kairos.'
UNPROVEN = 'A rule that is only on next: the word is other.'
HOOK = '{"hooks": {"SessionStart": []}}'


def _seed(root: Path, repo: Path, on_next: dict[str, str]) -> Path:
    """main with the house rule, and next with `on_next` on top of it."""
    seed = root / 'seed'
    git(root, 'clone', '-q', str(repo), 'seed')
    _commit(seed, {'CLAUDE.md': RULE})
    git(seed, 'push', '-q', 'origin', 'main')
    git(seed, 'checkout', '-q', '-b', 'next')
    _commit(seed, on_next)
    git(seed, 'push', '-q', 'origin', 'next')
    return seed


def _commit(seed: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(text)
    git(seed, 'add', '-A')
    git(seed, 'commit', '-q', '-m', 'Work')


def _start(it: Floor) -> str:
    projects.update(it.store, OWNER, 'thing', settings={'branches': ['next', 'main'], 'start': 'next'})
    tickets_write.add(it.store, OWNER, 'thing', 'Make it blue', key='T-1', body='All.', done_when='Blue.')
    return sessions.start(it.store, OWNER, 'thing', 'T-1')['id']


def test_a_ticket_starts_from_next_and_its_session_is_told_mains_rules(
    go: Callable[..., Floor], tmp_path: Path, repo: Path
) -> None:
    _seed(tmp_path, repo, {'CLAUDE.md': UNPROVEN, 'NEXT.md': 'on next\n'})
    it = go()
    id = _start(it)
    it.reaches(id, 'ended')

    assert (it.root / 'thing' / 'work' / 'story--T-1' / 'NEXT.md').is_file()  # its branch began on next
    prompt = it.started()[0]['prompt']
    assert RULE in prompt and UNPROVEN not in prompt  # the memory is main's, the proven one


def test_a_change_of_claude_that_is_only_on_next_does_not_count_for_sessions(
    go: Callable[..., Floor], tmp_path: Path, repo: Path
) -> None:
    _seed(tmp_path, repo, {'.claude/settings.json': HOOK})
    it = go()
    id = _start(it)

    failed = until(
        lambda: it.store.one(
            "SELECT error FROM jobs WHERE session = ? AND kind = 'start' AND error != ''", id
        )
    )
    assert '.claude/settings.json is a file here, and main does not have it' in failed['error']
    assert it.started() == []


def test_the_runner_tells_main_and_whether_each_branch_is_on_next(tmp_path: Path, repo: Path) -> None:
    seed = _seed(tmp_path, repo, {'NEXT.md': 'on next\n'})
    git(seed, 'checkout', '-q', '-b', 'story/T-1')
    _commit(seed, {'a.txt': 'a\n'})
    git(seed, 'push', '-q', 'origin', 'story/T-1')
    git(seed, 'checkout', '-q', '-b', 'story/T-2', 'main')
    _commit(seed, {'b.txt': 'b\n'})
    git(seed, 'push', '-q', 'origin', 'story/T-2')
    git(seed, 'checkout', '-q', 'next')
    git(seed, 'merge', '-q', '--no-edit', 'story/T-1')
    git(seed, 'push', '-q', 'origin', 'next')
    spaces = Workspaces(tmp_path / 'runner')
    spaces.refresh('thing', str(repo))

    found = {one['name']: one for one in spaces.branches('thing', 'main', ['next', 'main'])}
    assert found['main']['commit'] == git(seed, 'rev-parse', 'main')  # the hub sees where main is
    assert found['story/T-1']['on_branches'] == {'next': True} and found['story/T-1']['landed'] is False
    assert found['story/T-2']['on_branches'] == {'next': False}

    alone = {one['name']: one for one in spaces.branches('thing', 'main')}  # a project with one branch
    assert 'main' not in alone and 'on_branches' not in alone['story/T-1']
