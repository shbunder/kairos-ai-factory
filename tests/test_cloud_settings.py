"""A project with its own Claude settings works in Claude's cloud only while those settings, and every file
their hooks use, are as on the project's main branch (KAI-368)."""

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git

from kairos import projects, tickets_write
from kairos.floor import place
from kairos.floor import sessions as floor_sessions
from kairos.runner.agents import claude_settings
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.who import OWNER

tmux = pytest.mark.skipif(shutil.which('tmux') is None, reason='the cloud is reached through tmux')

SETTINGS = '.claude/settings.json'
GUARD = 'tools/guard.sh'  # outside .claude, so only the rule of the cloud looks at it
RULES = 'tools/rules.sh'


def hook(command: str, **more: object) -> str:
    one = {'type': 'command', 'command': command, **more}
    return json.dumps({'permissions': {'allow': ['Bash(ls)']}, 'hooks': {'Stop': [{'hooks': [one]}]}})


MAIN = {
    SETTINGS: hook(f'"$CLAUDE_PROJECT_DIR"/{GUARD}', timeout=60),
    GUARD: f"""#!/bin/sh
# Blocks what the rules don't allow: it's read from the session.
. "$CLAUDE_PROJECT_DIR"/{RULES}
command=$(jq -r '.tool_input.command // empty')

block() {{
    echo "Blocked: $1 (see the rules; all of them)" >&2
    exit 2
}}

if echo "$command" | grep -Eq '(^|[;&|(] *)git +push[^;&|]*--force'; then
    block "no force pushes."
fi
[ -f "$CLAUDE_PROJECT_DIR"/tools/words.txt ] && exit 0
exit 0
""",
    RULES: 'limit=3\n',
    'tools/words.txt': 'one\n',
}


def commit(folder: Path, files: dict[str, str | None]) -> None:
    """These files with these words; None takes one away."""
    for name, text in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            file.unlink()
        else:
            file.write_text(text)
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'Work')


@pytest.fixture
def cloud(go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch) -> Floor:
    monkeypatch.setattr(ClaudeCloud, 'look', 0.2)
    monkeypatch.delenv('KAIROS_RUNNER')
    it = go(agents=('claude-code', 'claude-cloud'))
    agents = projects.get(it.store, 'thing')['settings']['agents']
    agents = [{**one, 'runs': '', 'cloud': True} if one['id'] == 'builder' else one for one in agents]
    projects.update(it.store, OWNER, 'thing', settings={'agents': agents})
    return it


def branch_with(repo: Path, main: dict[str, str], branch: dict[str, str | None]) -> None:
    """Main on the server has `main`, and story/T-1 has the changes of `branch` on it."""
    work = repo.parent / 'first'
    commit(work, dict(main))
    git(work, 'push', '-q', str(repo), 'main')
    git(work, 'checkout', '-q', '-b', 'story/T-1')
    commit(work, branch)
    git(work, 'push', '-q', str(repo), 'story/T-1')


def start(cloud: Floor) -> dict[str, object]:
    return floor_sessions.start(cloud.store, OWNER, 'thing', 'T-1')


@tmux
def test_a_branch_with_the_settings_and_hooks_of_main_starts_in_the_cloud(cloud: Floor, repo: Path) -> None:
    branch_with(repo, MAIN, {'src/new.py': 'print(1)\n'})
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    one = start(cloud)
    assert one['agent'] == 'claude-cloud'
    assert cloud.reaches(one['id'], 'ended')['address']


REFUSED = {
    'changed settings': (MAIN, {SETTINGS: hook('echo hello')}, SETTINGS),
    'added settings': ({}, {SETTINGS: hook('echo hello')}, SETTINGS),
    'more settings': (MAIN, {'.claude/settings.local.json': '{}'}, '.claude/settings.local.json'),
    'removed settings': (MAIN, {SETTINGS: None}, SETTINGS),
    'a changed hook file': (MAIN, {GUARD: '#!/bin/sh\nexit 0\n'}, f'uses {GUARD}, which is'),
    'a hook that cannot be told': ({SETTINGS: hook('make check')}, {}, 'starts make, and which files'),
}


@tmux
@pytest.mark.parametrize('case', REFUSED)
def test_a_refused_branch_says_why_on_its_ticket_and_goes_to_a_machine(
    cloud: Floor, repo: Path, case: str
) -> None:
    main, branch, why = REFUSED[case]
    branch_with(repo, main, branch)
    before = git(repo, 'rev-parse', 'story/T-1')
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    for _ in range(place.CLOUD_TRIES):
        one = start(cloud)
        assert one['agent'] == 'claude-cloud'
        failed = cloud.reaches(one['id'], 'failed')
        assert why in failed['waiting'] and "Claude's cloud" in failed['waiting']
        assert failed['failed_for'] == 'crash'  # Kairos starts it again by itself, until it takes a machine
    told = cloud.store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'trouble'")
    assert any(why in line['text'] for line in told)
    assert not any(one['args'][0] == '--cloud' for one in cloud.started())
    assert git(repo, 'rev-parse', 'story/T-1') == before
    assert start(cloud)['agent'] == 'claude-code'


# The rule itself, on a repository with no runner


@pytest.fixture
def judge(tmp_path: Path) -> Callable[..., str]:
    folder = tmp_path / 'judged'
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')

    def run(*words: str) -> str:
        return subprocess.run(
            ['git', *words], cwd=folder, capture_output=True, text=True, check=True
        ).stdout.strip()

    def judged(main: dict[str, str], branch: dict[str, str | None], known: bool = True) -> str:
        commit(folder, dict(main))
        tip = run('rev-parse', 'HEAD')
        commit(folder, branch)
        return claude_settings.why_not(run, tip if known else '', 'main')

    return judged


@pytest.mark.parametrize(
    'other', [RULES, 'tools/words.txt'], ids=['a file its file sources', 'a file it only reads']
)
def test_a_change_further_down_is_found(judge: Callable[..., str], other: str) -> None:
    assert f'uses {other}, which is a link or not as main has it' in judge(MAIN, {other: 'exit 0\n'})


@pytest.mark.parametrize('case', [name for name in REFUSED if 'settings' in name])
def test_settings_other_than_on_main_are_refused(judge: Callable[..., str], case: str) -> None:
    """Also without the runner's own look at .claude, which comes before it."""
    main, branch, why = REFUSED[case]
    assert f'{why} is not as main has it' in judge(main, branch)


def test_a_hook_file_that_is_gone_is_refused(judge: Callable[..., str]) -> None:
    assert GUARD in judge(MAIN, {GUARD: None})


def test_a_branch_behind_new_settings_of_main_is_refused(judge: Callable[..., str]) -> None:
    """What counts is main as it is now: the owner may have taken a hook back."""
    assert SETTINGS in judge({**MAIN, SETTINGS: hook('true')}, {SETTINGS: MAIN[SETTINGS]})


def test_settings_that_cannot_be_compared_are_refused_and_none_are_not(judge: Callable[..., str]) -> None:
    assert judge({'a.txt': 'a'}, {}, known=False) == ''
    assert 'cannot be compared with main' in judge(MAIN, {}, known=False)


def test_a_settings_folder_that_is_a_link_is_refused(judge: Callable[..., str], tmp_path: Path) -> None:
    (tmp_path / 'judged' / '.claude').symlink_to('elsewhere')
    assert '.claude is no folder' in judge({'elsewhere/settings.json': MAIN[SETTINGS]}, {})


@pytest.mark.parametrize('command', [
    'true', 'echo "Do not run make; ./it" >&2', "jq -r '.a // empty' | head -40", 'x=$(date) && echo "$x"',
    f'sh "$CLAUDE_PROJECT_DIR/{RULES}"', f'bash ${{CLAUDE_PROJECT_DIR}}/{RULES} 2>/dev/null || exit 0',
])  # fmt: skip
def test_a_command_that_can_be_followed_is_let_through(judge: Callable[..., str], command: str) -> None:
    assert judge({**MAIN, SETTINGS: hook(command)}, {'src/new.py': 'x'}) == ''


@pytest.mark.parametrize('command', [
    'make', 'python3 "$CLAUDE_PROJECT_DIR"/tools/x.py', f'./{RULES}', RULES, 'sh -c "true"', 'echo hi | sh',
    'sh < tools/words.txt', 'eval "$x"', '$x', 'echo `make`', 'echo "$(make)"', 'x=$(make)', 'echo a#b; make',
    'true && make', 'true\nmake', 'if true; then make; fi', '! make', 'PATH=tools:$PATH', 'x=1 make',
    '>/dev/null make', 'cat "$CLAUDE_PROJECT_DIR/$x"', 'cat tools/*.txt', 'cat <<END\nEND', 'cat ../x',
    f'"$CLAUDE_PROJECT_DIR"/{GUARD}x', '"$CLAUDE_PROJECT_DIR"/tools/x.py', "echo 'open",
    f'echo "{"$aaaaaaaaaaaa " * 40}$(make)"',
])  # fmt: skip
def test_a_command_that_cannot_be_followed_is_refused(judge: Callable[..., str], command: str) -> None:
    files = {**MAIN, SETTINGS: hook(command), 'tools/x.py': '#!/usr/bin/env python3\n'}
    assert 'cannot be ' in judge(files, {}) or 'together while it runs' in judge(files, {})


@pytest.mark.parametrize('settings', [
    '{"env": {"BASH_ENV": "x"}}', '{"statusLine": {"type": "command", "command": "true"}}', 'no json', '[]',
    '{"hooks": {"Stop": [{"hooks": [{"type": "agent", "prompt": "x"}]}]}}', '{"hooks": {"Stop": [3]}}',
    hook('true', **{'shell': 'powershell'}), hook('true', args=['x']),
])  # fmt: skip
def test_settings_that_may_start_something_else_are_refused(judge: Callable[..., str], settings: str) -> None:
    assert SETTINGS in judge({SETTINGS: settings}, {})


def test_a_hook_file_that_is_a_link_is_refused(judge: Callable[..., str], tmp_path: Path) -> None:
    (tmp_path / 'judged' / 'tools').mkdir()
    (tmp_path / 'judged' / GUARD).symlink_to('real.sh')
    assert f'uses {GUARD}, which is a link' in judge({SETTINGS: MAIN[SETTINGS]}, {})


def test_a_file_named_through_a_linked_folder_is_refused(judge: Callable[..., str], tmp_path: Path) -> None:
    (tmp_path / 'judged' / 'l').symlink_to('r')
    files = {SETTINGS: hook('grep -qf "$CLAUDE_PROJECT_DIR"/l/allowed.txt'), 'r/allowed.txt': 'a\n'}
    assert 'uses l, which is a link' in judge(files, {'r/allowed.txt': 'b\n'})


def test_a_name_with_a_space_in_single_quotes_is_compared_too(judge: Callable[..., str]) -> None:
    files = {SETTINGS: hook("grep -qf 'r/allowed words.txt'"), 'r/allowed words.txt': 'a\n'}
    assert 'uses r/allowed words.txt, which is' in judge(files, {'r/allowed words.txt': 'b\n'})


@pytest.mark.parametrize('command', [
    'grep -r x "$CLAUDE_PROJECT_DIR"', 'grep -r x .', 'cat "$CLAUDE_PROJECT_DIR"/', 'grep -r x ./',
    'grep -r x ${CLAUDE_PROJECT_DIR}', 'jq . "$CLAUDE_PROJECT_DIR"',
])  # fmt: skip
def test_a_hook_that_reads_the_whole_project_is_refused(judge: Callable[..., str], command: str) -> None:
    assert 'the whole folder' in judge({**MAIN, SETTINGS: hook(command)}, {})


@pytest.mark.parametrize('command', [
    "jq . | head -3", "jq -r . | head -3", '[ -d "$CLAUDE_PROJECT_DIR" ] && exit 0', 'f () { true; }; f',
])  # fmt: skip
def test_a_look_at_the_project_folder_itself_is_let_through(judge: Callable[..., str], command: str) -> None:
    assert judge({**MAIN, SETTINGS: hook(command)}, {'src/new.py': 'x'}) == ''


@pytest.mark.parametrize('command', [
    'grep -rq secret', 'grep -Rq secret', 'grep -qr secret', 'grep --recursive secret', 'grep --rec secret',
    'grep -d recurse secret', 'grep -drecurse secret', 'grep --directories=recurse secret',
])  # fmt: skip
def test_a_grep_through_folders_is_refused(judge: Callable[..., str], command: str) -> None:
    """With no folder named, grep -r searches the one it runs in: the project."""
    assert 'the whole folder' in judge({**MAIN, SETTINGS: hook(command)}, {})


@pytest.mark.parametrize('command', [
    'grep -rq secret $PWD', 'grep -q secret $PWD', 'o=-r; grep $o secret', 'o=-r; grep "${o}q" secret',
    'd=$(jq -r .cwd); grep -rq secret "$d"', 'f=$(jq -r .file); cat "$f"',
    'grep -q x "$CLAUDE_PROJECT_DIR$x"',
])  # fmt: skip
def test_a_value_given_to_a_program_that_reads_is_refused(judge: Callable[..., str], command: str) -> None:
    """A value may be an option, such as -r, or any file, and what it holds is not known before it runs."""
    assert 'cannot be told' in judge({**MAIN, SETTINGS: hook(command)}, {})


@pytest.mark.parametrize(
    'command',
    ['grep -q x $(pwd)', 'grep -rq secret $(pwd)', '$(echo make)', 'x= $(echo make)', 'echo $(date)'],
)
def test_the_output_of_a_command_in_a_command_is_refused(judge: Callable[..., str], command: str) -> None:
    assert 'puts what a command says into another' in judge({**MAIN, SETTINGS: hook(command)}, {})


@pytest.mark.parametrize('command', [
    'x=$(date) && echo "$x"', "grep -Eq 'a|$' && exit $?", 'grep --quiet -F x', '[ "$x" = y ] || exit 1',
    'printf "%s" "$x" | grep -q -e y', "jq -r '.a | $x'", 'f () { echo "$1"; }; f "$x"', 'grep -q x \\$x',
])  # fmt: skip
def test_a_value_given_where_it_reads_no_file_is_let_through(judge: Callable[..., str], command: str) -> None:
    assert judge({**MAIN, SETTINGS: hook(command)}, {'src/new.py': 'x'}) == ''


def test_a_function_defined_after_a_command_of_its_name_hides_nothing(judge: Callable[..., str]) -> None:
    assert 'starts make' in judge({SETTINGS: hook('make; make () { true; }')}, {})
