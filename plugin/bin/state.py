"""Tells the factory whether a session somebody opened by hand works, waits for them, or is quiet.

Run by Claude Code as a hook. It says nothing to Claude and never holds it up: a second process of its own
does the telling, and whatever goes wrong there is left as it is. It sends the state and what the board shows
of a session: its id, its folder, repository and branch. Never what was said, or what it wants to do.

A hook tells when a question comes up, but none tells that it was answered. So while one is open, this looks
at Claude Code's own list of sessions.
"""

from __future__ import annotations  # Python 3.9, which Apple brings, has to load this

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

from origin import git, origin

STATES = {'busy': 'working', 'idle': 'idle', 'waiting': 'waiting'}  # as Claude Code lists them
ASKS = 'input needed', 'permission prompt'  # its own words for what it waits for
TRIES = (0, 2, 10)  # seconds before each try
GIT = 30  # seconds git may take: nobody waits for `follow`, and without an address the factory drops the news
GONE = 'ended', ''
SURE = 3  # looks: with two questions the list says in between that it works


def means(told: dict[str, Any]) -> tuple[str, str]:
    """The state after this event, and what it waits for."""
    event = told.get('hook_event_name')
    if event == 'PermissionRequest':
        return 'waiting', ASKS[told.get('tool_name') != 'AskUserQuestion']
    if event == 'Stop' and told.get('background_tasks'):
        return 'working', ''  # Claude goes on by itself when that is ready
    return {'UserPromptSubmit': 'working', 'SessionEnd': 'ended'}.get(str(event), 'idle'), ''


def listed(session: str) -> tuple[str, str] | None:
    """How Claude Code lists it now: `GONE` when it is not there, None when it cannot be told."""
    claude = shutil.which('claude') or os.environ.get('CLAUDE_CODE_EXECPATH') or 'claude'
    try:
        done = subprocess.run([claude, 'agents', '--json'], capture_output=True, text=True, timeout=10)
        one = next((one for one in json.loads(done.stdout) if one.get('sessionId') == session), None)
        if one is None:
            return GONE
        return STATES[one['status']], str(one.get('waitingFor') or '')
    except (OSError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError):
        return None


def send(one: dict[str, Any]) -> bool:
    """False when the factory does not want to hear of this session, or of this state: a newer one came."""
    address, key = (os.environ.get(f'CLAUDE_PLUGIN_OPTION_{name}', '') for name in ('ADDRESS', 'KEY'))
    headers = {'Authorization': f'Bearer {key}', 'User-Agent': 'kairos-state'}
    headers['Content-Type'] = 'application/json'
    url = f'{address.rstrip("/")}/api/agent/session'
    ask = urllib.request.Request(url, json.dumps(one).encode(), headers)  # noqa: S310 - the owner's own address
    for pause in TRIES:
        time.sleep(pause)
        try:
            with urllib.request.urlopen(ask, timeout=5) as answer:  # noqa: S310
                return bool(json.load(answer).get('ok'))
        except urllib.error.HTTPError as no:
            if no.code < 500:
                return False  # such as a factory from before it knew this
        except (OSError, ValueError):
            continue
    return True


def follow(one: dict[str, Any]) -> None:
    """Tells this event, and then how it goes on for as long as a question is open."""
    folder = one['folder']
    one['repo'] = origin(folder, wait=GIT)
    one['branch'] = git(folder, 'branch', '--show-current', wait=GIT)
    wanted = send(one)
    began, calm, known = time.monotonic(), 0, False
    looks = SURE if one['state'] == 'waiting' else 1
    while wanted and one['state'] != 'ended' and calm < looks:
        time.sleep(1 if time.monotonic() - began < 60 else 3)
        at, now = time.time(), listed(one['id'])
        if now is None or (now == GONE and not known):
            return  # not every session is in that list
        known, calm = True, calm + 1
        if now[0] == 'waiting':
            looks, calm = SURE, 0
        if now == GONE and calm < looks:
            continue
        if 'waiting' in (now[0], one['state']) and now[0] != one['state']:
            one |= {'state': now[0], 'waiting': now[1], 'at': at}
            wanted = send(one)


def main() -> None:
    if sys.argv[1:] == ['--follow']:
        follow(json.load(sys.stdin))
        return
    told = json.load(sys.stdin)
    given = all(os.environ.get(f'CLAUDE_PLUGIN_OPTION_{name}') for name in ('ADDRESS', 'KEY'))
    # A script that runs Claude for one answer is nobody's session.
    if not given or os.environ.get('CLAUDE_CODE_ENTRYPOINT', '').startswith('sdk'):
        return
    state, waiting = means(told)
    one = {'id': told['session_id'], 'state': state, 'waiting': waiting, 'at': time.time()}
    one['folder'] = told.get('cwd') or ''
    quiet = subprocess.DEVNULL
    beside = subprocess.Popen(
        [sys.executable, __file__, '--follow'],
        stdin=subprocess.PIPE, stdout=quiet, stderr=quiet, start_new_session=True,
    )  # fmt: skip
    if beside.stdin:
        beside.stdin.write(json.dumps(one).encode())
        beside.stdin.close()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError):
        sys.exit(0)
