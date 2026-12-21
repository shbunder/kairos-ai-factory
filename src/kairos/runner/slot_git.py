"""The git of the session side, run by a place as the session user (KAI-259, design/session-git).

The runner asks a place for one verb by name, with its words as typed values. The place builds the git command
itself from a fixed table, so no option, revision or path of the runner's ever reaches git as it was typed: a
verb is refused unless it is in the table, a key or an argument that is not in its entry is refused, and a
value of the wrong kind is refused. A folder is taken only when git here made its `.git`: a clone's is a
directory with the mark that `clone` writes, and a worktree's is a file that points into that clone's own
`worktrees`. Each folder the request names must be one the runner listed for the start (slot.py).

The answer is the command's standard output, at most LIMIT bytes, and it must be text. The command runs in its
own session, so a time over WAIT, or an answer over LIMIT, ends its whole process group: no child keeps going.

A request is one line of JSON: {"verb": ..., "clone": path, "folder": path, "args": {...}}. Refusals go to the
slot's errors, and the status is 2 for one; 1 when git fails or no answer is given; 0 when it gives one.
"""

import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from kairos.errors import Refused

LIMIT = 256 * 1024  # bytes of answer a call may give
WAIT = 30.0  # seconds a call may run, in all
NAMES_LONGEST = 4096  # bytes a name in an answer may have
MARK = 'kairos-clone'  # the file that `clone` writes in a clone's git folder: the clone is the slot's own
KEYS = frozenset({'verb', 'clone', 'folder', 'args'})  # the keys of a request, and no other
TIPS_MOST = 500  # commits a call may name in one list

_HEX = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
_BRANCH = re.compile(r'[A-Za-z0-9][\w./-]*')
_GITDIR = re.compile(r'gitdir: (/[^\n\x00]+)\n?')


@dataclass(frozen=True)
class Plan:
    """What runs: git's words, in `cwd`, with the git folder and work tree the verb names (none for a clone
    not yet made), and the file to write once git has made a clone: its mark."""

    cwd: Path
    words: list[str]
    git_dir: Path | None = None
    work_tree: Path | None = None
    mark: Path | None = None


def _commit(value: object) -> str:
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise Refused('The slot was given a commit that is not an object id.')
    return value


def _branch(value: object) -> str:
    if not isinstance(value, str) or not _BRANCH.fullmatch(value) or '..' in value or value.endswith('.lock'):
        raise Refused('The slot was given a branch name that is not a branch name.')
    return value


def _url(value: object) -> str:
    if not isinstance(value, str) or not value or value.startswith('-') or not _printable(value):
        raise Refused('The slot was given an address that is not one.')
    return value


def _commits(value: object) -> list[str]:
    if not isinstance(value, list) or len(value) > TIPS_MOST:
        raise Refused('The slot was given a list of commits that is not one.')
    return [_commit(one) for one in value]


def _printable(text: str) -> bool:
    return len(text.encode()) <= NAMES_LONGEST and all(ord(c) >= 32 and ord(c) != 127 for c in text)


# Each verb: the args it takes, with the kind of each, and where it runs. A verb with no args takes none.
ARGS: dict[str, dict[str, Callable[[object], Any]]] = {
    'clone': {'url': _url},
    'fetch': {},
    'worktree add': {'branch': _branch, 'base': _commit},
    'worktree remove': {},
    'worktree prune': {},
    'status': {},
    'rev-parse HEAD': {},
    'branch --show-current': {},
    'rev-list --left-right --count': {'tip': _commit},
    'rev-list HEAD --not': {'tips': _commits},
    'diff --name-only -z': {'base': _commit},
    'merge-base': {'one': _commit, 'two': _commit},
    'push --dry-run': {'branch': _branch},
    'checkout --detach': {'commit': _commit},
}
# The verbs that work on the clone (its git folder); the others work on a worktree (its own folder and admin).
ON_CLONE = frozenset({'clone', 'fetch', 'worktree add', 'worktree remove', 'worktree prune'})


def _clone_git(clone: Path) -> Path:
    """The git folder of a clone the slot made: a real folder, with the mark that `clone` wrote in it."""
    git = clone / '.git'
    if clone.is_symlink() or not clone.is_dir() or git.is_symlink() or not git.is_dir():
        raise Refused('The slot runs git only in a clone that it made: this folder has no git folder.')
    if not (git / MARK).is_file():
        raise Refused('The slot runs git only in a clone that it made: this clone was not made by the slot.')
    return git


def _worktree_admin(git: Path, folder: Path) -> Path:
    """The administration folder of a worktree of that clone: its `.git` file names it, in `worktrees`."""
    dot = folder / '.git'
    if folder.is_symlink() or not folder.is_dir() or dot.is_symlink() or not dot.is_file():
        raise Refused('The slot runs git only in a worktree of its clone: this folder has no .git file.')
    if dot.stat().st_size > NAMES_LONGEST:
        raise Refused('The slot runs git only in a worktree of its clone: this .git file is not one.')
    found = _GITDIR.fullmatch(dot.read_text(encoding='utf-8', errors='replace'))
    if found is None:
        raise Refused('The slot runs git only in a worktree of its clone: this .git file is not one.')
    admin = Path(found.group(1))
    if admin.parent != git / 'worktrees' or admin.is_symlink() or not admin.is_dir():
        raise Refused('The slot runs git only in a worktree of its clone: its .git file names another clone.')
    return admin


def _plan(verb: str, args: dict[str, Any], clone: Path, folder: Path) -> Plan:
    """The git command of a verb, with its checks on the folders. Raises Refused when one of them fails."""
    if verb == 'clone':
        if folder != clone or folder.exists() or not folder.parent.is_dir():
            raise Refused('The slot clones only into a folder that is not there yet, in one that is.')
        words = ['clone', '--no-checkout', '--quiet', '--', args['url'], str(folder)]
        return Plan(folder.parent, words, mark=folder / '.git' / MARK)
    git = _clone_git(clone)
    if verb == 'fetch':
        if folder != clone:
            raise Refused('The slot fetches a clone, not a folder in it.')
        return Plan(clone, ['fetch', '--quiet', '--prune', 'origin'], git)
    if verb == 'worktree prune':
        return Plan(clone, ['worktree', 'prune'], git)
    if verb == 'worktree add':
        if folder.exists() or folder == clone:
            raise Refused('The slot adds a worktree in a folder that is not there yet.')
        words = ['worktree', 'add', '--quiet', '--no-track', '-b', args['branch'], str(folder), args['base']]
        return Plan(clone, words, git)
    if verb == 'worktree remove':
        _worktree_admin(git, folder)  # checked: the folder is a worktree of this clone
        return Plan(clone, ['worktree', 'remove', str(folder)], git)
    admin = _worktree_admin(git, folder)
    words: dict[str, Callable[[], list[str]]] = {
        'status': lambda: ['status', '--porcelain', '-z', '--ignore-submodules=all'],
        'rev-parse HEAD': lambda: ['rev-parse', 'HEAD'],
        'branch --show-current': lambda: ['branch', '--show-current'],
        'rev-list --left-right --count': lambda: [
            'rev-list',
            '--left-right',
            '--count',
            f'{args["tip"]}...HEAD',
        ],
        'rev-list HEAD --not': lambda: ['rev-list', 'HEAD', '--not', *args['tips']],
        'diff --name-only -z': lambda: ['diff', '--name-only', '-z', args['base'], 'HEAD'],
        'merge-base': lambda: ['merge-base', args['one'], args['two']],
        'push --dry-run': lambda: [
            'push',
            '--dry-run',
            '--quiet',
            'origin',
            f'HEAD:refs/heads/{args["branch"]}',
        ],
        'checkout --detach': lambda: ['checkout', '--quiet', '--detach', args['commit']],
    }
    return Plan(folder, words[verb](), admin, folder)


def _ends_group(pid: int) -> None:
    """Kills every process of the group a call started: the call's own, and any child of it."""
    with contextlib.suppress(ProcessLookupError):  # the group is gone already
        os.killpg(pid, signal.SIGKILL)


def run_group(
    plan: Plan, env: dict[str, str], wait: float | None = None, limit: int | None = None, program: str = 'git'
) -> tuple[int, str]:
    """Runs the plan's git in its own session: its status and its answer. Refused when it is over `wait`
    seconds or its answer is over `limit` bytes, or when the answer is not text; then the group is killed.
    `program` is git, and a test's own program in its place."""
    wait = WAIT if wait is None else wait
    # The git folder and the work tree the verb names, by their own options: git works in no other folder.
    named = [] if plan.git_dir is None else ['--git-dir', str(plan.git_dir)]
    if plan.work_tree is not None:
        named += ['--work-tree', str(plan.work_tree)]
    limit = LIMIT if limit is None else limit
    proc = subprocess.Popen(
        [program, *named, *plan.words],
        cwd=plan.cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    out = proc.stdout
    if out is None:  # a pipe, as asked above: none, only if the process could not be given one
        _ends_group(proc.pid)
        raise Refused('The slot could not read the answer of git.')
    got = bytearray()
    over = threading.Event()

    def read() -> None:
        while chunk := os.read(out.fileno(), 65536):
            got.extend(chunk)
            if len(got) > limit:
                over.set()
                _ends_group(proc.pid)
                return

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        code = proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        _ends_group(proc.pid)
        proc.wait()
        reader.join(5)
        raise Refused(f'git did not end in {wait:.0f} seconds, so the slot ended it.') from None
    _ends_group(proc.pid)  # what the command left running in its group
    reader.join(5)
    if over.is_set():
        raise Refused('The answer of git is longer than the slot allows, so the slot refuses it.')
    try:
        return code, got.decode('utf-8')
    except UnicodeDecodeError:
        raise Refused('The answer of git is not text, so the slot refuses it.') from None


def serve(request: dict[str, Any], stdout: TextIO, listed: set[str], env: dict[str, str]) -> int:
    """Checks a verb request, runs its git and writes its answer to `stdout`. `listed`: the folders the runner
    listed for this start; `env`: the environment git is given (the place's own, see slot.given)."""
    try:
        plan, git_env = _check(request, listed, env)
    except Refused as problem:
        print(problem.args[0], file=sys.stderr, flush=True)
        return 2
    try:
        code, said = run_group(plan, git_env)
    except Refused as problem:
        print(problem.args[0], file=sys.stderr, flush=True)
        return 1
    if code:
        print(f'git ended with status {code}, so there is no answer', file=sys.stderr, flush=True)
        return 1
    if plan.mark is not None:  # the clone is the slot's: marked once git has made it
        plan.mark.write_text('made by the session side of Kairos\n')
    stdout.write(said)
    stdout.flush()
    return 0


def _check(request: dict[str, Any], listed: set[str], env: dict[str, str]) -> tuple[Plan, dict[str, str]]:
    """What the request asks, as a plan and the environment for git. Raises Refused otherwise."""
    if set(request) - KEYS or 'verb' not in request:
        raise Refused('The slot was given a request with a key it does not take.')
    verb = request['verb']
    if verb not in ARGS:
        raise Refused('The slot runs no git verb of that name.')
    args = request.get('args', {})
    if not isinstance(args, dict) or set(args) != set(ARGS[verb]):
        raise Refused(f'The slot runs "{verb}" only with the words it takes.')
    values = {name: check(args[name]) for name, check in ARGS[verb].items()}
    clone, folder = request.get('clone'), request.get('folder')
    if not isinstance(clone, str) or not isinstance(folder, str):
        raise Refused('The slot was given a request without a folder.')
    if clone not in listed or folder not in listed:
        raise Refused('The slot starts only in a folder that the runner listed for it.')
    git_env = {
        **env,
        'GIT_TERMINAL_PROMPT': '0',
        'GIT_ALLOW_PROTOCOL': 'https:ssh:file',  # not `ext`, which runs a program
    }
    return _plan(verb, values, Path(clone), Path(folder)), git_env
