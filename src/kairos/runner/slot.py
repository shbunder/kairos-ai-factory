"""The slot: what runs as the session user, and starts `claude` for the runner (KAI-227).

The runner's first line of input says what to start: the command (`claude` and its options), the folder it
works in and the environment it is given. The slot checks that, starts the command in that folder, and passes
its input and output on, line by line, until the command ends. It starts nothing else.

The rules, each with a test that fails without it (tests/test_slot.py):
- only a folder that the runner listed in the file `--listed`, which the runner writes and the session user
  cannot write (so a session cannot list a folder of its own);
- only the program `claude`, and never a permission mode that skips the checks: `bypassPermissions` and
  `--dangerously-skip-permissions` are refused, and so is any mode the project does not use.

A refused start writes its reason to the slot's errors (stderr), and the slot ends with status 2. Its input
and output are its standard ones when a runner of this user starts it, and the one connection of a socket
that systemd made when a unit starts it (`--listen-fd`).
"""

import contextlib
import json
import os
import pwd
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, TextIO

from kairos.errors import Refused
from kairos.runner import slot_git

PROGRAM = 'claude'
# The modes a project may use (projects.py): `bypassPermissions` is not one of them, and no other is allowed.
MODES = ('auto', 'acceptEdits', 'manual', 'plan', 'dontAsk', 'default')
SKIPPING = ('bypassPermissions', '--dangerously-skip-permissions', '--allow-dangerously-skip-permissions')
LONGEST_WAIT = 120.0  # seconds a one-off command may run: what the runner asks of a look at Claude
# What the runner's environment says of a home, a name or a folder of its own: a place's program has its own
# account's, so these are never passed on. The place's path is its own too (see `given`).
OWN_NAMES = ('HOME', 'USER', 'LOGNAME', 'SHELL', 'PATH', 'TMPDIR')
OWN_PREFIX = 'XDG_'


def given(env: dict[str, str]) -> dict[str, str]:
    """The environment a program of this place is started with: the runner's, without its own homes and
    folders, and with the place's own account in their stead, and the place's own way to find programs. So a
    session of the session user finds its own sign-in and its own `claude`, and never the runner's."""
    kept = {k: v for k, v in env.items() if k not in OWN_NAMES and not k.startswith(OWN_PREFIX)}
    account = pwd.getpwuid(os.getuid())
    return {
        **kept,
        'HOME': account.pw_dir,
        'USER': account.pw_name,
        'LOGNAME': account.pw_name,
        'SHELL': account.pw_shell or '/bin/sh',
        'PATH': os.environ.get('PATH', ''),
    }


def check(request: object, listed: Path) -> dict[str, Any]:
    """What the request asks, if the slot may start it. Raises `Refused` with the reason otherwise."""
    if not isinstance(request, dict):
        raise Refused('The slot was given something that is not a start.')
    folder, argv, env = request.get('folder'), request.get('argv'), request.get('env')
    if not isinstance(folder, str) or not isinstance(argv, list) or not isinstance(env, dict):
        raise Refused('The slot was given a start without a folder, a command or an environment.')
    if not all(isinstance(word, str) for word in argv) or not argv or argv[0] != PROGRAM:
        raise Refused(f'The slot starts only {PROGRAM}.')
    for word in argv:
        if any(skip in word for skip in SKIPPING):
            raise Refused('The slot refuses a start that skips the permission checks.')
    if '--permission-mode' in argv:
        at = argv.index('--permission-mode') + 1
        if at >= len(argv) or argv[at] not in MODES:
            raise Refused('The slot refuses a permission mode that the project does not use.')
    if folder not in _listed(listed):
        raise Refused('The slot starts only in a folder that the runner listed for it.')
    once, wait = _timing(request)
    return {'folder': folder, 'argv': argv, 'env': env, 'once': once, 'wait': wait}


def _timing(request: dict[str, Any]) -> tuple[bool, float]:
    """Whether the start is a one-off command, and how long it may run: a session has no time of its own."""
    once, wait = request.get('once', False), request.get('wait', 0)
    if once is not True and once is not False:
        raise Refused('The slot was given a start that is neither a session nor a one-off command.')
    if once and not (isinstance(wait, (int, float)) and 0 < wait <= LONGEST_WAIT):
        raise Refused(f'The slot runs a one-off command for at most {LONGEST_WAIT:.0f} seconds.')
    return once, wait


def _listed(file: Path) -> set[str]:
    try:
        return set(file.read_text().splitlines())
    except FileNotFoundError:
        return set()


def serve(stdin: TextIO, stdout: TextIO, listed: Path) -> int:
    """Reads the start from `stdin`, runs it, and passes what it says to `stdout` and what is said to it on.
    Its errors are on stderr: the runner keeps them as the reason of a failure."""
    try:
        raw = json.loads(stdin.readline() or 'null')
    except ValueError:
        print('The slot was given no start.', file=sys.stderr, flush=True)
        return 2
    if isinstance(raw, dict) and 'verb' in raw:  # a git verb of the session side: its own checks (slot_git)
        return slot_git.serve(raw, stdout, _listed(listed), given({}))
    try:
        request = check(raw, listed)
    except Refused as problem:
        print(problem.args[0], file=sys.stderr, flush=True)
        return 2
    if request['once']:
        return _once(request, stdout)
    try:
        process = subprocess.Popen(
            [PROGRAM, *request['argv'][1:]],
            cwd=request['folder'],
            env=given(request['env']),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
    except OSError as problem:  # claude is not on this place's path, or its folder is gone
        print(
            f'The slot could not start {PROGRAM}: {problem.strerror or problem}', file=sys.stderr, flush=True
        )
        return 2
    # What the runner says after the start goes to the program; what the program says goes back, line by line.
    out = threading.Thread(target=_copy, args=(process.stdout, stdout), daemon=True)
    out.start()
    feed = process.stdin
    for line in stdin:
        if feed is None or process.poll() is not None:
            break
        try:
            feed.write(line)
            feed.flush()
        except (OSError, ValueError):  # the program is gone, or its input was closed
            break
    if feed is not None:
        with contextlib.suppress(OSError):  # it may be closed already
            feed.close()
    code = process.wait()
    out.join(5)
    return code


def _once(request: dict[str, Any], stdout: TextIO) -> int:
    """A one-off command, such as a look at Claude's version: run to its end, its output is the answer. Its
    errors are not passed on; a command that fails or does not end in time gives an answer of nothing."""
    try:
        done = subprocess.run(
            [PROGRAM, *request['argv'][1:]],
            cwd=request['folder'],
            env=given(request['env']),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=float(request['wait']),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 1
    stdout.write(done.stdout)
    stdout.flush()
    return done.returncode


def _copy(source: TextIO | None, target: TextIO) -> None:
    for line in source or ():
        target.write(line)
        target.flush()


def accept(listening: socket.socket, listed: Path) -> int:
    """The one connection the runner makes to a slot that systemd started: its input and output are that
    connection. systemd made the socket and the runner owns it, so the session user cannot connect to it."""
    connection, _ = listening.accept()
    with connection, connection.makefile('r') as stdin, connection.makefile('w') as stdout:
        return serve(stdin, stdout, listed)


def main(words: list[str]) -> int:
    """`--listed FILE`, and `--listen-fd N` when systemd made the socket on the file descriptor N."""
    if len(words) not in (2, 4) or words[0] != '--listed' or (len(words) == 4 and words[2] != '--listen-fd'):
        print('usage: kairos.runner.slot --listed FILE [--listen-fd N]', file=sys.stderr)
        return 2
    listed = Path(words[1])
    if len(words) == 4:
        return accept(socket.socket(fileno=int(words[3])), listed)
    return serve(sys.stdin, sys.stdout, listed)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
