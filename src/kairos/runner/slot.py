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
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import TextIO

from kairos.errors import Refused

PROGRAM = 'claude'
# The modes a project may use (projects.py): `bypassPermissions` is not one of them, and no other is allowed.
MODES = ('auto', 'acceptEdits', 'manual', 'plan', 'dontAsk', 'default')
SKIPPING = ('bypassPermissions', '--dangerously-skip-permissions', '--allow-dangerously-skip-permissions')


def check(request: object, listed: Path) -> dict[str, object]:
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
    return {'folder': folder, 'argv': argv, 'env': env}


def _listed(file: Path) -> set[str]:
    try:
        return set(file.read_text().splitlines())
    except FileNotFoundError:
        return set()


def serve(stdin: TextIO, stdout: TextIO, listed: Path) -> int:
    """Reads the start from `stdin`, runs it, and passes what it says to `stdout` and what is said to it on.
    Its errors are on stderr: the runner keeps them as the reason of a failure."""
    try:
        request = check(json.loads(stdin.readline() or 'null'), listed)
    except (Refused, ValueError) as problem:
        reason = problem.args[0] if isinstance(problem, Refused) else 'The slot was given no start.'
        print(reason, file=sys.stderr, flush=True)
        return 2
    process = subprocess.Popen(
        [PROGRAM, *request['argv'][1:]],
        cwd=request['folder'],
        env=request['env'],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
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
