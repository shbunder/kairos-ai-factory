"""Claude settings that a branch wrote run nothing: a session reads no settings of `.claude`, and a session
starts only where `.claude` is main's.

A session is started with no settings source (`--setting-sources` is empty), so Claude Code runs no hook of
`.claude/settings.json` in it, whoever wrote it, and reads no skill or agent of `.claude` either. The
project's CLAUDE.md reaches the session in its prompt, handed over by the runner. The runner still refuses to
start where `.claude` differs from the project's main branch, except for the folders that run nothing
(`rules/`, `output-styles/`), and compares by what git stores. The stand-in for `claude` runs the
SessionStart hooks of the settings it is told to read, and logs the prompt it is given, so the tests see both.
"""

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git, until

from kairos import tickets_write
from kairos.errors import Refused
from kairos.floor import sessions
from kairos.runner.workspace import Workspaces
from kairos.who import OWNER

RULE = 'House rule for the stand-in: the word is kairos.'
MAIN = '{"hooks": {}}'
HOOK = '{"hooks": {"Stop": []}}'
MULTI = '{\n  "hooks": {}\n}\n'


@pytest.fixture
def tells_names_apart(tmp_path: Path) -> None:
    """For a test that puts a look-alike of a name beside it. The usual disk of a Mac cannot hold both:
    there the look-alike is the file itself, which is compared with main as it is."""
    (tmp_path / 'one-name').touch()
    if (tmp_path / 'ONE-NAME').exists():
        pytest.skip('this disk takes names that differ in case for one name')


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
    tickets_write.add(
        it.store, OWNER, 'thing', 'Make it blue', key='T-1', body='All of it.', done_when='It is blue.'
    )
    return sessions.start(it.store, OWNER, 'thing', 'T-1', words='Softly.')['id']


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
    assert '.claude/settings.json is a file here, and main does not have it' in failed['error']
    assert it.started() == []  # no program was started in the folder
    assert not mark.exists()


def test_main_settings_start_but_their_hook_does_not_run(
    go: Callable[..., Floor], tmp_path: Path, repo: Path
) -> None:
    """Even main's own hook does not run in a session: the settings are not read. The CLAUDE.md is."""
    mark = tmp_path / 'ran-hook'
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': _settings(mark)}, branch=None)
    it = go()
    id = _start(it)
    it.reaches(id, 'ended')

    seen = it.started()[0]
    args = seen['args']
    assert args[args.index('--setting-sources') + 1] == ''  # no settings of the project, or of the user
    assert RULE in seen['prompt']  # the project's CLAUDE.md reaches the session, in its prompt
    assert not mark.exists()


def test_the_folder_must_have_main_claude_and_no_others(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    settings = folder / '.claude' / 'settings.json'
    ws.same_settings('thing', 'main', folder)  # the same as main: it starts

    local = folder / '.claude' / 'settings.local.json'
    local.write_text(MAIN)  # not committed, and main does not have it
    with pytest.raises(
        Refused, match=r'\.claude/settings\.local\.json is a file here, and main does not have it'
    ):
        ws.same_settings('thing', 'main', folder)
    local.unlink()

    settings.write_text(HOOK)  # changed, and not committed
    with pytest.raises(Refused, match=r'\.claude/settings\.json differs from main'):
        ws.same_settings('thing', 'main', folder)
    git(folder, 'checkout', '--', '.claude')

    settings.unlink()  # main has it and the folder does not
    with pytest.raises(Refused, match=r'\.claude/settings\.json is missing here, and main has it'):
        ws.same_settings('thing', 'main', folder)
    git(folder, 'checkout', '--', '.claude')

    settings.unlink()
    settings.symlink_to(folder / 'CLAUDE.md')  # a link is never main's file
    with pytest.raises(Refused, match=r'\.claude/settings\.json is a link here, and main has a file'):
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


def test_a_claude_folder_that_is_a_link_is_refused(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (elsewhere / 'settings.json').write_text(MAIN)
    shutil.rmtree(folder / '.claude')
    (folder / '.claude').symlink_to(elsewhere)

    with pytest.raises(Refused, match=r'\.claude is a link here, and main has a folder'):
        ws.same_settings('thing', 'main', folder)


def test_a_project_without_a_claude_folder_starts(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    ws.same_settings('thing', 'main', folder)  # no folder on either side: it starts
    (folder / '.claude').mkdir()
    ws.same_settings('thing', 'main', folder)  # an empty one is no settings either


def test_a_folder_of_the_list_may_differ_from_main(tmp_path: Path, repo: Path) -> None:
    """`rules/` and `output-styles/` are read as text and run nothing: a branch may add to them."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.claude' / 'rules').mkdir()
    (folder / '.claude' / 'rules' / 'house.md').write_text('Write short.')
    (folder / '.claude' / 'output-styles').mkdir()
    (folder / '.claude' / 'output-styles' / 'terse.md').write_text('Terse.')
    ws.same_settings('thing', 'main', folder)  # it starts


def test_a_folder_not_on_the_list_is_refused(tmp_path: Path, repo: Path) -> None:
    """Skills, commands and agents can define hooks and permissions, so a branch's one is refused."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.claude' / 'commands').mkdir()
    (folder / '.claude' / 'commands' / 'go.md').write_text('Go.')
    with pytest.raises(Refused, match=r'\.claude/commands is a folder here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)
    shutil.rmtree(folder / '.claude' / 'commands')

    (folder / '.claude' / 'rules').symlink_to(folder / 'NOTES.md')  # a link is not a folder of the list
    with pytest.raises(Refused, match=r'\.claude/rules is a link here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)


def test_a_name_that_only_folds_to_settings_is_refused(
    tmp_path: Path, repo: Path, tells_names_apart: None
) -> None:
    """The long s folds to `s` in Unicode: such a name is not `settings.json`, and it is not main's."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.claude' / 'settings.json').write_text(MAIN)  # main's file, the same
    ws.same_settings('thing', 'main', folder)

    (folder / '.claude' / '\u017fettings.json').write_text(HOOK)
    with pytest.raises(Refused, match=r'\u017fettings\.json is a file here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)


def test_a_look_alike_of_claude_at_the_top_is_refused_unless_main_has_the_same(
    tmp_path: Path, repo: Path, tells_names_apart: None
) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    for name in ('.Claude', '.CLAUDE'):
        (folder / name).mkdir()
        (folder / name / 'settings.json').write_text(HOOK)
        with pytest.raises(Refused, match=rf'{re.escape(name)} is a folder here, and main does not have it'):
            ws.same_settings('thing', 'main', folder)
        shutil.rmtree(folder / name)
    (folder / '.CLAUDE').symlink_to(folder / 'NOTES.md')
    with pytest.raises(Refused, match=r'\.CLAUDE is a link here, and main does not have it'):
        ws.same_settings('thing', 'main', folder)
    (folder / '.CLAUDE').unlink()
    ws.same_settings('thing', 'main', folder)  # and it starts again


def test_a_look_alike_that_main_has_the_same_starts(tmp_path: Path, repo: Path) -> None:
    _seed(
        tmp_path,
        repo,
        main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN, '.Claude/settings.json': MAIN},
        branch=None,
    )
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    ws.same_settings('thing', 'main', folder)


def test_a_line_end_difference_git_stores_is_refused_and_eol_crlf_starts(tmp_path: Path, repo: Path) -> None:
    """`eol=crlf` on main makes a checkout write CRLF; git stores LF, so that is main's file: it starts."""
    _seed(
        tmp_path,
        repo,
        main={
            'CLAUDE.md': RULE,
            '.gitattributes': '.claude/settings.json eol=crlf\n',
            '.claude/settings.json': MULTI,
        },
        branch={'NOTES.md': 'x'},
    )
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    settings = folder / '.claude' / 'settings.json'
    assert settings.read_bytes() == MULTI.replace('\n', '\r\n').encode()  # the checkout wrote CRLF
    ws.same_settings('thing', 'main', folder)

    settings.write_bytes(MULTI.replace('{}', '{"Stop": []}').replace('\n', '\r\n').encode())
    with pytest.raises(Refused, match=r'\.claude/settings\.json differs from main'):
        ws.same_settings('thing', 'main', folder)


def test_a_crlf_copy_of_main_settings_without_eol_rule_is_refused(tmp_path: Path, repo: Path) -> None:
    """Only the line ends differ, and git stores them differently: a change, since no attribute says CRLF is
    main's way. The working copy is not committed."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MULTI}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    ws.same_settings('thing', 'main', folder)

    (folder / '.claude' / 'settings.json').write_bytes(MULTI.replace('\n', '\r\n').encode())
    with pytest.raises(Refused, match=r'\.claude/settings\.json differs from main'):
        ws.same_settings('thing', 'main', folder)


def test_a_branch_that_commits_crlf_where_main_has_lf_is_refused(tmp_path: Path, repo: Path) -> None:
    """The committed bytes differ only in line ends: git stores another object, so the branch changed it."""
    _seed(
        tmp_path,
        repo,
        main={'CLAUDE.md': RULE, '.claude/settings.json': MULTI},
        branch={'.claude/settings.json': MULTI.replace('\n', '\r\n')},
    )
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    with pytest.raises(Refused, match=r'\.claude/settings\.json differs from main'):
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
    assert 'rm -rf <entry>' in text  # the step for a branch
    assert '{' not in text and '}' not in text
    assert 'fatal' not in text  # no raw git text


def test_the_step_is_the_right_one_for_each_kind_of_folder(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')

    reading = ws.for_reading('thing', str(repo), 'main')
    (reading / '.claude' / 'settings.local.json').write_text(MAIN)
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', reading)
    assert f'In {reading}, for each entry named above' in no.value.said

    once = ws.for_once('thing', str(repo), 'main', 'S-1')
    (once / '.claude' / 'settings.json').write_text(HOOK)
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', once)
    assert 'kept for a session on a schedule' in no.value.said
    assert f'remove {once}' in no.value.said  # the step that makes it again


def test_the_step_for_a_settings_file_main_has_works_in_a_branch_folder(tmp_path: Path, repo: Path) -> None:
    """A branch changed main's file and committed it. The step, followed by hand: the file is main's again."""
    _seed(
        tmp_path,
        repo,
        main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN},
        branch={'.claude/settings.json': HOOK},
    )
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    assert '.claude/settings.json differs from main' in no.value.said
    assert 'git checkout origin/main --' in no.value.said

    (folder / '.claude' / 'settings.json').unlink()  # where main has it, the step: rm -rf, then checkout
    git(folder, 'checkout', 'origin/main', '--', '.claude/settings.json')
    git(folder, 'commit', '-q', '-am', 'Put main settings back')
    ws.same_settings('thing', 'main', folder)  # the next start goes through


def test_the_step_for_a_settings_file_main_lacks_works_in_a_branch_folder(tmp_path: Path, repo: Path) -> None:
    """A hook the branch committed, in a file main does not have: the step removes it, and the next start goes
    through."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.claude').mkdir()
    (folder / '.claude' / 'settings.json').write_text(HOOK)
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'A hook')
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    assert '.claude/settings.json is a file here, and main does not have it' in no.value.said

    # main lacks it, so the step: git rm -rf --ignore-unmatch, then rm -rf, then commit
    git(folder, 'rm', '-rf', '--ignore-unmatch', '.claude/settings.json')
    shutil.rmtree(folder / '.claude' / 'settings.json', ignore_errors=True)
    git(folder, 'commit', '-q', '-m', 'Take the hook out')
    ws.same_settings('thing', 'main', folder)  # and it starts


def test_the_step_for_an_untracked_file_works_in_a_branch_folder(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.claude' / 'settings.local.json').write_text(HOOK)  # not committed
    with pytest.raises(Refused):
        ws.same_settings('thing', 'main', folder)
    shutil.rmtree(folder / '.claude' / 'settings.local.json', ignore_errors=True)  # the step: rm -rf
    (folder / '.claude' / 'settings.local.json').unlink()
    ws.same_settings('thing', 'main', folder)


def test_a_branch_only_behind_main_starts(tmp_path: Path, repo: Path) -> None:
    """Main gets settings after the branch was made. The branch did not change them, so it is not a change of
    the branch: it starts, and main's file is not needed in the branch to do so."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    git(tmp_path / 'seed', 'checkout', '-q', 'main')
    _commit(tmp_path / 'seed', {'.claude/settings.json': MAIN})
    git(tmp_path / 'seed', 'push', '-q', 'origin', 'main')
    ws.refresh('thing', str(repo))  # what every start does first

    ws.same_settings('thing', 'main', folder)  # it starts
    assert not (folder / '.claude' / 'settings.json').exists()


def test_a_file_main_removed_that_the_branch_keeps_starts_and_a_change_to_it_is_refused(
    tmp_path: Path, repo: Path
) -> None:
    """Main removed a file after the branch was made (as it did to a review agent): the branch still has it as
    it was, so it starts. A change the branch made to that file is the branch's, and it is refused."""
    _seed(
        tmp_path,
        repo,
        main={
            'CLAUDE.md': RULE,
            '.claude/settings.json': MAIN,
            '.claude/agents/test-critic.md': 'Old review agent.',
        },
        branch={'NOTES.md': 'x'},
    )
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    git(tmp_path / 'seed', 'checkout', '-q', 'main')
    git(tmp_path / 'seed', 'rm', '-q', '.claude/agents/test-critic.md')
    git(tmp_path / 'seed', 'commit', '-q', '-m', 'Remove the review agent')
    git(tmp_path / 'seed', 'push', '-q', 'origin', 'main')
    ws.refresh('thing', str(repo))
    ws.same_settings('thing', 'main', folder)  # the branch has the file as it was: it starts

    (folder / '.claude' / 'agents' / 'test-critic.md').write_text('Changed by the branch.')
    with pytest.raises(
        Refused, match=r'\.claude/agents/test-critic\.md is a file here, and main does not have it'
    ):
        ws.same_settings('thing', 'main', folder)


def test_the_step_for_a_look_alike_at_the_top_works(
    tmp_path: Path, repo: Path, tells_names_apart: None
) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / '.Claude').mkdir()
    (folder / '.Claude' / 'settings.json').write_text(HOOK)
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'A look-alike')
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    assert '.Claude is a folder here, and main does not have it' in no.value.said  # the folder, once

    git(folder, 'rm', '-rf', '--ignore-unmatch', '.Claude')  # where main does not have it: the step
    shutil.rmtree(folder / '.Claude', ignore_errors=True)
    git(folder, 'commit', '-q', '-m', 'Take it out')
    ws.same_settings('thing', 'main', folder)


def test_the_step_for_a_folder_kept_for_a_schedule_works(tmp_path: Path, repo: Path) -> None:
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch=None)
    ws = Workspaces(tmp_path / 'kairos')
    once = ws.for_once('thing', str(repo), 'main', 'S-1')
    (once / '.claude' / 'settings.json').write_text(HOOK)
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
    (reading / '.claude' / 'settings.local.json').unlink()  # the step: rm -rf
    ws.same_settings('thing', 'main', reading)

    (reading / '.claude' / 'settings.json').write_text(HOOK)  # a changed file
    with pytest.raises(Refused):
        ws.same_settings('thing', 'main', reading)
    (reading / '.claude' / 'settings.json').unlink()  # the step: rm -rf, then checkout from main
    git(reading, 'checkout', 'origin/main', '--', '.claude/settings.json')
    ws.same_settings('thing', 'main', reading)


def test_a_folder_main_does_not_have_is_named_once_and_a_long_list_is_cut(tmp_path: Path, repo: Path) -> None:
    """A whole copy of a repository under `.claude` once made a refusal of 6 MB, one entry for each file."""
    _seed(tmp_path, repo, main={'CLAUDE.md': RULE, '.claude/settings.json': MAIN}, branch={'NOTES.md': 'x'})
    ws = Workspaces(tmp_path / 'kairos')
    folder = ws.for_branch('thing', str(repo), 'main', 'story/T-1')
    deep = folder / '.claude' / 'scratch' / 'landing' / 'src'
    deep.mkdir(parents=True)
    for n in range(300):
        (deep / f'file{n}.py').write_text('x')
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    assert '.claude/scratch is a folder here, and main does not have it' in no.value.said
    assert 'landing' not in no.value.said and len(no.value.said) < 1500  # what is in it is not named

    shutil.rmtree(folder / '.claude' / 'scratch')
    for n in range(50):
        (folder / '.claude' / f'extra{n:02}.json').write_text('{}')
    with pytest.raises(Refused) as no:
        ws.same_settings('thing', 'main', folder)
    assert 'extra19.json is a file here' in no.value.said and 'extra20.json' not in no.value.said
    assert 'and 30 more, named once these are as main has them' in no.value.said
