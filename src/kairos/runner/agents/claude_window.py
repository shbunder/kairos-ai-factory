"""What Claude Code keeps beside a session, and a tmux window for one that needs the ordinary program.

The hooks of a session note what happens in a file in its notes; the runner reads that. Claude in the cloud
(claude_cloud.py) is started from the ordinary program in a window, and what it says is read from the
conversation file Claude keeps.
"""

import hashlib
import json
import re
import shlex
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

NOTED = 'events.jsonl'  # what the hooks note, in the session's notes
TRUST = 'Yes, I trust this folder'
PLACE = 'kairos-place'  # a line of our own: where Claude's cloud shows this session
NOTHING = 'No response requested.'  # Claude Code puts this below words it was cut off from; Claude did not
WITHDRAWN = 'kairos-withdrawn'  # approve.py notes this: the agent no longer wants an answer to a question
ASKED = 'kairos-asked'  # and this: a question of the agent's is with the hub, and it waits for the answer
ANSWERED = 'kairos-answered'  # and this: that wait is over, whatever the answer
PASTED = re.compile(
    r'<(?:\\?/)?pasted_content\b[^>]*>'
)  # Claude Code puts this around most of what is pasted
LONG = ('tool_response', 'last_assistant_message')  # nobody reads these here


def keep(file: str, told: dict[str, Any]) -> None:
    """One line of what Claude Code told. Of what a tool was given only a mark of each value: enough to know
    it again, and what was written or run is not kept a second time."""
    kept = {name: value for name, value in told.items() if name not in LONG}
    if isinstance(given := told.get('tool_input'), dict):
        kept['tool_input'] = {name: _hash(value) for name, value in given.items()}
    with Path(file).open('a') as out:
        out.write(json.dumps(kept) + '\n')


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def script(environment: dict[str, str], command: list[str]) -> str:
    """What the window runs: Claude Code with exactly this environment, and no value on any command line. tmux
    hands down what its server had, which may be an agent or a bus of somebody's login, so the script first
    starts itself again under `env -i` with nothing but a mark, and then sets what is given. The values are
    in this file only until the script has read them: it removes itself before the program starts, so no
    value is left in the folder. Writing it again (a window opened again) takes the values from the runner's
    memory, not from this file."""
    lines = [
        '#!/bin/sh',
        '# Holds what the session is given until it has read it: then it removes itself.',
        'if [ "${KAIROS_CLEARED:-}" != 1 ]; then exec env -i KAIROS_CLEARED=1 sh "$0"; fi',
        'unset KAIROS_CLEARED',
    ]
    lines += [
        f'export {name}={shlex.quote(value)}' for name, value in environment.items() if name.isidentifier()
    ]
    lines.append('rm -f -- "$0"  # the values are read: this file holds none of them any more')
    lines.append(shlex.join(['exec', *command]))
    return '\n'.join([*lines, ''])


def tmux(*words: str, text: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """`env` is what a server that starts here is given: a server keeps its starting environment, and every
    window it makes after that has it too, so `new-session` is always given what a session is given."""
    done = subprocess.run(['tmux', *words], input=text, capture_output=True, text=True, timeout=30, env=env)
    if done.returncode:
        raise RuntimeError(f'tmux {words[0]}: {done.stderr.strip()[-300:]}')
    return done.stdout


def trust_step(screen: str) -> str | None:
    """Which key the question about trusting the folder needs next. The owner of this machine already
    said which repositories may be worked on here; that is the answer given."""
    if TRUST not in screen:
        return None
    chosen = next((line for line in screen.splitlines() if line.lstrip().startswith('❯')), '')
    return 'Enter' if TRUST in chosen else 'Down'


class Tail:
    """Reads whole new lines of a file that is still being written, also before it exists."""

    def __init__(self, file: Path | None, from_end: bool = False) -> None:
        self.file = file
        self._at = file.stat().st_size if from_end and file and file.exists() else 0

    def lines(self) -> list[str]:
        if self.file is None or not self.file.exists():
            return []
        with self.file.open('rb') as source:
            source.seek(self._at)
            fresh = source.read()
        whole = fresh[: fresh.rfind(b'\n') + 1]
        self._at += len(whole)
        return whole.decode(errors='replace').splitlines()


def said(line: str) -> str | None:
    """A line of the conversation file that the runner wants: what Claude itself said or did."""
    try:
        told = json.loads(line)
    except ValueError:
        return None
    if told.get('type') != 'assistant' or told.get('isSidechain') or _made_up(told):
        return None
    return json.dumps({'type': 'assistant', 'uuid': _mark(told), 'message': told.get('message')})


def _made_up(told: dict[str, Any]) -> bool:
    return (told.get('message') or {}).get('model') == '<synthetic>' and text_of(told) == NOTHING


def _mark(told: dict[str, Any]) -> str:
    """What this line of the conversation file is known by, also for a next program. Words that wait until
    Claude is ready have no name there, only a time."""
    return str(told.get('uuid') or told.get('timestamp') or '')


def text_of(one: dict[str, Any]) -> str:
    """The words in a line: of a person, of Claude, or sent while Claude was at work."""
    queued = one.get('attachment') or {}
    if queued.get('type') == 'queued_command':
        return str(queued.get('prompt') or '')
    content = (one.get('message') or {}).get('content') or ''
    if isinstance(content, str):
        return content
    return ' '.join(part['text'] for part in content if part.get('type') == 'text')


def plain(text: str) -> str:
    return ' '.join(PASTED.sub(' ', text).split())


def read(id: str) -> str:
    """For the runner: Claude read this message. The same line as the hidden kind says it with."""
    return json.dumps({'type': 'user', 'isReplay': True, 'uuid': id})
