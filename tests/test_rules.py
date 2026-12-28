"""The rules of CLAUDE.md that scripts/rules.py holds (KAI-363): each breach is found, and its message says
what to do instead."""

import runpy
import subprocess
import sys
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parent.parent
RULES = runpy.run_path(str(TOP / 'scripts' / 'rules.py'))
check = RULES['check']


@pytest.mark.parametrize(
    'code',
    [
        'import httpx\nhttpx.get("http://box:8000/")',
        'import subprocess\nsubprocess.run(["git", "fetch"])',
        'from urllib.request import urlopen',
        'from urllib import request',
        'import socket',
        'import urllib3',
        'import os\nos.system("make")',
        'import os as o\no.system("make")',
        'from os import system',
        'from os import path, execvpe as go',
        'import os\nos.execve("/bin/sh", [], {})',
        'import os\nos.spawnvp(os.P_WAIT, "make", ["make"])',
        'import os\nos.posix_spawnp("make", ["make"], {})',
        'import os\nos.fork()',
        'import os\nos.forkpty()',
        'import asyncio\nasyncio.create_subprocess_exec("ssh", "box", "make")',
        'import asyncio\nasyncio.create_subprocess_shell("make")',
        'import asyncio\nasyncio.open_connection("box", 8000)',
        'from asyncio import open_connection',
        'import asyncio\nasyncio.get_running_loop().create_connection(object, "box", 8000)',
        'def f(loop): loop.subprocess_exec(object, "make")',
        'def f(loop): loop.subprocess_shell(object, "make")',
    ],
)
def test_the_hub_that_calls_a_machine_or_runs_a_program_is_told_to_make_it_a_job(code: str) -> None:
    found = check(code, 'src/kairos/floor/new.py')
    assert found
    assert all(line.startswith('src/kairos/floor/new.py:') for line in found)
    assert 'job a runner takes' in found[0]
    assert 'src/kairos/runner/' in found[0]


def test_the_hub_may_read_an_address_and_a_file_lets_off_only_what_it_names() -> None:
    assert check('from urllib.parse import urlsplit\nimport os\nos.path.join("a")', 'src/kairos/new.py') == []
    assert check('import asyncio, os\nasyncio.sleep(1)\nos.fspath("a")', 'src/kairos/new.py') == []
    assert check('from os import path, environ', 'src/kairos/new.py') == []
    assert check('import httpx', 'src/kairos/push.py') == []
    assert check('import subprocess', 'src/kairos/push.py')


@pytest.mark.parametrize(
    'code',
    [
        "AGENT = 'claude-code'",
        'def ask_claude() -> None: ...',
        "raise ValueError(f'Sign {who} in to Claude Code')",
        'from kairos.runner.agents.claude_code import ClaudeCode',
    ],
)
def test_the_hub_that_names_claude_in_its_code_is_told_where_that_belongs(code: str) -> None:
    found = check(code, 'src/kairos/floor/new.py')
    assert len(found) == 1
    assert found[0].startswith('src/kairos/floor/new.py:1: names Claude in the hub.')
    assert 'runner/agents/claude_code.py' in found[0]
    assert 'words of no agent' in found[0]


def test_a_docstring_and_a_comment_may_name_claude() -> None:
    code = '"""For a Claude session."""\n\ndef f() -> int:\n    """Asks Claude."""\n    return 1  # Claude\n'
    assert check(code, 'src/kairos/new.py') == []


def test_a_file_that_named_claude_before_may_not_name_it_more_often() -> None:
    let = RULES['AGENT_LET']['src/kairos/bring.py']
    before = '\n'.join(f"A{n} = 'Claude'" for n in range(let))
    assert check(before, 'src/kairos/bring.py') == []
    found = check(f"{before}\nMORE = 'Claude'", 'src/kairos/bring.py')
    assert found
    assert f'where {let} were there before' in found[0]


def test_what_runs_on_the_machines_is_not_the_hub() -> None:
    files = {str(path.relative_to(TOP)) for path in RULES['hub_files']()}
    assert 'src/kairos/floor/rules.py' in files
    assert not any(name.startswith('src/kairos/runner/') for name in files)


def test_kairos_itself_keeps_the_rules() -> None:
    done = subprocess.run([sys.executable, str(TOP / 'scripts' / 'rules.py')], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
