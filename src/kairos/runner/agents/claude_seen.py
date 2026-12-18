"""Claude Code as a session its owner also sees in the Claude app: the ordinary program in a tmux window,
with Remote Control on.

This program stands between the runner and that window. To the runner it looks like the hidden kind:
messages come in as lines, and what Claude says goes out as lines. A message is pasted into the window;
what Claude says is read from the conversation file Claude keeps; a hook tells when a turn is over.
"""

import contextlib
import json
import shlex
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

TRUST = 'Yes, I trust this folder'
PLACE = 'kairos-place'  # a line of our own: where the Claude app shows this session
READY = 60.0
LOOK = 0.4


def note(file: str) -> None:
    """Run by Claude Code as a hook: keeps what it was told, one line each."""
    told = sys.stdin.read().replace('\n', ' ')
    with Path(file).open('a') as out:
        out.write(told + '\n')


def script(environment: dict[str, str], command: list[str]) -> str:
    """What the window runs: Claude Code with exactly this environment, whatever tmux had."""
    lines = [
        f'export {name}={shlex.quote(value)}' for name, value in environment.items() if name.isidentifier()
    ]
    names = r's/^\(CLAUDE[A-Z_]*\|ANTHROPIC_[A-Z_]*\)=.*/\1/p'
    forget = f'for name in $(env | sed -n "{names}"); do unset "$name"; done'
    return '\n'.join(['#!/bin/sh', forget, *lines, f'exec {shlex.join(command)}', ''])


def tmux(*words: str, text: str | None = None) -> str:
    done = subprocess.run(['tmux', *words], input=text, capture_output=True, text=True, timeout=30)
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
    if told.get('type') != 'assistant' or told.get('isSidechain'):
        return None
    return json.dumps({'type': 'assistant', 'message': told.get('message')})


class Place:
    """Reads from the conversation file where the Claude app shows this session, and under which name.
    It reads from the beginning: a session that wakes up may have said so before we looked."""

    def __init__(self, file: Path) -> None:
        self._file = Tail(file)
        self._address = self._name = ''

    def news(self) -> list[str]:
        before = (self._address, self._name)
        for line in self._file.lines():
            if '"bridge_status"' not in line and '"custom-title"' not in line:
                continue  # most of the file, and some of it is long
            with contextlib.suppress(ValueError):
                told = json.loads(line)
                if told.get('subtype') == 'bridge_status':
                    self._address = told.get('url') or self._address
                elif told.get('type') == 'custom-title':
                    self._name = told.get('customTitle') or self._name
        if not self._address or before == (self._address, self._name):
            return []
        return [json.dumps({'type': PLACE, 'address': self._address, 'name': self._name})]


class Window:
    def __init__(self, name: str, notes: Path) -> None:
        self.name = name
        self.notes = notes
        self.events = Tail(notes / 'events.jsonl', from_end=True)
        self.talk: Tail | None = None
        self.place: Place | None = None

    @property
    def there(self) -> bool:
        return (
            subprocess.run(['tmux', 'has-session', '-t', f'={self.name}'], capture_output=True).returncode
            == 0
        )

    def open(self, folder: str) -> None:
        if not self.there:
            start = str(self.notes / 'start.sh')
            tmux('new-session', '-d', '-s', self.name, '-x', '200', '-y', '50', '-c', folder, 'sh', start)
        until = time.monotonic() + READY
        while time.monotonic() < until:
            screen = self.screen()
            if key := trust_step(screen):
                tmux('send-keys', '-t', f'={self.name}:', key)
            elif any(line.startswith('❯') for line in screen.splitlines()):
                return
            time.sleep(LOOK)
            if not self.there:
                break
        raise RuntimeError(f'Claude Code did not come up in the window: {self.screen()[-600:].strip()}')

    def screen(self) -> str:
        with contextlib.suppress(RuntimeError):
            return tmux('capture-pane', '-p', '-t', f'={self.name}:')
        return ''

    def say(self, text: str) -> None:
        tmux('load-buffer', '-b', self.name, '-', text=text)
        tmux('paste-buffer', '-p', '-d', '-b', self.name, '-t', f'={self.name}:')
        time.sleep(LOOK)
        tmux('send-keys', '-t', f'={self.name}:', 'Enter')

    def heard(self) -> list[str]:
        """New lines for the runner. A turn's end comes after everything said in it."""
        out, over = [], False
        for line in self.events.lines():
            with contextlib.suppress(ValueError):
                event = json.loads(line)
                if self.talk is None and event.get('transcript_path'):
                    # What was said before this window opened was told before.
                    self.talk = Tail(Path(event['transcript_path']), from_end=(self.notes / 'told').exists())
                    (self.notes / 'told').touch()
                    self.place = Place(Path(event['transcript_path']))
                # With something still running in the background, Claude goes on by itself afterwards.
                over = over or (event.get('hook_event_name') == 'Stop' and not event.get('background_tasks'))
        if over:
            time.sleep(LOOK)  # the last words reach the file a moment after the hook
        if self.place:
            out += self.place.news()
        if self.talk:
            out += [kept for line in self.talk.lines() if (kept := said(line))]
        return [*out, json.dumps({'type': 'result'})] if over else out

    def close(self) -> None:
        with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):
            tmux('kill-session', '-t', f'={self.name}')


def main(arguments: list[str]) -> int:
    name, folder, notes = arguments[:3]
    window = Window(name, Path(notes))

    def stop(*_: Any) -> None:
        window.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    try:
        window.open(folder)
    except RuntimeError as problem:
        window.close()
        print(problem, file=sys.stderr)
        return 1

    def listen() -> None:
        for line in sys.stdin:
            with contextlib.suppress(ValueError, KeyError, RuntimeError):
                window.say(json.loads(line)['message']['content'])
        window.close()  # no more messages will come: the work is over, the conversation is kept

    threading.Thread(target=listen, daemon=True).start()
    while window.there:
        for line in window.heard():
            print(line, flush=True)
        time.sleep(LOOK)
    for line in window.heard():
        print(line, flush=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1] == '--note':
        note(sys.argv[2])
    else:
        sys.exit(main(sys.argv[1:]))
