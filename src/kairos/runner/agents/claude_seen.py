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
HERE = 'kairos-here'  # and one: somebody spoke to it, answered it or stopped it there
EVENTS = ('SessionStart', 'UserPromptSubmit', 'PermissionRequest', 'Stop')
LISTED = {True: 2.0, False: 10.0}  # seconds between looks at Claude's own list, with a question open or not
FRESH = 10.0  # seconds in which a question is looked at all the time: somebody may answer it at once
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


def status(session: str) -> str:
    """How Claude Code itself lists this session: busy, idle or waiting. Nothing when it cannot tell."""
    with contextlib.suppress(OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError):
        done = subprocess.run(['claude', 'agents', '--json'], capture_output=True, text=True, timeout=10)
        return next(one['status'] for one in json.loads(done.stdout) if one.get('sessionId') == session)
    return ''


class Turn:
    """Whether Claude is in a turn, or asks for a permission in one. A hook tells when either begins and when
    a turn is over, but none when somebody answers in the window or stops the turn there. Claude's own list
    shows that, so it is looked at as long as it matters."""

    def __init__(self) -> None:
        self.on = self.asks = False
        self._session = ''
        self._seen = ''  # what the list said last, since the last event
        self._background = False  # the turn is over, but for what still runs
        self._next = self._fresh = 0.0

    def event(self, told: dict[str, Any]) -> list[str]:
        what, before, asked = told.get('hook_event_name'), self.on, self.asks
        self._session, self._seen = str(told.get('session_id') or self._session), ''
        if what == 'UserPromptSubmit':
            self.on, self._background = True, False
        elif what == 'PermissionRequest':
            self.on = self.asks = True
            self._fresh = time.monotonic() + FRESH
        elif what == 'Stop':
            self._background = bool(told.get('background_tasks'))
            self.on = self._background
            self.asks = self.asks and self._background
        self._next = self._after()
        if asked and not self.asks:
            return [_here(True, time.time())]  # a turn does not end with a question open
        # With a question open this may be another part of it that goes on.
        return [_here(True)] if what == 'UserPromptSubmit' and not before and not self.asks else []

    def _after(self) -> float:
        now = time.monotonic()
        return now if self.asks and now < self._fresh else now + LISTED[self.asks]

    def look(self) -> list[str]:
        if not self.on or time.monotonic() < self._next:
            return []
        self._next = self._after()
        looked = time.time()
        before, self._seen = self._seen, status(self._session)
        if not self._seen:
            self._seen = before
            return []
        if self.asks:
            if before != 'waiting' or self._seen == 'waiting':
                return []
            self.asks, self.on = False, self._seen != 'idle' or self._background
            return [_here(self.on, looked)]
        # Twice, so that a turn that only just began or ended is not taken for one that was stopped.
        if self._background or (before, self._seen) != ('idle', 'idle'):
            return []
        self.on = False
        return [_here(False, looked)]


def _here(at_work: bool, settled: float = 0) -> str:
    """`settled`: whatever it asked before this moment needs no answer any more."""
    return json.dumps({'type': HERE, 'at_work': at_work, 'settled': settled})


class Window:
    def __init__(self, name: str, notes: Path) -> None:
        self.name = name
        self.notes = notes
        self.events = Tail(notes / 'events.jsonl', from_end=True)
        self.talk: Tail | None = None
        self.place: Place | None = None
        self.turn = Turn()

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
        out, here, over = [], [], False
        for line in self.events.lines():
            with contextlib.suppress(ValueError):
                event = json.loads(line)
                if self.talk is None and event.get('transcript_path'):
                    # What was said before this window opened was told before.
                    self.talk = Tail(Path(event['transcript_path']), from_end=(self.notes / 'told').exists())
                    (self.notes / 'told').touch()
                    self.place = Place(Path(event['transcript_path']))
                here += self.turn.event(event)
                # With something still running in the background, Claude goes on by itself afterwards.
                over = over or (event.get('hook_event_name') == 'Stop' and not event.get('background_tasks'))
        if over:
            time.sleep(LOOK)  # the last words reach the file a moment after the hook
        if self.place:
            out += self.place.news()
        if self.talk:
            out += [kept for line in self.talk.lines() if (kept := said(line))]
        here += self.turn.look()
        if over and self.turn.on:  # somebody spoke to it again right after
            return [*out, json.dumps({'type': 'result'}), *here]
        return [*out, *here, *([json.dumps({'type': 'result'})] if over else [])]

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
