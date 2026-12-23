"""A command of a project, run on this machine with no Claude session (KAI-315, see floor/commands.py).

The command is a shell script in its own folder, `commands/<job>` under the runner's root, run in a fresh
checkout (`workspace.for_once`). It is started in a new session, so that it outlives the runner that started
it: the runner that comes next finds it again by its folder, waits for it, and reports its result then. Its
time limit is kept in the folder too, as a clock, not as a timer of this process.

Its environment is `Config.session_environment()` (the names a session is given) plus `KAIROS_TICKETS`,
`KAIROS_BRANCHES`, `KAIROS_COMMIT`, `KAIROS_TO` (the branch a phase's command moves, if any) and
`KAIROS_RESULT`. No key of Kairos is in it.

Each run has one outcome:
- the time limit reached: failed, and the sentence says the limit;
- `KAIROS_RESULT` holds `retry`: could not run;
- no exit code, because the command ended without one (its machine or runner was stopped while it ran):
  could not run;
- otherwise the exit code decides: 0 is success, anything else failed. An empty or missing result file is
  no word.

The output is the last characters of the log, the full log stays in the folder.
"""

import contextlib
import json
import os
import shlex
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

COMMANDS = 'commands'  # under the runner's root: one folder per job
PREFIX = 'cmd-'  # the name of a command's checkout: a clean-up at start leaves these to the command
TAKEN = 'taken'  # in the folder from the take on: a runner stopped before the command starts leaves this
TAIL = 4000  # the most characters of output a result keeps
RETRY = 'retry'
POLL = 0.5


def folder_of(root: Path, job: str) -> Path:
    """The folder of one job's command, under the runner's root."""
    return root / COMMANDS / job


def begin(folder: Path) -> None:
    """Keeps the folder of a command the runner has taken, before its checkout: so a runner stopped before the
    command starts still leaves it for the next runner, which hands in that it could not run."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / TAKEN).touch()


def keep(folder: Path, result: dict[str, str]) -> dict[str, str]:
    """Keeps the outcome of a command in its folder, so that it is handed in again if the report was lost."""
    _write(folder / 'outcome.json', result)
    return result


def _write(path: Path, value: Any) -> None:
    fresh = path.with_suffix(path.suffix + '.new')
    fresh.write_text(json.dumps(value))
    fresh.replace(path)  # one rename: a reader never sees half of it


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def start(
    folder: Path, checkout: Path, spec: dict[str, Any], environment: dict[str, str]
) -> subprocess.Popen[bytes]:
    """Starts the command of `spec` (command, job, commit, minutes, tickets, branches) in `checkout`. Its
    folder keeps what a later runner needs: the pid, the time it is over, the commit, and the file of its exit
    code once it ends."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / 'command.sh'
    script.write_text(spec['command'] + '\n')
    result = folder / 'result'
    result.write_text('')  # present, and empty: the exit code decides unless the command writes to it
    env = {
        **environment,
        'KAIROS_TICKETS': spec.get('tickets', ''),
        'KAIROS_BRANCHES': spec.get('branches', ''),
        'KAIROS_COMMIT': spec['commit'],
        'KAIROS_TO': spec.get('to', ''),
        'KAIROS_RESULT': str(result),
    }
    # The exit code is written by the shell after the command, by one rename.
    code, part = folder / 'exit.part', folder / 'exit'
    wrapper = f'sh {_q(script)}; echo $? > {_q(code)}; mv {_q(code)} {_q(part)}'
    with (folder / 'log').open('wb') as log:
        proc = subprocess.Popen(
            ['/bin/sh', '-c', wrapper],
            cwd=checkout,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,  # its own group: a runner that stops does not stop it
        )
    _write(
        folder / 'meta.json',
        {
            'job': spec['job'],
            'pid': proc.pid,
            'until': time.time() + spec['minutes'] * 60,
            'minutes': spec['minutes'],
            'commit': spec['commit'],
        },
    )
    return proc


def _q(path: Path) -> str:
    return shlex.quote(str(path))


def _exit_code(folder: Path) -> int | None:
    try:
        return int((folder / 'exit').read_text().strip())
    except (OSError, ValueError):
        return None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _kill(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)  # the group: the command and what it started


def wait(folder: Path, proc: subprocess.Popen[bytes] | None = None) -> dict[str, str]:
    """Waits until the command has an outcome, and returns it. `proc`: the process this runner started. With
    none, an earlier runner started the command, and only its pid is known. A stop of the runner does not end
    the command: only the time limit does."""
    meta = _read(folder / 'meta.json')
    if meta is None:
        return _outcome(folder, {'pid': 0, 'minutes': 0, 'commit': ''}, 'gone', None)
    while True:
        code = _exit_code(folder)
        if code is not None:
            return _outcome(folder, meta, 'exit', code)
        ended = proc.poll() is not None if proc is not None else not _alive(meta['pid'])
        if ended:
            code = _exit_code(folder)  # it may have been written just now
            return _outcome(folder, meta, 'exit' if code is not None else 'gone', code)
        if time.time() >= meta['until']:
            _kill(meta['pid'])
            if proc is not None:
                proc.wait()
            return _outcome(folder, meta, 'limit', None)
        time.sleep(POLL)


def _outcome(folder: Path, meta: dict[str, Any], how: str, code: int | None) -> dict[str, str]:
    """The one outcome of a run, kept in the folder so that it is reported again if the report was lost."""
    said = _words(folder / 'result')
    if how == 'limit':
        outcome = 'failed'
        minutes = meta['minutes']
        unit = 'minute' if minutes == 1 else 'minutes'
        sentence = f'The time limit of {minutes} {unit} was reached, so the command was stopped: failed.'
    elif said == RETRY:
        outcome = 'could not run'
        sentence = 'The command asked to be tried again, so it could not run.'
    elif how == 'gone':
        outcome = 'could not run'
        sentence = (
            'The command ended without an exit code, so it could not run: its runner or machine stopped.'
        )
    elif code == 0:
        outcome, sentence = 'success', 'The command exited with code 0.'
    else:
        outcome, sentence = 'failed', f'The command exited with code {code}.'
    return keep(
        folder,
        {
            'outcome': outcome,
            'sentence': sentence,
            'output': _tail(folder / 'log'),
            'commit': str(meta.get('commit', '')),
        },
    )


def resume(folder: Path) -> dict[str, str] | None:
    """The outcome of a command an earlier runner took: what it gave when it is kept, else waited for while it
    runs. A command taken but never started (its runner stopped before the checkout ended) could not run. None
    when the folder holds no command."""
    kept = _read(folder / 'outcome.json')
    if kept is not None:
        return kept
    if _read(folder / 'meta.json') is not None:
        return wait(folder)
    if not (folder / TAKEN).is_file():
        return None
    return keep(
        folder,
        {
            'outcome': 'could not run',
            'sentence': 'The runner stopped before the command started, so it could not run.',
            'output': '',
            'commit': '',
        },
    )


def reported(folder: Path) -> None:
    """Marks a command's outcome as handed in, so a later runner does not hand it in again."""
    (folder / 'reported').touch()


def unreported(root: Path) -> list[Path]:
    """The commands of this runner's root whose outcome is not yet handed in: taken (or started, with meta),
    and no `reported` mark."""
    out = []
    base = root / COMMANDS
    if not base.is_dir():
        return out
    for folder in sorted(base.iterdir()):
        taken = (folder / 'meta.json').is_file() or (folder / TAKEN).is_file()
        if taken and not (folder / 'reported').exists():
            out.append(folder)
    return out


def _words(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ''


def _tail(path: Path) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ''
    return data[-TAIL * 4 :].decode('utf-8', errors='replace')[-TAIL:]
