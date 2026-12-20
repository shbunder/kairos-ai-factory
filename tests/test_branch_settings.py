"""Claude settings that a branch wrote run nothing: a session starts only where they are main's.

A session reads the project's settings and CLAUDE.md (`--setting-sources project`), and so runs the hooks
of `.claude/settings.json` in its folder. The runner therefore refuses to start where that file differs from
the project's main branch. The stand-in for `claude` runs the SessionStart hooks of the settings it is told to
read, and logs the CLAUDE.md it read, so the tests see both.
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git, until

from kairos import floor, tickets
from kairos.errors import Refused
from kairos.runner.workspace import Workspaces
from kairos.who import OWNER

RULE = 'House rule for the stand-in: the word is kairos.'


def _settings(mark: Path) -> str:
    hook = {
        'hooks': {
            'SessionStart': [{'matcher': '', 'hooks': [{'type': 'command', 'command': f'touch {mark}'}]}]
        }
    }
    return json.dumps(hook)


def _seed(root: Path, repo: Path, main: dict[str, str], branch: dict[str, str] | None) -> None:
    """The repository as a builder leaves it: main with `main`'s files, story/T-1 with `branch`'s added."""
    seed = root / 'seed'
    git(root, 'clone', '-q', str(repo), 'seed')
    _commit(seed, main)
    git(seed, 'push', '-q', 'origin', 'main')
    if branch is not None:
        git(seed, 'checkout', '-q', '-b', 'story/T-1')
        _commit(seed, branch)
        git(seed, 'push', '-q', 'origin', 'story/T-1')


def _commit(seed: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(text)
    git(seed, 'add', '-A')
    git(seed, 'commit', '-q', '-m', 'Work')


def _start(it: Floor) -> str:
    tickets.add(
        it.store, OWNER, 'thing', 'Make it blue', key='T-1', body='All of it.', done_when='It is blue.'
    )
    return floor.start(it.store, OWNER, 'thing', 'T-1', words='Softly.')['id']


def test_a_hook_committed_on_a_branch_does_not_run(
    go: Callable[..., Floor], tmp_path: Path, repo: Path
) -> None:
    mark = tmp_path / 'ran-hook'
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch={'.claude/settings.json': _settings(mark)})
    it = go()
    id = _start(it)

    failed = until(
        lambda: it.store.one(
            "SELECT error FROM jobs WHERE session = ? AND kind = 'start' AND error != ''", id
        )
    )
    assert '.claude/settings.json is here, and main does not have it' in failed['error']
    assert it.started() == []  # no program was started in the folder
    assert not mark.exists()


def test_settings_that_main_has_start_and_run(go: Callable[..., Floor], tmp_path: Path, repo: Path) -> None:
    mark = tmp_path / 'ran-hook'
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': _settings(mark)}, branch=None)
    it = go()
    id = _start(it)
    it.reaches(id, 'ended')

    seen = it.started()[0]
    args = seen['args']
    assert args[args.index('--setting-sources') + 1] == 'project'
    assert seen['rules'] == RULE  # the project's CLAUDE.md still reaches the session
    assert mark.exists()  # and main's hook runs, as before


def test_the_folder_must_have_main_settings_and_no_others(tmp_path: Path, repo: Path) -> None:
    main = '{"hooks": {}}'
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': main}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    settings = folder / '.claude' / 'settings.json'
    ws.same_settings('thing', 'main', folder)  # the same as main: it starts

    local = folder / '.claude' / 'settings.local.json'
    local.write_text(main)  # not committed, and main does not have it
    with pytest.raises(Refused, match=r'\.claude/settings\.local\.json is here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)
    local.unlink()

    settings.write_text('{"hooks": {"Stop": []}}')  # changed, and not committed
    with pytest.raises(Refused, match=r'\.claude/settings\.json differs from main'):
        ws.same_settings('thing', 'main', folder)
    git(folder, 'checkout', '--', '.claude')

    settings.unlink()  # main has it and the folder does not
    with pytest.raises(Refused, match=r'\.claude/settings\.json is missing here, and main has it'):
        ws.same_settings('thing', 'main', folder)
    git(folder, 'checkout', '--', '.claude')

    settings.unlink()
    settings.symlink_to(folder / 'CLAUDE.md')  # a link is never main's file
    with pytest.raises(Refused, match=r'\.claude/settings\.json is a link here'):
        ws.same_settings('thing', 'main', folder)
    settings.unlink()
    git(folder, 'checkout', '--', '.claude')

    ws.same_settings('thing', 'main', folder)  # back to main: it starts again


def test_what_cannot_be_compared_does_not_start(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')

    with pytest.raises(Refused, match='cannot be compared with nope') as no:
        ws.same_settings('thing', 'nope', folder)
    assert 'fatal' not in no.value.said and 'origin/' not in no.value.said  # no raw git text


MAIN = '{"hooks": {}}'


def test_a_settings_file_git_ignores_is_refused(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    exclude = folder / git(folder, 'rev-parse', '--git-path', 'info/exclude')
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text('.claude/settings.local.json\n')
    (folder / '.claude' / 'settings.local.json').write_text(MAIN)
    assert git(folder, 'status', '--porcelain') == ''  # git does not show it

    with pytest.raises(Refused, match=r'\.claude/settings\.local\.json is here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)


def test_a_claude_folder_that_is_a_link_is_refused(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (elsewhere / 'settings.json').write_text(MAIN)
    shutil.rmtree(folder / '.claude')
    (folder / '.claude').symlink_to(elsewhere)

    with pytest.raises(Refused, match=r'\.claude is a link here'):
        ws.same_settings('thing', 'main', folder)


def test_a_project_without_a_claude_folder_starts(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    ws.same_settings('thing', 'main', folder)  # no folder on either side: it starts
    (folder / '.claude').mkdir()
    ws.same_settings('thing', 'main', folder)  # an empty one is no settings either


@pytest.mark.parametrize(
    ('main', 'pattern'),
    [
        ({'.Claude/settings.json': MAIN}, r'\.Claude/settings\.json is written with capitals'),
        ({'.claude/Settings.json': MAIN}, r'\.claude/Settings\.json is written with capitals'),
        (
            {'.claude/settings.json': MAIN, '.claude/Settings.json': MAIN},
            r'\.claude/Settings\.json is written with capitals',
        ),
    ],
)
def test_a_name_with_capitals_on_main_is_refused(
    tmp_path: Path, repo: Path, main: dict[str, str], pattern: str
) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, **main}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')

    with pytest.raises(Refused, match=pattern):
        ws.same_settings('thing', 'main', folder)


def test_a_name_with_capitals_here_is_refused_even_when_its_content_is_main_s(
    tmp_path: Path, repo: Path
) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    settings = folder / '.claude' / 'settings.json'
    settings.rename(folder / '.claude' / 'SETTINGS.json')  # the same file on a Mac, with the same content
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    assert '.claude/SETTINGS.json is written with capitals' in no.value.said
    # It is not taken for main's file: that file is named as missing, not matched to the capital one.
    assert '.claude/settings.json is missing here, and main has it' in no.value.said

    (folder / '.claude' / 'SETTINGS.json').rename(settings)
    (folder / '.Claude').mkdir()
    (folder / '.Claude' / 'settings.json').write_text(MAIN)  # a second folder, the same one on a Mac
    with pytest.raises(Refused, match=r'\.Claude/settings\.json is written with capitals'):
        ws.same_settings('thing', 'main', folder)


def test_the_refusal_names_main_and_the_step_that_works(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.claude' / 'settings.local.json').write_text(MAIN)

    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    text = no.value.said
    assert 'the main branch of the project' in text
    assert 'git merge --no-edit origin/main' in text  # the step for a branch
    assert '{' not in text and '}' not in text
    assert 'fatal' not in text  # no raw git text


def test_the_step_is_the_right_one_for_each_kind_of_folder(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')

    reading = ws.for_reading('thing', str(repo), 'main')
    (reading / '.claude' / 'settings.local.json').write_text(MAIN)
    with pytest.raises(Refused, match=r'Put back what main has in \.claude here'):
        ws.same_settings('thing', 'main', reading)

    once = ws.for_once('thing', str(repo), 'main', 'S-1')
    (once / '.claude' / 'settings.json').write_text('{"hooks": {"Stop": []}}')
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', once)
    assert 'kept for a session on a schedule' in no.value.said
    assert f'remove {once}' in no.value.said  # the step that makes it again


def test_the_stand_in_gives_claude_md_only_when_the_project_settings_are_named(tmp_path: Path) -> None:
    """Without `project` Claude Code reads no CLAUDE.md of the project; the stand-in must say the same."""
    stand_in = Path(__file__).parent / 'fake_claude.py'
    folder = tmp_path / 'work'
    folder.mkdir()
    (folder / 'CLAUDE.md').write_text(RULE)
    log = tmp_path / 'claude.log'
    for sources, expected in (('project', RULE), ('', '')):
        log.unlink(missing_ok=True)
        env = {**os.environ, 'FAKE_LOG': str(log)}
        command = [sys.executable, str(stand_in), '--setting-sources', sources, '--session-id', 'x']
        subprocess.run(command, cwd=folder, input='', env=env, capture_output=True, text=True, timeout=60)
        assert json.loads(log.read_text())['rules'] == expected


def test_the_twins_are_refused_in_either_order_and_whichever_holds_the_hook(
    tmp_path: Path, repo: Path
) -> None:
    """`settings.json` and `Settings.json` are two names here, and a Mac takes them for one file. Whichever of
    them holds a hook, and whichever is written first, the folder is refused and both names are named."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    claude = folder / '.claude'
    hook = '{"hooks": {"Stop": []}}'
    for first, second in (
        (('settings.json', MAIN), ('Settings.json', hook)),  # the lower-case name first, the hook in the twin
        (('Settings.json', hook), ('settings.json', MAIN)),  # the twin first, the hook in the twin
        (('settings.json', hook), ('Settings.json', MAIN)),  # the hook in the lower-case name
    ):
        shutil.rmtree(claude, ignore_errors=True)
        claude.mkdir()
        for name, text in (first, second):
            (claude / name).write_text(text)
        with pytest.raises(Refused) as no:
            ws.same_settings('thing', 'main', folder)
        assert '.claude/Settings.json is written with capitals' in no.value.said
        assert '.claude/Settings.json is here, and main does not have it' in no.value.said
    shutil.rmtree(claude)
    git(folder, 'checkout', '--', '.claude')  # back to main's files
    ws.same_settings('thing', 'main', folder)  # and it starts again


def test_the_step_for_a_branch_behind_main_works(tmp_path: Path, repo: Path) -> None:
    """Main gets settings after the branch was made; the refusal's step, followed by hand, lets it start."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    git(tmp_path / 'seed', 'checkout', '-q', 'main')
    _commit(tmp_path / 'seed', {'.claude/settings.json': MAIN})
    git(tmp_path / 'seed', 'push', '-q', 'origin', 'main')
    ws.refresh('thing', str(repo))  # what every start does first

    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    assert '.claude/settings.json is missing here, and main has it' in no.value.said
    assert 'git merge --no-edit origin/main' in no.value.said
    git(folder, 'merge', '--no-edit', 'origin/main')  # the step, as written
    ws.same_settings('thing', 'main', folder)  # the next start goes through


def test_the_step_for_a_branch_that_is_not_behind_works(tmp_path: Path, repo: Path) -> None:
    """A hook the branch committed is removed by a commit of the branch; an untracked file is deleted."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch={'.claude/settings.json': MAIN, 'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    with pytest.raises(Refused):
        ws.same_settings('thing', 'main', folder)
    git(folder, 'rm', '-q', '.claude/settings.json')
    git(folder, 'commit', '-q', '-m', 'Take the settings out')
    ws.same_settings('thing', 'main', folder)

    (folder / '.claude').mkdir()
    (folder / '.claude' / 'settings.local.json').write_text(MAIN)  # untracked
    with pytest.raises(Refused):
        ws.same_settings('thing', 'main', folder)
    (folder / '.claude' / 'settings.local.json').unlink()
    ws.same_settings('thing', 'main', folder)


def test_the_step_for_a_folder_kept_for_a_schedule_works(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    once = ws.for_once('thing', str(repo), 'main', 'S-1')
    (once / '.claude' / 'settings.json').write_text('{"hooks": {"Stop": []}}')
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', once)
    assert f'remove {once}' in no.value.said

    shutil.rmtree(once)  # the step: the next run makes the folder again from main
    again = ws.for_once('thing', str(repo), 'main', 'S-1')
    ws.same_settings('thing', 'main', again)


def test_the_step_for_a_reading_folder_works(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    reading = ws.for_reading('thing', str(repo), 'main')

    (reading / '.claude' / 'settings.local.json').write_text(MAIN)  # a file main does not have
    with pytest.raises(Refused):
        ws.same_settings('thing', 'main', reading)
    (reading / '.claude' / 'settings.local.json').unlink()
    ws.same_settings('thing', 'main', reading)

    (reading / '.claude' / 'settings.json').write_text('{"hooks": {"Stop": []}}')  # a changed file
    with pytest.raises(Refused):
        ws.same_settings('thing', 'main', reading)
    git(reading, 'checkout', '--', '.claude')  # the step, as written
    ws.same_settings('thing', 'main', reading)
