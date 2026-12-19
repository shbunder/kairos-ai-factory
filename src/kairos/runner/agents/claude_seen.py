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
from datetime import datetime
from pathlib import Path
from typing import Any

NOTED = 'events.jsonl'  # what the hooks note, in the session's notes
TRUST = 'Yes, I trust this folder'
PLACE = 'kairos-place'  # a line of our own: where the Claude app shows this session
TYPED = 'kairos-typed'  # and one: the words somebody typed to it there
HERE = 'kairos-here'  # and one: somebody spoke to it, answered it or stopped it there
CUT = 'kairos-cut'  # and one: its program before this one ended while it still had to answer such words
ASKED_BEFORE = 'pasted.json'  # in the session's notes: what was pasted into its window, the last of it
NOTHING = 'No response requested.'  # Claude Code puts this below words it was cut off from; Claude did not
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
PASTED = re.compile(
    r'<(?:\\?/)?pasted_content\b[^>]*>'
)  # Claude Code puts this around most of what is pasted
OURS = re.compile(
    r'(Kairos|You|Unknown|(Session|Member|Guest) ".*?") \| '
)  # what a lead is told: see spoken.py
# The input line, read from the window with its colours: what stands there dim is a hint of Claude Code.
HINT = re.compile(r'\x1b\[2m.*?(?:\x1b\[0m|$)')
COLOUR = re.compile(r'\x1b\[[\d;]*m')
ASIDE = 'C-s'  # puts a draft aside; Claude Code puts it back when the next words are sent
IS_ASIDE = 'draft stashed'  # shown while something is; there is room for one, and the key then brings it back
FOOTS = (  # the footer under the input line, in lower case: a mode or a hint shows there
    '? for shortcuts',
    'esc to interrupt',
    'mode on',
    'edits on',
    'permissions on',
    'for shell mode',
)
OVERLAYS = (  # what a menu, a history search or the transcript says on the screen, in lower case
    'esc to close', 'esc to cancel', 'esc to exit', 'enter to confirm', '←/→ to switch',
    'search prompts', 'showing detailed transcript',
)  # fmt: skip
PAUSE = 2.0  # seconds without a change: nobody is typing there now
PATIENT = 15.0  # seconds that a message waits at most for somebody who is typing
PASTED_KEPT = 100  # messages: more than can wait between two looks at the conversation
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


def said(line: str, began: float = 0) -> str | None:
    """A line of the conversation file that the runner wants: what Claude itself said or did. `late`: that was
    in the program before this one, which `began` later."""
    try:
        told = json.loads(line)
    except ValueError:
        return None
    if told.get('type') != 'assistant' or told.get('isSidechain') or _made_up(told):
        return None
    late = {'late': True} if began and not _since(told, began) else {}
    return json.dumps({'type': 'assistant', 'uuid': _mark(told), 'message': told.get('message'), **late})


def _made_up(told: dict[str, Any]) -> bool:
    return (told.get('message') or {}).get('model') == '<synthetic>' and text_of(told) == NOTHING


def _mark(told: dict[str, Any]) -> str:
    """What this line of the conversation file is known by, also for a next program. Words that wait until
    Claude is ready have no name there, only a time."""
    return str(told.get('uuid') or told.get('timestamp') or '')


def _since(told: dict[str, Any], moment: float) -> bool:
    with contextlib.suppress(ValueError, TypeError, KeyError):
        return datetime.fromisoformat(told['timestamp']).timestamp() >= moment
    return False


def _parsed(line: str) -> dict[str, Any]:
    with contextlib.suppress(ValueError):
        told = json.loads(line)
        return told if isinstance(told, dict) else {}
    return {}


class Talk:
    """What is new in the conversation file. `told`: the mark of the last line the hub has; '' when it has
    none. None: it has some, but does not know which, as from before it kept marks. Then only what came since
    `began`, when this program started, is new."""

    def __init__(self, file: Path, told: str | None, began: float) -> None:
        self._file = Tail(file)
        self._told = told
        self._began = began
        self._first = True

    def news(self) -> tuple[list[str], list[dict[str, Any]]]:
        """The new lines. And once, at the first look, all from before this program, also what was told."""
        lines = self._file.lines()
        if not self._first or not lines:
            return lines, []
        self._first = False
        every = [_parsed(line) for line in lines]
        before = [one for one in every if one and not _since(one, self._began)]
        if self._told == '':
            return lines, before
        marks = [_mark(one) for one in every]
        if self._told in marks:
            return lines[len(marks) - marks[::-1].index(self._told) :], before
        return [line for line, one in zip(lines, every, strict=True) if _since(one, self._began)], before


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


def box(screen: str) -> str | None:
    """What stands in the input line of this window: between the last two rules on it, '' when that line is
    empty. None when the window does not show its input line for certain: a question, a menu, the transcript
    or a history search. A permission question shows one rule and no input line; a menu or a search keeps the
    input line, so the words and the footer it shows are looked for too. Then nothing may be sent."""
    rows = [COLOUR.sub('', HINT.sub('', row)).strip() for row in screen.splitlines()]
    rules = [at for at, row in enumerate(rows) if row.startswith('───')]
    if len(rules) < 2:
        return None
    line = '\n'.join(rows[rules[-2] + 1 : rules[-1]])
    foot = ' '.join(rows[rules[-1] + 1 :]).lower()
    if not any(mark in foot for mark in FOOTS) or any(mark in screen.lower() for mark in OVERLAYS):
        return None
    if line.startswith('❯'):
        return line.removeprefix('❯').strip()
    if (
        line.startswith('!') and line[1:].strip()
    ):  # shell mode: what is typed there is put aside before a message
        return line
    return None  # shell mode with nothing typed would run a message as a command: it is not sent into


def read(id: str) -> str:
    """For the runner: Claude read this message. The same line as the hidden kind says it with."""
    return json.dumps({'type': 'user', 'isReplay': True, 'uuid': id})


class Asked:
    """What was typed into the window, until the conversation file shows that Claude read it."""

    def __init__(self, notes: Path | None = None, fresh: bool = False) -> None:
        """`notes`: where it keeps what was pasted, for the next program. `fresh`: nothing was before this."""
        self.waits: list[tuple[str, str]] = []  # the words, and their id
        self.shows = False  # this Claude Code keeps messages in a way we know
        self._file = notes / ASKED_BEFORE if notes else None
        kept = None
        if self._file and self._file.exists():
            with contextlib.suppress(ValueError):
                kept = json.loads(self._file.read_text())
        self._pasted: list[str] = kept or []
        self._earlier = [*self._pasted]  # by a program before this one
        self._knows = fresh or kept is not None  # all that was pasted lately

    def add(self, text: str, id: str) -> None:
        self.waits.append((plain(text), id))
        self._pasted = [*self._pasted, plain(text)][-PASTED_KEPT:]
        if self._file:  # before it is pasted, so that no next program takes it for somebody's words
            fresh = self._file.with_suffix('.new')
            fresh.write_text(json.dumps(self._pasted))
            fresh.replace(self._file)

    def read(self, line: str) -> list[str]:
        """Claude may take what was typed while it was at work as one message, in that order."""
        try:
            told = json.loads(line)
        except ValueError:
            return []
        if told.get('isSidechain') or told.get('type') not in ('user', 'attachment'):
            return []
        waits = [*self.waits]
        there = plain(text_of(told))
        found = waits[_run(there, [text for text, _ in waits])]
        typed = '' if found else self.typed(told)
        if not found and _person(told):  # ours may stand in one line with what somebody typed
            inside = _apart(there, [text for text, _ in waits])[1]
            found = [waits[at] for at in inside]
        self.waits = [one for one in self.waits if one not in found]
        self.shows = self.shows or bool(found)
        out = [read(id) for _, id in found]
        return [*out, json.dumps({'type': TYPED, 'uuid': _mark(told), 'text': typed})] if typed else out

    def typed(self, told: dict[str, Any]) -> str:
        """Words that did not come from us: a person typed them, in the app or in this window. What may
        be ours is left out: it stands on the page already."""
        if not _person(told):
            return ''
        text = text_of(told)
        if _run(plain(text), self._pasted) != slice(0):
            return ''
        # They came in at the same moment, and Claude got them as one message. Of what this program pasted,
        # only what was not read yet can be in it: somebody may also quote what it was told.
        text = _apart(text, [*(one for one, _ in self.waits), *self._earlier])[0]
        there = plain(text)
        # It begins as ours do. Somebody may type that too, but what is pasted is mostly marked as such.
        like = OURS.match(there) and (not self._knows or PASTED.search(text))
        if like or any(one in there for one, _ in self.waits):
            return ''
        return PASTED.sub('', text).strip()

    def left(self, before: list[dict[str, Any]], noted: list[dict[str, Any]]) -> list[str]:
        """What somebody typed and the program before this one never answered, as lines for the runner. Words
        that waited until Claude was ready are gone with that program, so Claude has to be told them. So are
        those that a hook `noted`, and that Claude had no time to write in its conversation."""
        waits: list[dict[str, Any]] = []
        cut = False
        for told in (one for one in before if not one.get('isSidechain')):
            if told.get('type') == 'queue-operation':
                waits = _queue(waits, told)
            elif told.get('subtype') == 'bridge_status':  # a program that starts: it has none waiting
                waits = []
            elif told.get('type') in ('user', 'attachment') and self.typed(told):
                cut = True
            elif _answered(told):
                cut = False
        ids = {one.get('promptId') for one in before}
        texts = {plain(text_of(one)) for one in before} | {plain(str(one.get('content'))) for one in waits}
        for told in noted:
            if told.get('prompt_id') not in ids and plain(str(told.get('prompt') or '')) not in texts:
                waits.append({'uuid': told.get('prompt_id'), 'content': told.get('prompt')})
        out = []
        for one in waits:
            said = {'origin': {'kind': 'human'}, 'message': {'content': str(one.get('content') or '')}}
            # What other programs and sessions tell it is in a mark of their own.
            if (text := self.typed(said)) and not text.startswith('<'):
                out.append(json.dumps({'type': TYPED, 'uuid': _mark(one), 'text': text, 'unread': True}))
        return [*out, json.dumps({'type': CUT})] if cut else out


def _person(told: dict[str, Any]) -> bool:
    """It came in as a person's: typed, or pasted by us."""
    origin = told.get('origin') or (told.get('attachment') or {}).get('origin')
    return isinstance(origin, dict) and origin.get('kind') == 'human' and not told.get('isMeta')


def _apart(text: str, ours: list[str]) -> tuple[str, list[int]]:
    """These words without our own in them, and which of ours those were. Only what begins as a lead is told:
    nobody types that by chance."""
    there, found = plain(text), []
    for at in sorted(range(len(ours)), key=lambda at: -len(ours[at])):  # one may be the beginning of another
        if not OURS.match(ours[at]) or ours[at] not in there:
            continue
        words = r'\s+'.join(map(re.escape, ours[at].split()))
        text = re.sub(words, '\n', PASTED.sub(' ', text), count=1)
        there = plain(text)
        found.append(at)
    return (text.strip() if found else text), sorted(found)


def _run(there: str, texts: list[str]) -> slice:
    """Which of these texts, one after the other, these words are. An empty slice when they are not."""
    for first in range(len(texts)):
        rest = there
        for last in range(first, len(texts)):
            if rest == texts[last]:
                return slice(first, last + 1)
            if not rest.startswith(f'{texts[last]} '):
                break
            rest = rest[len(texts[last]) + 1 :]
    return slice(0)


def _queue(waits: list[dict[str, Any]], told: dict[str, Any]) -> list[dict[str, Any]]:
    """What waits until Claude is ready, after this."""
    if told.get('operation') == 'enqueue':
        return [*waits, told]
    if told.get('operation') == 'dequeue':
        return waits[1:]
    taken = next((one for one in waits if one.get('content') == told.get('content')), None)
    return [one for one in waits if one is not taken]


def _answered(told: dict[str, Any]) -> bool:
    """The end of a turn, or somebody stopped it."""
    if told.get('type') == 'user':
        return text_of(told).startswith('[Request interrupted by user')
    if told.get('type') != 'assistant' or _made_up(told):
        return False
    return bool(text_of(told)) and (told.get('message') or {}).get('stop_reason') not in (None, 'tool_use')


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
    def __init__(self, name: str, notes: Path, told: str | None = None) -> None:
        """`told`: how far the hub was told of this conversation, see `Talk`."""
        self.name = name
        self.notes = notes
        self.told = told
        self.began = time.time()
        self.events = Tail(notes / NOTED, from_end=True)
        # What was typed to the program before this one, as the hooks noted it.
        self._noted: list[dict[str, Any]] = []
        for one in map(_parsed, Tail(notes / NOTED).lines()):
            if one.get('hook_event_name') == 'SessionStart':
                self._noted = []
            elif one.get('hook_event_name') == 'UserPromptSubmit':
                self._noted.append(one)
        self.talk: Talk | None = None
        self.place: Place | None = None
        self.turn = Turn()
        self.asked = Asked(notes, fresh=told == '')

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
        """Nothing is sent while the window does not show its input line: a question, a menu or a search
        waits to be answered, and the message comes after. Somebody may be typing there. What they typed is
        put aside for a moment, and all of it goes in one command, so no key of theirs comes in between."""
        there = f'={self.name}:'
        tmux('load-buffer', '-b', self.name, '-', text=text)
        aside = () if self._wait_to_send() else ('send-keys', '-t', there, ASIDE, ';')
        paste = ('paste-buffer', '-p', '-d', '-b', self.name, '-t', there, ';')
        tmux(*aside, *paste, 'send-keys', '-t', there, 'Enter')
        time.sleep(LOOK)  # their words are back before a next message looks for them

    def _wait_to_send(self) -> bool:
        """Waits until the input line shows, and nothing is typed in it for a moment, or somebody has typed
        for PATIENT seconds. Waits without an end while no input line shows, and a window that is gone raises.
        Answers whether a draft was put aside there already."""
        began = since = time.monotonic()
        before = None
        while True:
            screen = tmux('capture-pane', '-p', '-e', '-t', f'={self.name}:')
            words, now = box(screen), time.monotonic()
            if words is None:  # not for certain the input line: whatever is shown is answered first
                began = since = now
                before = None
            else:
                if words != before:
                    before, since = words, now
                if not words or now - since >= PAUSE or now - began >= PATIENT:
                    return IS_ASIDE in COLOUR.sub('', screen)
            time.sleep(LOOK)

    def heard(self) -> list[str]:
        """New lines for the runner. A turn's end comes after everything said in it."""
        out, here, over = [], [], False
        for line in self.events.lines():
            with contextlib.suppress(ValueError):
                event = json.loads(line)
                if self.talk is None and event.get('transcript_path'):
                    self.talk = Talk(Path(event['transcript_path']), self.told, self.began)
                    self.place = Place(Path(event['transcript_path']))
                here += self.turn.event(event)
                # With something still running in the background, Claude goes on by itself afterwards.
                over = over or (event.get('hook_event_name') == 'Stop' and not event.get('background_tasks'))
        if over:
            time.sleep(LOOK)  # the last words reach the file a moment after the hook
        if self.place:
            out += self.place.news()
        if self.talk:
            lines, before = self.talk.news()
            noted = self._noted if before else []
            for line in lines:
                out += self.asked.read(line) or [kept for kept in [said(line, self.began)] if kept]
            out += self.asked.left(before, noted)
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
    window = Window(name, Path(notes), arguments[3] if len(arguments) > 3 else None)
    over = threading.Event()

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

    # From now on it first tells what was still said.
    signal.signal(signal.SIGTERM, lambda *_: over.set())
    threading.Thread(target=listen, daemon=True).start()
    while not over.is_set() and window.there:
        until = time.monotonic() + THERE
        while time.monotonic() < until and not over.is_set():
            for line in window.heard():
                print(line, flush=True)
            over.wait(LOOK)
    window.close()
    for line in window.heard():
        print(line, flush=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1] == '--note':
        keep(sys.argv[2], json.load(sys.stdin))
    else:
        sys.exit(main(sys.argv[1:]))
