"""What a session is given of its project's memory: the CLAUDE.md files that Claude Code would load, with
their @imports, and the CLAUDE.md of each folder below the top, as main has them. The runner reads them from
its own clone of the project with git, never from the session's folder, since a session can write any file
there. No settings are read, so the runner builds this text and gives it in a file in its own folder (not on
the command line). Caps on the text and on the files read; one sentence says what was left out.

Each test here fails without the rule it names.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from kairos.errors import Refused
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import SAY_BYTES, TAKEN_BYTES, TAKEN_FILES, ClaudeCode, _memory

pytestmark = pytest.mark.usefixtures('own_folder')


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _main(tmp_path: Path, files: dict[str, str], links: dict[str, str] | None = None) -> Path:
    """The runner's own clone of the project, with `files` committed on its one branch: main."""
    main = tmp_path / 'main'
    main.mkdir()
    for rel, text in files.items():
        _write(main / rel, text)
    for rel, target in (links or {}).items():
        (main / rel).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, main / rel)
    git = ['git', '-C', str(main), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid']
    subprocess.run([*git, 'init', '-q'], check=True)
    subprocess.run([*git, 'add', '-A'], check=True)
    subprocess.run([*git, '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'main'], check=True)
    return main


def _order(folder: Path, notes: Path, main: Path | None, role: str = 'Role text.') -> Order:
    return Order(
        's', 'n', 'builder', role, folder, notes, 'http://127.0.0.1:9', 'k', {}, {},
        main=main, main_ref='HEAD',
    )  # fmt: skip


def _start(
    tmp_path: Path, files: dict[str, str], links: dict[str, str] | None = None, role: str = 'Role text.'
):
    """A session whose folder holds `files` too, unlike main: its own, as on its branch. The folder is no git
    repository, so nothing could be read from it by git."""
    main = _main(tmp_path, files, links)
    folder = tmp_path / 'session-folder'
    folder.mkdir()
    notes = tmp_path / 'notes'
    notes.mkdir()
    order = _order(folder, notes, main, role)
    return order, ClaudeCode().command(order)


def test_the_root_claude_md_of_main_reaches_the_session_in_the_prompt_file(tmp_path: Path) -> None:
    order, command = _start(tmp_path, {'CLAUDE.md': 'Root rule: ROOTMARK-1001.'})
    prompt = Path(command[command.index('--append-system-prompt-file') + 1])

    assert prompt == order.notes / 'prompt.md'
    assert prompt.read_text() == 'Role text.\n\nRoot rule: ROOTMARK-1001.'
    assert not any('ROOTMARK' in word for word in command)  # the text is not on the command line
    assert '--append-system-prompt' not in command


def test_the_memory_is_read_from_main_and_not_from_the_session_folder(tmp_path: Path) -> None:
    """A session's branch changes its CLAUDE.md in its own folder: the session is given main's text."""
    main = _main(tmp_path, {'CLAUDE.md': 'Main rule: MAINMARK-1101.'})
    folder = _write(tmp_path / 'session-folder' / 'CLAUDE.md', 'Branch rule: BRANCHMARK-1102.')
    _write(folder.parent / '.claude' / 'CLAUDE.md', 'Branch dot: BRANCHDOT-1103.')
    _write(folder.parent / 'sub' / 'CLAUDE.md', 'Branch sub: BRANCHSUB-1104.')
    notes = tmp_path / 'notes'
    notes.mkdir()

    command = ClaudeCode().command(_order(folder.parent, notes, main))
    prompt = (notes / 'prompt.md').read_text()

    assert 'MAINMARK-1101' in prompt
    assert 'BRANCHMARK' not in prompt and 'BRANCHDOT' not in prompt and 'BRANCHSUB' not in prompt
    assert '- sub/CLAUDE.md' not in prompt and 'sub/CLAUDE.md' not in prompt
    assert command[command.index('--append-system-prompt-file') + 1] == str(notes / 'prompt.md')


def test_the_prompt_file_is_in_the_runner_folder_and_not_in_the_session_folder(tmp_path: Path) -> None:
    order, command = _start(tmp_path, {'CLAUDE.md': 'Root rule: ROOTMARK-1001.'})
    prompt = Path(command[command.index('--append-system-prompt-file') + 1])

    assert not prompt.is_relative_to(order.folder)
    assert prompt.parent == order.notes


def test_a_file_of_the_session_folder_that_main_lacks_is_not_given(tmp_path: Path) -> None:
    main = _main(tmp_path, {'README.md': 'Nothing here.'})
    folder = _write(tmp_path / 'session-folder' / 'CLAUDE.md', 'Only here: ONLYHERE-1201.')
    notes = tmp_path / 'notes'
    notes.mkdir()

    ClaudeCode().command(_order(folder.parent, notes, main))

    assert (notes / 'prompt.md').read_text() == 'Role text.'


def test_the_text_of_the_prompt_file_is_not_limited_by_the_command_line(tmp_path: Path) -> None:
    """A CLAUDE.md longer than one argument may be: it goes in the file, not in the command."""
    order, command = _start(tmp_path, {'CLAUDE.md': 'Long rule: LONGMARK-2002. ' + 'x' * 60_000})

    assert ('x' * 60_000) in (order.notes / 'prompt.md').read_text()
    assert all(len(word) < 10_000 for word in command)


def test_the_claude_md_of_the_dot_claude_folder_reaches_the_session_but_not_the_local_one(
    tmp_path: Path,
) -> None:
    main = _main(
        tmp_path,
        {'.claude/CLAUDE.md': 'Dot rule: DOTMARK-5512.', 'CLAUDE.local.md': 'Local rule: LOCALMARK-6601.'},
    )
    folder = tmp_path / 'session-folder'
    folder.mkdir()
    _write(folder / 'CLAUDE.local.md', 'Mine: MINEMARK-6602.')
    text = _memory(main, 'HEAD')

    assert 'Dot rule: DOTMARK-5512.' in text
    assert 'LOCALMARK' not in text and 'MINEMARK' not in text  # not in git, so not main's


def test_an_import_is_expanded_and_so_is_one_in_an_import(tmp_path: Path) -> None:
    main = _main(
        tmp_path,
        {
            'CLAUDE.md': 'Root: ROOTMARK-1001.\n@imp/first.md\n',
            'imp/first.md': 'First: FIRSTMARK-3003.\n@second.md\n',
            'imp/second.md': 'Second: SECONDMARK-4004.\n',
        },
    )
    text = _memory(main, 'HEAD')

    assert 'ROOTMARK-1001' in text and 'FIRSTMARK-3003' in text and 'SECONDMARK-4004' in text
    assert '@imp/first.md' not in text and '@second.md' not in text


def test_an_import_loop_stops_and_is_noted(tmp_path: Path) -> None:
    main = _main(
        tmp_path,
        {
            'CLAUDE.md': 'Root: ROOTMARK-1001.\n@a.md\n',
            'a.md': 'A: AMARK-5005.\n@b.md\n',
            'b.md': 'B: BMARK-6006.\n@a.md\n',
        },
    )
    text = _memory(main, 'HEAD')

    assert 'AMARK-5005' in text and 'BMARK-6006' in text
    assert '@a.md (not loaded' in text  # the second time round, a is not read again
    assert text.count('AMARK-5005') == 1


def test_imports_go_five_hops_deep_and_no_further(tmp_path: Path) -> None:
    files = {'CLAUDE.md': 'Hop 0.\n@h1.md\n'}
    files |= {f'h{n}.md': f'Hop {n}: HOPMARK-{n}00.\n@h{n + 1}.md\n' for n in range(1, 8)}
    text = _memory(_main(tmp_path, files), 'HEAD')

    assert all(f'HOPMARK-{n}00' in text for n in range(1, 6))
    assert 'HOPMARK-600' not in text and 'HOPMARK-700' not in text


def test_an_import_from_outside_main_is_not_read(tmp_path: Path) -> None:
    main = _main(
        tmp_path,
        {'CLAUDE.md': 'Up: @../o.md\nAbs: @/etc/o.md\nLink: @link.md\nHome: @~/o.md\n'},
        links={'link.md': '/etc/hostname'},
    )
    text = _memory(main, 'HEAD')

    assert text.count('(not loaded') == 4


def test_an_import_in_code_is_not_read(tmp_path: Path) -> None:
    text = _memory(
        _main(
            tmp_path,
            {
                'imp/inc.md': 'Inside: INCMARK-8008.',
                'CLAUDE.md': 'Span: `@imp/inc.md` stays.\n```\n@imp/inc.md\n```\nWord: a@imp/inc.md stays.\n',
            },
        ),
        'HEAD',
    )

    assert 'INCMARK-8008' not in text
    assert '`@imp/inc.md` stays' in text and '@imp/inc.md\n```' in text


def test_the_claude_md_of_sub_folders_is_given_as_main_has_it(tmp_path: Path) -> None:
    text = _memory(
        _main(
            tmp_path,
            {
                'CLAUDE.md': 'Root: ROOTMARK-1001.',
                'sub/CLAUDE.md': 'Sub: SUBMARK-9083.',
                'a/b/CLAUDE.md': 'Deep: DEEPMARK-9184.',
                '.claude/CLAUDE.md': 'Dot: DOTMARK-5512.',
                '.claude/x/CLAUDE.md': 'Dot sub: DOTSUBMARK-5513.',
            },
        ),
        'HEAD',
    )

    assert text.index('DEEPMARK-9184') < text.index('SUBMARK-9083')  # in order of their paths
    assert 'The CLAUDE.md of sub, as main has it' in text
    assert 'DOTSUBMARK' not in text


def test_a_claude_md_that_is_a_link_on_main_is_not_read(tmp_path: Path) -> None:
    text = _memory(
        _main(tmp_path, {'CLAUDE.md': 'Root: ROOTMARK-1001.'}, links={'sub/CLAUDE.md': '/etc/hostname'}),
        'HEAD',
    )

    assert 'ROOTMARK-1001' in text and 'as main has it' not in text


def test_a_main_with_no_memory_gives_no_memory(tmp_path: Path) -> None:
    text = _memory(_main(tmp_path, {'README.md': 'x'}), 'HEAD')
    assert text == ''


def test_the_text_of_main_is_capped_and_one_sentence_says_what_was_left_out(tmp_path: Path) -> None:
    files = {'CLAUDE.md': 'Root: ROOTMARK-1001.'}
    files |= {f'f{n:02}/CLAUDE.md': f'Sub {n}: SUBMARK-{n:04}.' for n in range(TAKEN_FILES + 5)}
    text = _memory(_main(tmp_path, files), 'HEAD')

    assert 'ROOTMARK-1001' in text
    assert (
        'SUBMARK-0038' in text and 'SUBMARK-0039' not in text
    )  # the first 40 files: the root one and 39 below
    assert text.count('Not all of the memory of main is here') == 1
    assert 'f39/CLAUDE.md' in text and 'f44/CLAUDE.md' in text  # named as left out


def test_the_bytes_of_main_are_capped_too(tmp_path: Path) -> None:
    files = {'CLAUDE.md': 'Big: BIGMARK-1301. ' + 'y' * (TAKEN_BYTES - SAY_BYTES - 100)}
    files['sub/CLAUDE.md'] = 'Over: OVERMARK-1302. ' + 'z' * 500
    text = _memory(_main(tmp_path, files), 'HEAD')

    assert 'BIGMARK-1301' in text and 'OVERMARK-1302' not in text
    assert 'Not all of the memory of main is here' in text and 'sub/CLAUDE.md' in text


def test_the_names_of_what_was_left_out_are_capped_too(tmp_path: Path) -> None:
    # 300 nested files with long paths: 40 are taken, and the 260 left out would name more than 64 KB.
    files = {f'd{n:03}/' + 'x' * 200 + '/' + 'y' * 100 + '/CLAUDE.md': f'Sub {n}.' for n in range(300)}
    text = _memory(_main(tmp_path, files), 'HEAD')

    assert len(text.encode()) <= TAKEN_BYTES  # the sentence is inside the same limit
    tail = re.search(r'and (\d+) more were left out\.$', text)
    assert tail is not None  # one closing sentence says how many more were left out
    named = text.count('/CLAUDE.md')  # only the names of what was left out end so
    assert named > 0 and named + int(tail.group(1)) == 300 - TAKEN_FILES
    assert text.count('Not all of the memory of main is here') == 1


def test_no_memory_is_an_empty_prompt(tmp_path: Path) -> None:
    order, command = _start(tmp_path, {'README.md': 'Nothing here.'}, role='')
    assert (order.notes / 'prompt.md').read_text() == ''
    assert command[command.index('--setting-sources') + 1] == ''  # no settings are read, whatever is there


def test_a_start_with_no_clone_of_the_project_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Refused):
        _memory(None, 'HEAD')
