#!/usr/bin/env python3
"""Rules of CLAUDE.md that a program can hold, run by `make check` (KAI-363).

Each breach is told with the line it is on and what to do instead. The hub is every file of src/kairos outside
runner/: what runs on the machines may call out and run programs, the hub may not.
"""

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HUB = ROOT / 'src' / 'kairos'

# Modules with which a program calls another machine or runs a program.
CALLS_OUT = {
    'aiohttp': 'calls another machine',
    'ftplib': 'calls another machine',
    'http.client': 'calls another machine',
    'httpx': 'calls another machine',
    'requests': 'calls another machine',
    'smtplib': 'calls another machine',
    'socket': 'calls another machine',
    'urllib.request': 'calls another machine',
    'urllib3': 'calls another machine',
    'websockets': 'calls another machine',
    'asyncio.subprocess': 'runs a program',
    'multiprocessing': 'runs a program',
    'subprocess': 'runs a program',
}
# What does the same in a module the hub may import: all that os has for it, by its families of names.
OS_RUNS = re.compile(r'system|popen|exec[lv]\w*|spawn[lv]\w*|posix_spawnp?|fork(pty)?')
# Of asyncio and its loop. The loop goes by any name, so these are found on whatever they are called.
ASYNC = {
    'create_connection': 'calls another machine',
    'open_connection': 'calls another machine',
    'create_subprocess_exec': 'runs a program',
    'create_subprocess_shell': 'runs a program',
    'subprocess_exec': 'runs a program',
    'subprocess_shell': 'runs a program',
}
NO_CALLS = (
    'The hub never calls a machine and never runs code: runners call in. Make it a job a runner takes '
    '(floor/jobs.py) and let the runner report what it found, or move the code to src/kairos/runner/.'
)
# Hub files that may still import one of CALLS_OUT, each with why.
CALLS_LET = {
    'src/kairos/hub.py': {'socket'},  # the server's own listening sockets, as a type
    'src/kairos/push.py': {'httpx'},  # the browser's push service, an outside service and no machine
    'src/kairos/door.py': {'http.client'},  # only its error, from the sign-in provider's keys
}

NO_AGENT = (
    "The hub knows no agent: what is Claude Code's belongs in src/kairos/runner/agents/claude_code.py, "
    'plugin/, or the text of the settings page. Let the runner report it in words of no agent (an agent, '
    'its plan, its sign-in), and use those here.'
)
# Hub files that name Claude in their code today, with how often; each number only goes down.
AGENT_LET = {
    'src/kairos/bring.py': 1,
    'src/kairos/byhand.py': 1,
    'src/kairos/cli.py': 3,
    'src/kairos/floor/board.py': 2,
    'src/kairos/floor/orchestrator.py': 2,
    'src/kairos/floor/rules.py': 3,
    'src/kairos/floor/runs.py': 1,
    'src/kairos/floor/sessions.py': 2,
    'src/kairos/hub_api.py': 1,
    'src/kairos/projects.py': 2,
    'src/kairos/screens.py': 1,
}


def hub_files() -> Iterator[Path]:
    yield from (path for path in sorted(HUB.rglob('*.py')) if HUB / 'runner' not in path.parents)


def calls_out(tree: ast.AST, name: str) -> list[str]:
    """Each line of a hub file that calls another machine or runs a program."""
    let = CALLS_LET.get(name, set())
    os_names = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == 'os'
    }
    return [
        f'{name}:{node.lineno}: {what} {does}. {NO_CALLS}'
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom | ast.Attribute)
        for what, does in _reaches(node, os_names, let)
    ]


def _reaches(
    node: ast.Import | ast.ImportFrom | ast.Attribute, os_names: set[str], let: set[str]
) -> Iterator[tuple[str, str]]:
    """What this node takes to call another machine or run a program, and which of the two."""
    if isinstance(node, ast.Attribute):
        owner = 'os' if getattr(node.value, 'id', '') in os_names else ''
        if does := _function(owner, node.attr):
            yield node.attr, does
        return
    names = [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        if node.level or not node.module:
            return
        yield from ((n, does) for n in names if (does := _function(node.module, n)))
        names = [node.module, *(f'{node.module}.{n}' for n in names)]
    for module in names:
        hit = next((m for m in CALLS_OUT if module == m or module.startswith(f'{m}.')), None)
        if hit and hit not in let:
            yield module, CALLS_OUT[hit]


def _function(module: str, name: str) -> str:
    """What this function does that the hub may not, or nothing."""
    if module == 'os':
        return 'runs a program' if OS_RUNS.fullmatch(name) else ''
    return ASYNC.get(name, '')


def _docstrings(tree: ast.AST) -> set[int]:
    """The ids of the string nodes that are docstrings: they may name anything."""
    kinds = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, kinds)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }


# The fields that hold a name, of each kind of node that has one.
NAMED = {
    ast.Name: ('id',),
    ast.Attribute: ('attr',),
    ast.FunctionDef: ('name',),
    ast.AsyncFunctionDef: ('name',),
    ast.ClassDef: ('name',),
    ast.arg: ('arg',),
    ast.alias: ('name', 'asname'),
    ast.ImportFrom: ('module',),
}


def _words(node: ast.AST) -> list[str]:
    """The names and the text a node holds in code."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    return [getattr(node, field) or '' for field in NAMED.get(type(node), ())]


def names_agent(tree: ast.AST, name: str) -> list[str]:
    """Each line of a hub file whose code names Claude, past what AGENT_LET still lets that file have."""
    skip = _docstrings(tree)
    lines = sorted(
        {
            getattr(node, 'lineno', 0)
            for node in ast.walk(tree)
            if id(node) not in skip and any('claude' in word.lower() for word in _words(node))
        }
    )
    let = AGENT_LET.get(name, 0)
    if len(lines) <= let:
        return []
    more = f' ({len(lines)} lines, where {let} were there before)' if let else ''
    return [f'{name}:{line}: names Claude in the hub{more}. {NO_AGENT}' for line in lines]


def check(source: str, name: str) -> list[str]:
    tree = ast.parse(source, name)
    return calls_out(tree, name) + names_agent(tree, name)


def main() -> int:
    found = [
        breach for path in hub_files() for breach in check(path.read_text(), str(path.relative_to(ROOT)))
    ]
    print(*found, sep='\n')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
