"""Claude Code as a session its owner also sees in the Claude app: the ordinary program in a tmux window,
with Remote Control on.

This program stands between the runner and that window. To the runner it looks like the hidden kind:
messages come in as lines, and what Claude says goes out as lines. A message is pasted into the window;
what Claude says is read from the conversation file Claude keeps; a hook tells when a turn is over.
"""

import contextlib
import hashlib
import json
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NOTED = 'events.jsonl'  # what the hooks note, in the session's notes
TRUST = 'Yes, I trust this folder'
PLACE = 'kairos-place'  # a line of our own: where the Claude app shows this session
TYPED = 'kairos-typed'  # and one: the words somebody typed to it there
HERE = 'kairos-here'  # and one: somebody spoke to it, answered it or stopped it there
EVENTS = ('SessionStart', 'UserPromptSubmit', 'SubagentStop', 'Stop')
RAN = ('PostToolUse', 'PostToolUseFailure')  # after every tool, so these run beside the session
# What becomes of one question, as approve.py notes it, with the hub's name for that question.
ASKED, ANSWERED, WITHDRAWN = 'kairos-asked', 'kairos-answered', 'kairos-withdrawn'
LISTED = {True: 2.0, False: 10.0}  # seconds between looks at Claude's own list, with a question open or not
FRESH = 10.0  # seconds in which a question is looked at all the time: somebody may answer it at once
STEADY = 3.0  # seconds the list must say the same: it runs a moment behind
READY = 60.0
LOOK = 0.4
THERE = 2.0  # seconds between looks whether the window is still there: each one starts a program
PASTED = re.compile(r'</?pasted_content\b[^>]*>')  # Claude Code puts this around what is pasted into it
OURS = re.compile(
    r'(Kairos|You|Unknown|(Session|Member|Guest) ".*?") \| '
)  # what a lead is told: see spoken.py
LONG = ('tool_response', 'last_assistant_message', 'prompt')  # nobody reads these here


def keep(file: str, told: dict[str, Any]) -> None:
    """One line of what Claude Code told. Of what a tool was given only a mark of each value: enough to know
    it again, and what was written or run is not kept a second time."""
    kept = {name: value for name, value in told.items() if name not in LONG}
    if isinstance(given := told.get('tool_input'), dict):
        kept['tool_input'] = {name: _mark(value) for name, value in given.items()}
    with Path(file).open('a') as out:
        out.write(json.dumps(kept) + '\n')


def _mark(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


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


class Asked:
    """What was typed into the window, until the conversation file shows that Claude read it."""

    def __init__(self) -> None:
        self.waits: list[tuple[str, str]] = []  # the words, and their id
        self.shows = False  # this Claude Code keeps messages in a way we know

    def add(self, text: str, id: str) -> None:
        self.waits.append((plain(text), id))

    def read(self, line: str) -> list[str]:
        """Claude may take what was typed while it was at work as one message, in that order."""
        try:
            told = json.loads(line)
        except ValueError:
            return []
        if told.get('isSidechain') or told.get('type') not in ('user', 'attachment'):
            return []
        there, waits = plain(text_of(told)), [*self.waits]
        runs = (waits[i:j] for i in range(len(waits)) for j in range(i + 1, len(waits) + 1))
        found = next((run for run in runs if there == ' '.join(text for text, _ in run)), [])
        self.waits = [one for one in self.waits if one not in found]
        self.shows = self.shows or bool(found)
        return [read(id) for _, id in found] or self._typed(told, there)

    def _typed(self, told: dict[str, Any], there: str) -> list[str]:
        """Words that did not come from us: a person typed them, in the app or in this window. What may
        be ours is left out: it stands on the page already."""
        origin = told.get('origin') or (told.get('attachment') or {}).get('origin')
        person = isinstance(origin, dict) and origin.get('kind') == 'human'
        ours = OURS.match(there) or any(text in there for text, _ in self.waits)
        if not person or not there or ours or told.get('isMeta'):
            return []
        return [json.dumps({'type': TYPED, 'text': PASTED.sub('', text_of(told)).strip()})]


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


@dataclass
class Question:
    """A permission that was asked for. `part`: which subagent asked, '' for the session itself. `answered`:
    it was allowed; kept until its tool ran, so that this is not taken for the answer to one just like it."""

    part: str
    tool: str
    given: dict[str, str]
    answered: bool = False


class Turn:
    """Whether Claude is in a turn, and which questions stand open in it. Several can, from the session and
    from what it started, and each is closed only by what is known of that one: its tool ran, Claude took it
    back, or the part that asked it stopped. What cannot be told apart stays open.

    No hook tells that a turn was stopped in the window, or at once that somebody said yes there. Claude's own
    list of sessions shows those, so it is looked at as long as it matters."""

    def __init__(self) -> None:
        self.on = False
        self._questions: dict[str, Question] = {}
        self._session = ''
        self._background = False  # the turn is over, but for what still runs
        self._seen = ''  # what the list says, since the last event that mattered
        self._waited = False  # it said so since then
        self._since = self._next = self._fresh = 0.0

    @property
    def open(self) -> list[str]:
        return [id for id, one in self._questions.items() if not one.answered]

    def event(self, told: dict[str, Any]) -> list[str]:
        what, before = told.get('hook_event_name'), self.on
        self._session = str(told.get('session_id') or self._session)
        closed = self._closes(told)
        if not closed and what in (*RAN, 'SubagentStop'):
            return []
        if what in ('UserPromptSubmit', ASKED):
            self.on = True
        if what in ('UserPromptSubmit', 'Stop'):
            self._background = bool(told.get('background_tasks'))
            self.on = self._background or what != 'Stop'
        self._seen, self._waited = '', False
        self._fresh = time.monotonic() + FRESH if what in (ASKED, WITHDRAWN) else 0.0
        self._next = self._after()
        if closed:
            return [_here(True, closed)]
        # With a question open this may be another part of it that goes on.
        return [_here(True)] if what == 'UserPromptSubmit' and not before and not self.open else []

    def _closes(self, told: dict[str, Any]) -> list[str]:
        """Keeps the list of questions, and answers which of them this event shows to be over."""
        what, part, id = (
            told.get('hook_event_name'),
            str(told.get('agent_id') or ''),
            str(told.get('ask', '')),
        )
        if what == ASKED:
            self._questions[id] = Question(part, str(told.get('tool_name')), told.get('tool_input') or {})
        elif what == ANSWERED and id in self._questions:  # the hub knows
            self._questions[id].answered = True
            if not told.get('allowed'):
                del self._questions[id]
        elif what == WITHDRAWN:
            return self._drop([id])
        elif what in RAN:
            return self._ran(part, told)
        elif what == 'SubagentStop':
            return self._drop([id for id, one in self._questions.items() if one.part == part])
        elif what == 'Stop':
            every = not told.get('background_tasks')
            return self._drop([id for id, one in self._questions.items() if every or not one.part])
        return []

    def _ran(self, part: str, told: dict[str, Any]) -> list[str]:
        """A tool ran. What it was given may have grown since it was asked for: an answer comes with it."""
        tool, given = told.get('tool_name'), (told.get('tool_input') or {}).items()
        same = [
            id
            for id, one in self._questions.items()
            if (one.part, one.tool) == (part, tool) and one.given.items() <= given
        ]
        if known := [id for id in same if self._questions[id].answered]:
            return self._drop(known[:1])
        return self._drop(same) if len(same) == 1 else []

    def _drop(self, ids: list[str]) -> list[str]:
        """Answers those that stood open."""
        gone = {id: self._questions.pop(id) for id in ids if id in self._questions}
        return [id for id, one in gone.items() if not one.answered]

    def _after(self) -> float:
        now = time.monotonic()
        soon = now < self._fresh or (self._waited and self._seen != 'waiting')
        return now if soon else now + LISTED[bool(self.open)]

    def look(self) -> list[str]:
        if not self.on or time.monotonic() < self._next:
            return []
        if seen := status(self._session):
            before, self._seen = self._seen, seen
            self._waited = self._waited or seen == 'waiting'
            if before != seen:
                self._since = time.monotonic()
            elif seen != 'waiting' and time.monotonic() - self._since >= STEADY:
                return self._settles()
        self._next = self._after()
        return []

    def _settles(self) -> list[str]:
        """The list says for a while that it does not wait. Idle: then nothing is open and nothing runs. Busy:
        one part of it may have been answered while another waits, which the list does not show."""
        self._next, open = self._after(), self.open
        if self._seen == 'idle' and not self._background:
            self.on = False
            return [_here(False, self._drop(open))]
        if self._waited and len(open) == 1 and not self._questions[open[0]].part:
            self._questions[open[0]].answered = True
            self._waited = False
            return [_here(True, open)]
        return []


def _here(at_work: bool, settled: list[str] | None = None) -> str:
    """`settled`: the questions that need no answer any more, by the hub's names for them."""
    return json.dumps({'type': HERE, 'at_work': at_work, 'settled': settled or []})


class Window:
    def __init__(self, name: str, notes: Path) -> None:
        self.name = name
        self.notes = notes
        self.events = Tail(notes / NOTED, from_end=True)
        self.talk: Tail | None = None
        self.place: Place | None = None
        self.turn = Turn()
        self.asked = Asked()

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
            for line in self.talk.lines():
                out += self.asked.read(line) or [kept for kept in [said(line)] if kept]
        here += self.turn.look()
        if not over:
            return [*out, *here]
        # A message that it did not read yet gets a turn of its own.
        own = self.asked.shows and self.asked.waits
        result = json.dumps({'type': 'result', 'origin': {'kind': 'task-notification'} if own else None})
        # Still on: somebody spoke to it again right after.
        return [*out, result, *here] if self.turn.on else [*out, *here, result]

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
                told = json.loads(line)
                window.asked.add(told['message']['content'], told['uuid'])
                window.say(told['message']['content'])
        window.close()  # no more messages will come: the work is over, the conversation is kept

    threading.Thread(target=listen, daemon=True).start()
    while window.there:
        until = time.monotonic() + THERE
        while time.monotonic() < until:
            for line in window.heard():
                print(line, flush=True)
            time.sleep(LOOK)
    for line in window.heard():
        print(line, flush=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1] == '--note':
        keep(sys.argv[2], json.load(sys.stdin))
    else:
        sys.exit(main(sys.argv[1:]))
