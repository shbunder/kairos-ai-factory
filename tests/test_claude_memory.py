"""What a session is given of its folder's memory: the CLAUDE.md that Claude Code would load there, with its
@imports, and the CLAUDE.md files below it, which the session is told to read before it works there. No
settings are read, so the runner builds this text, and gives it in a file (not on the command line).

Each test here fails without the rule it names.
"""

from pathlib import Path

from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode, _memory


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / 'folder'
    folder.mkdir()
    return folder


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _order(folder: Path, tmp_path: Path, role: str = 'Role text.') -> Order:
    notes = tmp_path / 'notes'
    notes.mkdir(exist_ok=True)
    return Order('s', 'n', 'builder', role, folder, notes, 'http://127.0.0.1:9', 'k', {}, {})


def test_the_root_claude_md_reaches_the_session_in_the_prompt_file(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    _write(folder / 'CLAUDE.md', 'Root rule: ROOTMARK-1001.')
    order = _order(folder, tmp_path)

    command = ClaudeCode().command(order)
    prompt = Path(command[command.index('--append-system-prompt-file') + 1])

    assert prompt == order.notes / 'prompt.md'
    assert prompt.read_text() == 'Role text.\n\nRoot rule: ROOTMARK-1001.'
    assert not any('ROOTMARK' in word for word in command)  # the text is not on the command line
    assert '--append-system-prompt' not in command


def test_the_text_of_the_prompt_file_is_not_limited_by_the_command_line(tmp_path: Path) -> None:
    """A CLAUDE.md longer than one argument may be: it goes in the file, not in the command."""
    folder = _folder(tmp_path)
    _write(folder / 'CLAUDE.md', 'Long rule: LONGMARK-2002. ' + 'x' * 300_000)
    command = ClaudeCode().command(_order(folder, tmp_path))

    assert ('x' * 300_000) in (tmp_path / 'notes' / 'prompt.md').read_text()
    assert all(len(word) < 10_000 for word in command)


def test_the_claude_md_of_the_dot_claude_folder_and_the_local_one_reach_the_session(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    _write(folder / '.claude' / 'CLAUDE.md', 'Dot rule: DOTMARK-5512.')
    _write(folder / 'CLAUDE.local.md', 'Local rule: LOCALMARK-6601.')

    text = _memory(folder)

    assert 'Dot rule: DOTMARK-5512.' in text
    assert 'Local rule: LOCALMARK-6601.' in text


def test_an_import_is_expanded_and_so_is_one_in_an_import(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    _write(folder / 'CLAUDE.md', 'Root: ROOTMARK-1001.\n@imp/first.md\n')
    _write(folder / 'imp' / 'first.md', 'First: FIRSTMARK-3003.\n@second.md\n')
    _write(folder / 'imp' / 'second.md', 'Second: SECONDMARK-4004.\n')

    text = _memory(folder)

    assert 'ROOTMARK-1001' in text and 'FIRSTMARK-3003' in text and 'SECONDMARK-4004' in text
    assert '@imp/first.md' not in text and '@second.md' not in text


def test_an_import_loop_stops_and_is_noted(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    _write(folder / 'CLAUDE.md', 'Root: ROOTMARK-1001.\n@a.md\n')
    _write(folder / 'a.md', 'A: AMARK-5005.\n@b.md\n')
    _write(folder / 'b.md', 'B: BMARK-6006.\n@a.md\n')

    text = _memory(folder)

    assert 'AMARK-5005' in text and 'BMARK-6006' in text
    assert '@a.md (not loaded' in text  # the second time round, a is not read again
    assert text.count('AMARK-5005') == 1


def test_imports_go_five_hops_deep_and_no_further(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    _write(folder / 'CLAUDE.md', 'Hop 0.\n@h1.md\n')
    for n in range(1, 8):
        _write(folder / f'h{n}.md', f'Hop {n}: HOPMARK-{n}00.\n@h{n + 1}.md\n')

    text = _memory(folder)

    assert all(f'HOPMARK-{n}00' in text for n in range(1, 6))
    assert 'HOPMARK-600' not in text and 'HOPMARK-700' not in text


def test_an_import_from_outside_the_folder_is_not_read(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    outside = _write(tmp_path / 'outside.md', 'Outside: OUTSIDEMARK-7007.')
    (folder / 'link.md').symlink_to(outside)
    _write(
        folder / 'CLAUDE.md',
        f'Up: @../outside.md\nAbsolute: @{outside}\nLink: @link.md\nHome: @~/outside.md\n',
    )

    text = _memory(folder)

    assert 'OUTSIDEMARK-7007' not in text
    assert text.count('(not loaded') == 4


def test_an_import_in_code_is_not_read(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    _write(folder / 'imp' / 'inc.md', 'Inside: INCMARK-8008.')
    _write(
        folder / 'CLAUDE.md',
        'Span: `@imp/inc.md` stays.\n```\n@imp/inc.md\n```\nWord: mail@imp/inc.md stays.\n',
    )

    text = _memory(folder)

    assert 'INCMARK-8008' not in text
    assert '`@imp/inc.md` stays' in text and '@imp/inc.md\n```' in text


def test_the_claude_md_of_sub_folders_is_named_not_loaded(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    _write(folder / 'CLAUDE.md', 'Root: ROOTMARK-1001.')
    _write(folder / 'sub' / 'CLAUDE.md', 'Sub: SUBMARK-9083.')
    _write(folder / 'a' / 'b' / 'CLAUDE.md', 'Deep: DEEPMARK-9184.')
    _write(folder / '.git' / 'CLAUDE.md', 'Git: GITMARK-9285.')
    _write(folder / '.claude' / 'CLAUDE.md', 'Dot: DOTMARK-5512.')

    text = _memory(folder)

    assert text.index('- a/b/CLAUDE.md') < text.index('- sub/CLAUDE.md')
    assert 'read its CLAUDE.md with the Read tool' in text
    assert 'SUBMARK-9083' not in text and 'DEEPMARK-9184' not in text  # named, not loaded
    assert 'GITMARK-9285' not in text and '.git/CLAUDE.md' not in text
    assert '- .claude/CLAUDE.md' not in text


def test_a_sub_folder_claude_md_that_is_a_link_is_not_named(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    outside = _write(tmp_path / 'outside.md', 'Outside: OUTSIDEMARK-7007.')
    (folder / 'sub').mkdir()
    (folder / 'sub' / 'CLAUDE.md').symlink_to(outside)

    assert _memory(folder) == ''


def test_no_memory_is_an_empty_prompt(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    assert _memory(folder) == ''
    command = ClaudeCode().command(_order(folder, tmp_path, role=''))
    assert (tmp_path / 'notes' / 'prompt.md').read_text() == ''
    assert command[command.index('--setting-sources') + 1] == ''  # no settings are read, whatever is there
