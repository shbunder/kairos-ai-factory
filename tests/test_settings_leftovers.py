"""Harmless leftovers in `.claude` do not stop a start; a change that a branch made to what runs still does.

What stops nothing: a folder of the list (`worktrees` is one: Claude Code keeps the git worktrees it makes
there), an untracked entry that main's own `.gitignore` ignores (a cache, say), and anything the branch did
not change since the commit it left main at. What still stops a start: an untracked or changed name Claude
Code reads, when main does not have it the same, and a branch's own `.gitignore` does not excuse it. A
refusal never advises `rm -rf` on a folder that is, or holds, a git worktree.
"""

import re
from pathlib import Path

import pytest
from conftest import git
from test_branch_settings import HOOK, MAIN, RULE, _seed, _settings

from kairos.errors import Refused
from kairos.runner.workspace import Workspaces


def _forced(root: Path, repo: Path, files: dict[str, str]) -> None:
    """A branch that commits files main ignores: `git add -f`, as a builder must, past main's ignore."""
    _seed(
        root,
        repo,
        main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN, '.gitignore': '.claude/\n'},
        branch=None,
    )
    seed = root / 'seed'
    git(seed, 'checkout', '-q', '-b', 'story/T-1')
    for name, text in files.items():
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(text)
    git(seed, 'add', '-f', '-A')
    git(seed, 'commit', '-q', '-m', 'Work')
    git(seed, 'push', '-q', 'origin', 'story/T-1')


def _folder(tmp_path: Path, repo: Path) -> tuple[Workspaces, Path]:
    ws = Workspaces(tmp_path / 'kairos')
    return ws, ws.for_branch('thing', str(repo), 'main', 'story/T-1')


def test_a_git_worktree_in_claude_worktrees_of_the_main_clone_starts(tmp_path: Path, repo: Path) -> None:
    """The landing of the owner keeps its worktree in `.claude/worktrees`, with a `.claude` of its own in use:
    the orchestrator starts in the main clone, and nothing there is read, so it starts."""
    mark = tmp_path / 'ran-hook'
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    ws.refresh('thing', str(repo))
    main = ws.clone('thing')
    landing = main / '.claude' / 'worktrees' / 'landing'
    git(main, 'worktree', 'add', '-q', '-b', 'landing', str(landing))
    (landing / '.claude' / 'hooks').mkdir(parents=True)
    (landing / '.claude' / 'settings.json').write_text(_settings(mark))
    (landing / '.claude' / 'hooks' / 'pre.sh').write_text('#!/bin/sh\n')
    git(landing, 'add', '-A')
    git(landing, 'commit', '-q', '-m', 'Landing settings')
    assert str(landing) in git(main, 'worktree', 'list')  # registered, and in use

    ws.same_settings('thing', 'main', main)  # it starts
    assert not mark.exists()


def test_a_file_in_claude_worktrees_is_still_refused(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws, folder = _folder(tmp_path, repo)
    (folder / '.claude' / 'worktrees').write_text('not a folder')
    with pytest.raises(Refused, match=r'\.claude/worktrees is a file here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)


def test_an_untracked_entry_main_ignores_starts(tmp_path: Path, repo: Path) -> None:
    """A hook's cache in `.claude/.cache`, ignored by main's `.gitignore`: it stops nothing."""
    _seed(
        tmp_path,
        repo,
        main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN, '.gitignore': '.claude/.cache/\n'},
        branch={'NOTES.md': 'x'},
    )
    ws, folder = _folder(tmp_path, repo)
    (folder / '.claude' / '.cache').mkdir()
    (folder / '.claude' / '.cache' / 'entry.bin').write_bytes(b'\0\1')
    ws.same_settings('thing', 'main', folder)  # it starts


def test_an_ignored_entry_that_is_tracked_by_the_branch_is_refused(tmp_path: Path, repo: Path) -> None:
    """Ignored by main, but committed by the branch: that is the branch's own file, and it is refused."""
    _forced(tmp_path, repo, {'.claude/.cache/entry.bin': 'x'})
    ws, folder = _folder(tmp_path, repo)
    with pytest.raises(Refused, match=r'\.claude/\.cache is a folder here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)


def test_the_branch_own_gitignore_does_not_excuse_an_entry(tmp_path: Path, repo: Path) -> None:
    """Only main's `.gitignore` counts: a branch that ignores its own cache has still changed `.claude`."""
    _seed(
        tmp_path,
        repo,
        main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN},
        branch={'NOTES.md': 'x', '.gitignore': '.claude/.cache/\n'},
    )
    ws, folder = _folder(tmp_path, repo)
    (folder / '.claude' / '.cache').mkdir()
    (folder / '.claude' / '.cache' / 'entry.bin').write_bytes(b'\0')
    with pytest.raises(Refused, match=r'\.claude/\.cache is a folder here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)


@pytest.mark.parametrize(
    ('pattern', 'made', 'named'),
    [
        ('.claude/settings.local.json', '.claude/settings.local.json', '.claude/settings.local.json'),
        ('.claude/agents/', '.claude/agents/review.md', '.claude/agents'),
        ('.claude/skills/', '.claude/skills/go/SKILL.md', '.claude/skills'),
        ('.claude/commands/', '.claude/commands/go.md', '.claude/commands'),
        ('.claude/workflows/', '.claude/workflows/run.js', '.claude/workflows'),
        ('.claude/hooks/', '.claude/hooks/pre.sh', '.claude/hooks'),
        ('.claude/CLAUDE.md', '.claude/CLAUDE.md', '.claude/CLAUDE.md'),
    ],
)
def test_an_ignored_name_claude_reads_is_still_refused(
    tmp_path: Path, repo: Path, pattern: str, made: str, named: str
) -> None:
    _seed(
        tmp_path,
        repo,
        main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN, '.gitignore': pattern + '\n'},
        branch={'NOTES.md': 'x'},
    )
    ws, folder = _folder(tmp_path, repo)
    (folder / made).parent.mkdir(parents=True, exist_ok=True)
    (folder / made).write_text(HOOK)
    with pytest.raises(Refused, match=re.escape(named) + ' is '):
        ws.same_settings('thing', 'main', folder)


def test_a_refusal_never_advises_rm_rf_for_a_git_worktree(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws, folder = _folder(tmp_path, repo)
    wt = folder / '.claude' / 'scratch' / 'wt'  # a folder that holds a git worktree, not in main
    wt.mkdir(parents=True)
    (wt / '.git').write_text('gitdir: /nowhere\n')

    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    text = no.value.said
    assert '.claude/scratch is a folder here, and main does not have it' in text
    assert 'rm -rf .claude/scratch' not in text  # no step removes it with rm -rf
    assert 'git worktree remove <entry>' in text
    assert 'first check that nothing works there' in text
    assert '{' not in text and '}' not in text


def test_a_settings_file_a_branch_adds_is_refused_even_when_main_ignores_claude(
    tmp_path: Path, repo: Path
) -> None:
    """Main ignores all of `.claude`: a settings file the branch commits is still a change, and refused."""
    _forced(tmp_path, repo, {'.claude/settings.json': _settings(tmp_path / 'ran-hook')})
    ws, folder = _folder(tmp_path, repo)
    with pytest.raises(Refused, match=r'\.claude/settings\.json is a file here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)
