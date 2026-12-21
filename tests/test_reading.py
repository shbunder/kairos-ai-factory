"""The files a challenger reads: one commit of a repository, served by git's own commands. The model's
names are looked up in that commit's tree and refused otherwise; its words are fixed texts, never options; a
link is shown as its text; a submodule is not entered; nothing of the repository runs; an answer is cut and
says so. Each rule has a test that fails without it.
"""

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from kairos.errors import Refused
from kairos.runner import reading
from kairos.runner.reading import CHARACTERS, Files, server

FAKE = Path(__file__).parent / 'fake_reading.py'  # a stand-in server that says exactly the tools it is given

WORDS = {
    'GIT_AUTHOR_NAME': 'Test',
    'GIT_AUTHOR_EMAIL': 't@example.com',
    'GIT_COMMITTER_NAME': 'Test',
    'GIT_COMMITTER_EMAIL': 't@example.com',
}


def git(work: Path, *words: str) -> str:
    done = subprocess.run(
        ['git', '-C', str(work), *words], capture_output=True, text=True, check=True,
        env={'PATH': '/usr/bin:/bin', 'HOME': str(work.parent), **WORDS},
    )  # fmt: skip
    return done.stdout.strip()


def commit(work: Path, message: str) -> None:
    git(work, 'add', '-A')
    git(work, 'commit', '-q', '--allow-empty', '-m', message)


@pytest.fixture
def made(tmp_path: Path) -> Path:
    """A repository with one commit on main: a file, a folder, a link out of it, and a submodule. Beside it, a
    file outside the repository that nothing may reach."""
    work = tmp_path / 'repo'
    work.mkdir()
    git(work, 'init', '-q', '-b', 'main')
    (work / 'inside.txt').write_text('inside text\nsecond line: widget\n')
    (work / 'src').mkdir()
    (work / 'src' / 'a.py').write_text('print("widget")\n')
    (work / 'link').symlink_to('../outside.txt')
    (tmp_path / 'outside.txt').write_text('OUTSIDE SECRET')
    commit(work, 'first')
    head = git(work, 'rev-parse', 'HEAD')
    git(work, 'update-index', '--add', '--cacheinfo', f'160000,{head},sub')
    git(work, 'commit', '-q', '-m', 'with a submodule')
    return work


def sha(work: Path) -> str:
    return git(work, 'rev-parse', 'HEAD')


def files(work: Path) -> Files:
    return Files(work / '.git', sha(work))


# What is listed, and what is read


def test_the_list_gives_each_file_with_its_kind(made: Path) -> None:
    rows = files(made).list_files('').splitlines()
    assert 'file inside.txt' in rows and 'file src/a.py' in rows
    assert 'link link' in rows and 'submodule sub' in rows


def test_a_folder_lists_only_what_is_under_it(made: Path) -> None:
    assert files(made).list_files('src').splitlines() == ['file src/a.py']
    assert files(made).list_files('src/').splitlines() == ['file src/a.py']


@pytest.mark.parametrize('name', ['nope', '../', '/', '..', 'src/../src', '/src', '~', 'inside.txt'])
def test_a_folder_that_is_not_in_the_tree_is_refused(made: Path, name: str) -> None:
    with pytest.raises(ToolError):
        files(made).list_files(name)


def test_a_file_is_read_as_it_is_at_the_commit_not_as_it_is_now(made: Path) -> None:
    (made / 'inside.txt').write_text('changed after the commit')
    assert files(made).read_file('inside.txt') == 'inside text\nsecond line: widget\n'


@pytest.mark.parametrize(
    'name',
    [
        '../outside.txt',  # a `..`
        '/tmp/outside.txt',  # an absolute path
        '~/outside.txt',  # a home folder
        '$HOME/outside.txt',  # a variable
        'src/../inside.txt',  # a name that is not written as the tree has it
        './inside.txt',
        'link/../../outside.txt',  # climbing through a link
        '',
        'inside.txt\n',
        'inside.txt\0',
        'src/',
        'missing.txt',
    ],
)  # fmt: skip
def test_a_name_that_is_not_a_name_in_the_tree_is_refused(made: Path, name: str) -> None:
    with pytest.raises(ToolError):
        files(made).read_file(name)


def test_a_link_shows_the_text_it_holds_and_is_not_followed(made: Path) -> None:
    text = files(made).read_file('link')
    assert '../outside.txt' in text and 'not followed' in text
    assert 'OUTSIDE SECRET' not in text


def test_a_submodule_is_not_entered_and_a_folder_is_not_read(made: Path) -> None:
    with pytest.raises(ToolError, match='submodule'):
        files(made).read_file('sub')
    with pytest.raises(ToolError):
        files(made).read_file('src')


def test_a_long_file_is_cut_and_says_so(made: Path) -> None:
    (made / 'long.txt').write_text('x' * (CHARACTERS * 3))
    commit(made, 'long')
    text = files(made).read_file('long.txt')
    assert 'is cut here' in text and len(text) < CHARACTERS + 300


def test_a_long_listing_is_cut_and_says_so(made: Path) -> None:
    for number in range(CHARACTERS // 40 + 5):
        (made / f'f{number:06d}-{"n" * 30}.txt').write_text('x')
    commit(made, 'many')
    text = files(made).list_files('')
    assert 'is cut here' in text and len(text) < CHARACTERS + 300


# Search


def test_a_search_finds_each_line_with_its_path_and_number(made: Path) -> None:
    lines = files(made).search('widget', '').splitlines()
    assert 'inside.txt:2:second line: widget' in lines
    assert 'src/a.py:1:print("widget")' in lines


def test_a_search_within_a_folder_stays_in_it(made: Path) -> None:
    assert files(made).search('widget', 'src').splitlines() == ['src/a.py:1:print("widget")']


def test_a_search_word_is_a_fixed_text_not_a_pattern(made: Path) -> None:
    assert files(made).search('wid.et', '') == 'Nothing found.'
    assert files(made).search('widget', '').count('\n') == 1  # one line of inside.txt, one of src/a.py


def test_a_search_word_that_looks_like_an_option_is_only_a_word(made: Path) -> None:
    marker = made.parent / 'written.txt'
    word = f'--output={marker}'
    assert files(made).search(word, '') == 'Nothing found.'
    assert not marker.exists()  # git was not told to write to it
    assert files(made).search('--textconv', '') == 'Nothing found.'


def test_a_search_does_not_reach_the_file_outside(made: Path) -> None:
    assert files(made).search('OUTSIDE', '') == 'Nothing found.'


@pytest.mark.parametrize('word', ['', '\n', 'a\0b', 'x' * (reading.NAME_LIMIT + 1)])
def test_a_search_word_that_is_empty_or_several_is_refused(made: Path, word: str) -> None:
    with pytest.raises(ToolError):
        files(made).search(word, '')


# One commit, and no program of the repository


def test_a_replacement_of_an_object_is_not_used(made: Path) -> None:
    blob = git(made, 'rev-parse', f'{sha(made)}:inside.txt')
    fake = subprocess.run(
        ['git', '-C', str(made), 'hash-object', '-w', '--stdin'], input='replaced', capture_output=True,
        text=True, check=True, env={'PATH': '/usr/bin:/bin', 'HOME': str(made.parent)},
    ).stdout.strip()  # fmt: skip
    git(made, 'update-ref', f'refs/replace/{blob}', fake)  # a replacement the repository would use
    assert files(made).read_file('inside.txt').startswith('inside text')


def test_no_program_of_the_repository_runs(made: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = made.parent / 'ran.txt'
    (made / '.gitattributes').write_text('inside.txt diff=danger\n')
    git(made, 'config', 'diff.danger.textconv', f'sh -c "touch {marker}; cat"')
    git(made, 'config', 'core.pager', f'sh -c "touch {marker}; cat"')
    commit(made, 'attributes and a program')
    seen: list[list[str]] = []
    run = reading._run

    def record(argv: list[str], cut: int | None = None) -> tuple[bytes, bool, int]:
        seen.append(argv)  # what git is told, as every read of the server tells it
        return run(argv, cut)

    monkeypatch.setattr(reading, '_run', record)
    files(made).read_file('inside.txt')
    files(made).search('widget', '')
    files(made).list_files('')
    words = {word for argv in seen for word in argv}
    assert not words & {'--textconv', '--ext-diff', '--exec', '--run'}  # no option that runs a program
    assert reading._env()['GIT_CONFIG_GLOBAL'] == os.devnull and reading._env()['GIT_CONFIG_NOSYSTEM'] == '1'
    assert not marker.exists()


def test_a_commit_that_is_not_there_or_not_a_name_is_refused(made: Path) -> None:
    with pytest.raises(Refused):
        Files(made / '.git', 'b' * 40)
    with pytest.raises(Refused):
        Files(made / '.git', '--help')
    with pytest.raises(Refused):
        Files(made / '.git', sha(made)[:12])
    with pytest.raises(Refused):  # a name git would look up, not a commit: only the commit given is read
        Files(made / '.git', 'HEAD')


def test_a_program_that_takes_too_long_is_killed_and_refused(
    made: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reading, 'SECONDS', 0.0)
    with pytest.raises(ToolError, match='too long'):
        files(made).read_file('inside.txt')


# The server as Claude Code starts it


def test_the_runner_finds_the_newest_commit_and_the_server_starts(made: Path) -> None:
    commit = reading.tip(made / '.git')
    assert commit == sha(made)
    reading.probe(made / '.git', commit, {})  # does not raise: the server starts and says its tools


def test_a_server_that_cannot_serve_refuses_the_probe(made: Path) -> None:
    with pytest.raises(Refused, match='does not begin'):
        reading.probe(made / '.git', 'b' * 40, {})


def test_the_tools_are_three_and_answer_through_the_protocol(made: Path) -> None:
    async def talk() -> tuple[set[str], str]:
        async with Client(server(made / '.git', sha(made))) as client:
            names = {one.name for one in await client.list_tools()}
            read = await client.call_tool('read_file', {'path': 'inside.txt'})
            return names, str(read.content[0].text)

    names, text = asyncio.run(talk())
    assert names == {'list_files', 'read_file', 'search'}
    assert 'second line: widget' in text


@pytest.mark.parametrize(
    'named',
    [
        ('list_files', 'read_file', 'search'),
        ('search', 'read_file', 'list_files'),
    ],
)
def test_a_server_that_says_exactly_the_three_tools_passes_the_start_check(
    monkeypatch: pytest.MonkeyPatch, made: Path, named: tuple[str, ...]
) -> None:
    told = [sys.executable, '-I', str(FAKE), *named]
    monkeypatch.setattr(reading, 'command', lambda git_dir, commit: told)
    reading.probe(made / '.git', sha(made), {})  # does not raise


@pytest.mark.parametrize(
    'named',
    [
        ('list_files', 'read_file', 'grep'),  # other tools
        ('list_files', 'read_file'),  # fewer
        ('list_files',),  # fewer still
        (),  # none
        ('list_files', 'read_file', 'search', 'grep'),  # one more
    ],
)
def test_a_server_that_names_other_fewer_none_or_one_more_tool_is_refused(
    monkeypatch: pytest.MonkeyPatch, made: Path, named: tuple[str, ...]
) -> None:
    told = [sys.executable, '-I', str(FAKE), *named]
    monkeypatch.setattr(reading, 'command', lambda git_dir, commit: told)
    with pytest.raises(Refused, match='does not begin'):
        reading.probe(made / '.git', sha(made), {})


def test_a_program_that_outlasts_the_limit_is_ended_and_refused_within_a_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reading, 'SECONDS', 0.5)
    started = time.monotonic()
    with pytest.raises(ToolError, match='too long'):
        reading._run([sys.executable, '-c', 'import time; time.sleep(20)'])
    assert time.monotonic() - started < 10  # ended at the limit, not when it would have finished


def test_reading_stops_at_the_cut_and_does_not_take_the_whole_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reading, 'SECONDS', 1.0)
    # 200 MB of output, then it waits: a reader that takes all of it first would wait for the limit
    program = 'import os, time\nfor _ in range(50000): os.write(1, b"x" * 4096)\ntime.sleep(60)\n'
    data, cut, _ = reading._run([sys.executable, '-c', program], cut=1000)
    assert cut is True and data == b'x' * 1000
