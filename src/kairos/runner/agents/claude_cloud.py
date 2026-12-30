"""Claude Code in Claude's own cloud: it counts on the plan of the person at this machine, and works in a
computer of Anthropic's, on the ticket's branch in the repository.

What is different there: it has none of the factory's tools, since no key of the hub goes along, so it cannot
move its ticket or ask a question; it cannot ask for permission, so only the modes in MODES run; Stop is a
request and the session hears it at its next step; when Kairos cannot tell whether it still works (nothing new
for SILENT seconds, or SILENT_STOPPED once told to stop, a read that fails, a start cut off) it waits for the
owner and keeps its ticket; a commit that has a `.claude/settings*.json` (SETTINGS) and not exactly the files
of the project's branch on the server fails at its start, before anything is pushed (`why_not_there`); and a
ticket whose words are longer than ARGUMENT bytes fails at its start, since they are one command argument. A
job of the schedule works on the main branch as the server has it: nothing is pushed for it or fetched after
it, it is told to push nothing, and its last message holds its findings (`findings_of`) where that of a ticket
holds its result (`result_of`). The guide's section on it is docs/how-it-works.md, *Where work runs*.

A small program stands here for each such session. It starts the session and sends it words with
`claude --cloud`, reads what was said from a copy that `claude --teleport` makes, and fetches the branch
when a turn is over. No key of the hub goes along, so the session has none of the factory's tools.

The session there lives on when this program ends. So what is known of it stands in cloud.json before
anything is done, and the hub hears whether it may still be at work, or that this cannot be known.
"""

import contextlib
import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import TracebackType
from typing import Any, ClassVar, Self

from kairos.errors import Refused
from kairos.runner.agents import Heard, Order
from kairos.runner.agents.claude_code import ClaudeCode, machine_model
from kairos.runner.agents.claude_window import PLACE, plain, read, said, script, text_of, tmux, trust_step
from kairos.runner.workspace import failure_said, git_env, git_words, submodules_in
from kairos.store import Row

MODES = ('auto', 'acceptEdits', 'plan')  # the cloud has no way to ask the owner
NOTE = 'kairos-note'  # a line of our own: what this program itself did or saw
COPIED = 'This session is being continued from another machine.'
INTERRUPTED = '[Request interrupted'  # how Claude Code writes down that a person did
STAND = 'kairos-stand'  # and one: whether work may go on there, and whether that can be known
RESULT = 'kairos-result'  # and one: the result or the findings its last message holds, or why it holds none
PROBLEMS = (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError)
SILENT = 7200.0  # nothing new for this long: nobody knows whether it still works
SILENT_STOPPED = 600.0  # the same, once it was told to stop
UNSEEN = 3  # looks that failed, one after the other, before the owner hears of it
ARGUMENT = 120_000  # bytes: the start is one command, and Linux takes one argument of up to 128 KiB (KAI-94)
SETTINGS = re.compile(r'\.claude/settings[^/]*\.json')  # what Claude Code reads from a repository (KAI-213)
DEVICE = 'After two such starts it goes to a device, where no hook of the project runs.'
SHOWN = 5  # files that differ, named on the ticket
TRIES = 5  # for words to a session that is not at work
KEYS = ('KAIROS_KEY', 'KAIROS_ADDRESS', 'KAIROS_HEADERS')
STOP = (
    'Stop now. End what is running, commit nothing more and push nothing more.'
    ' Say in one sentence how far you were.'
)
STOP_JOB = (
    'Stop now. End what is running and look at nothing more. Say in one sentence how far you were, and end'
    ' that message with the findings you have shown, in the form you were given.'
)
TOLD_TO_STOP = 'The session in the cloud was told to stop. Nothing can force it: see {address}'
TOLD = (
    "You run in Claude's cloud, not on a machine of the factory, so you do not have the `kairos` tools that"
    ' the text above may name. What there is to know of your ticket stands below. Where a step needs those'
    ' tools, do the rest, and say in your last message what should be done with them: a question for the'
    ' owner, a finding, the state the ticket should go to.\n\n'
    'Work on the branch {branch}. Begin with `git fetch origin {branch} && git checkout -B {branch}'
    ' origin/{branch}`, commit there and push to {branch} on origin. Push nothing else, also when another'
    ' branch was made for you. Open no pull request, follow none, and plan no later check: your work is over'
    ' when you have pushed and said your last words. That goes before any other rule about pull requests.\n\n'
    'End your last message with your result, on lines of their own: `Result: success` or `Result: failed`,'
    ' then `Summary:` and one sentence, then `Report:` and what was done and how it was shown. Kairos reads'
    ' only that form; a message without it is a result of could not run.'
)
FORM = (
    'Findings: 1\n'
    'Finding: the title, on this one line\n'
    'Type: finding\n'
    'Text: what is wrong, where, the steps that show it and what they printed, on as many lines as it needs\n'
    'Done when: how somebody can see that it is repaired'
)
TOLD_JOB = (
    "You run in Claude's cloud, not on a machine of the factory, so you do not have the `kairos` tools that"
    ' the text above may name. What there is to know stands below. You cannot add a finding, search or'
    ' comment: what you would add goes at the end of your last message, and Kairos adds it from there.\n\n'
    'You are on the newest {branch}. Commit nothing, push nothing, make no branch and open no pull request,'
    ' also when a branch was made for you, and plan no later check. That goes before any other rule about'
    ' branches and pull requests.\n\n'
    'End your last message with your findings, in exactly this form, each name at the start of a line, with'
    ' no other signs around it and nothing after it:\n\n'
    f'{FORM}\n\n'
    'The number is how many findings follow, and each begins with its own `Finding:` line. `Type:` is'
    ' `finding`, or `bug` for something that goes wrong for a user. When you found nothing, the last line is'
    ' `Findings: 0`. Kairos reads only that form: of a message without it nothing is added.'
)
NO_FINDINGS = (
    'its last message does not end with its findings in the form: a line `Findings:` with their number, then'
    ' for each `Finding:`, `Type:`, `Text:` and `Done when:`.'
)
TWO_COUNTS = 'its last message holds findings in the form and then says `Findings: 0`.'
NO_FORM = (
    'its last message holds no result in the form: a line `Result: success` or `Result: failed`, then'
    ' `Summary:` with one sentence, then `Report:`.'
)
NO_SUMMARY = 'its result has no `Summary:` line with a sentence in it.'
RESULT_LINE = re.compile(r'Result: (success|failed)\s*')
FINDINGS_LINE = re.compile(r'Findings: (\d+)\s*')
FINDING = re.compile(
    r'Finding:(?P<title>[^\n]*)\n\s*Type:(?P<type>[^\n]*)\n\s*Text:(?P<body>.*)\nDone when:(?P<done_when>.*)',
    re.DOTALL,
)


class ClaudeCloud(ClaudeCode):
    id = 'claude-cloud'
    far = True
    place = "Claude's cloud"
    # What a session there has, as seen in one (docs/another-agent.md, "What Claude's cloud has"). A ticket
    # whose needs are all here may go there; one with another need runs on a machine that has it.
    has = ('linux', 'node', 'uv', 'browser')
    # Whether a start with `--cloud` hands `--effort` on is not documented (2.1.354), and a start would not
    # say so. So none is offered or given here, and the page says that.
    offers: ClassVar[Row] = {**ClaudeCode.offers, 'efforts': []}
    look = 45.0  # seconds between two looks at a session that is at work

    def there(self) -> bool:
        return super().there() and shutil.which('tmux') is not None

    def command(self, order: Order) -> list[str]:
        if order.lead:
            raise Refused("The orchestrator needs the factory's tools, and the cloud does not have them.")
        if order.permission_mode not in MODES:
            raise Refused(
                f'In the cloud a session cannot ask you. Its permission mode is {" or ".join(MODES)}.'
            )
        if order.role_text:  # else it is only followed, and nothing starts
            told = {
                'role': order.role_text,
                'mode': order.permission_mode,
                'model': order.model or machine_model(order.environment),
                'base': order.main_ref.removeprefix('origin/'),
            }
            if order.scheduled:  # the branch it reads: that of the project
                told['job'] = told['base']
            (order.notes / 'order.json').write_text(json.dumps({**told, 'first': order.first}))
        place = [str(order.folder), str(order.notes), str(self.look)]
        return [sys.executable, '-I', '-m', __name__, *place]

    def environment(self, order: Order) -> dict[str, str]:
        return {k: v for k, v in order.environment.items() if k not in KEYS}

    def beside(self, order: Order) -> Callable[[], list[str]]:
        return list  # the cloud cannot ask

    def read(self, line: str) -> Heard:
        with contextlib.suppress(ValueError):
            told = json.loads(line)
            if told.get('type') == NOTE:
                return Heard(lines=[{'kind': told['kind'], 'text': told['text']}])
            if told.get('type') == STAND:
                return Heard(away=told['away'], doubt=told['doubt'], ended=told['ended'])
            if told.get('type') == RESULT:
                return Heard(result={key: value for key, value in told.items() if key != 'type'})
            if told.get('type') == 'result':
                return replace(super().read(line), cut=bool(told.get('cut')))
        return super().read(line)

    def away(self, order: Order) -> bool:
        return Cloud(order.folder, order.notes, {}).away

    def farewell(self, owner: bool) -> str:
        return json.dumps({'stop': True, 'owner': owner})

    def state(self, environment: dict[str, str]) -> Row:
        return {}  # the sign-in and the plan are those of Claude Code on this machine

    def connect(self, address: str, key: str) -> None:
        """Nothing: the sessions a person opens on this machine are Claude Code's own."""

    def others(self, environment: dict[str, str]) -> list[Row]:
        return []


def turn(lines: list[str], sent: list[str]) -> tuple[list[Row], bool]:
    """What a copy of the conversation holds, and whether the turn is over: everything that was `sent` is
    there, and after it Claude said something that ends a turn."""
    entries: list[Row] = []
    for line in lines:
        with contextlib.suppress(ValueError):
            entries.append(json.loads(line))
    cut = [i for i, one in enumerate(entries) if one.get('isMeta') and text_of(one).startswith(COPIED)]
    entries = [one for one in entries[: cut[-1] if cut else None] if not _made_up(one)]
    entries = [one for one in entries if not one.get('isSidechain')]
    last = plain(sent[-1])
    places = [i for i, one in enumerate(entries) if plain(text_of(one)) == last]
    if len(places) < sum(plain(text) == last for text in sent):
        return entries, False
    over = False
    for one in entries[places[-1] + 1 :]:
        if one.get('type') == 'assistant':
            over = bool(text_of(one)) and one['message'].get('stop_reason') not in (None, 'tool_use')
        elif one.get('type') == 'user' or text_of(one):
            over = text_of(one).startswith(INTERRUPTED)
    return entries, over


def cut_off(entries: list[Row]) -> bool:
    """Whether a turn that is over did not end by Claude's own words: Claude Code says there that it could not
    go on, as at a limit of the plan, or a person interrupted it in Claude's own app."""
    said = [one for one in entries if one.get('type') in ('assistant', 'user') or text_of(one)]
    return bool(said) and (
        bool(said[-1].get('isApiErrorMessage')) or text_of(said[-1]).startswith(INTERRUPTED)
    )


def result_of(text: str, commit: str) -> Row:
    """The result a last message holds, in the form TOLD asks for, with the commit it is about. Else what is
    missing, for `could not run`. The last `Result:` line is the one that counts."""
    lines = text.splitlines()
    marks = [(i, found.group(1)) for i, line in enumerate(lines) if (found := RESULT_LINE.fullmatch(line))]
    if not marks:
        return {'missing': NO_FORM}
    after = lines[marks[-1][0] + 1 :]
    summary = next((line[len('Summary:') :].strip() for line in after if line.startswith('Summary:')), '')
    if not summary:
        return {'missing': NO_SUMMARY}
    report = ''
    for at, line in enumerate(after):
        if line.startswith('Report:'):
            report = '\n'.join([line[len('Report:') :].strip(), *after[at + 1 :]]).strip()
            break
    return {'outcome': marks[-1][1], 'summary': summary, 'report': report, 'commit': commit}


def findings_of(text: str) -> Row:
    """The findings a last message ends with, in the form TOLD_JOB asks for. Else what is missing. All or
    none: a message that is not whole says nothing sure of any of them. The text of a finding may quote a
    line that looks like the first, so the last one from which the rest reads whole is the one that counts.
    `Findings: 0` below whole findings says two things at once, so that message is not whole either."""
    none = False
    lines = text.rstrip().splitlines()
    for at in reversed(range(len(lines))):
        if (mark := FINDINGS_LINE.fullmatch(lines[at])) is None:
            continue
        parts: list[list[str]] = []
        for line in '\n'.join(lines[at + 1 :]).strip().splitlines():
            if line.startswith('Finding:') or not parts:
                parts.append([])
            parts[-1].append(line)
        found = [one for part in parts if (one := _finding('\n'.join(part)))]
        if len(found) == len(parts) == int(mark[1]):
            if found:
                return {'missing': TWO_COUNTS} if none else {'findings': found}
            none = True
    return {'findings': []} if none else {'missing': NO_FINDINGS}


def _finding(part: str) -> Row | None:
    if (read := FINDING.fullmatch(part)) is None:
        return None
    one = {name: value.strip() for name, value in read.groupdict().items()}
    return one if all(one.values()) and one['type'] in ('finding', 'bug') else None


def _made_up(one: Row) -> bool:
    """A copy taken in the middle of a turn closes it with words Claude never said."""
    return (one.get('message') or {}).get('model') == '<synthetic>' and not one.get('isApiErrorMessage')


class Shown:
    """A window that is there already."""

    def __init__(self, name: str) -> None:
        self.name = name

    def close(self) -> None:
        with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):
            tmux('kill-session', '-t', f'={self.name}')

    def text(self) -> str:
        return tmux('capture-pane', '-p', '-J', '-S', '-300', '-t', f'={self.name}:')

    def until(self, sign: str, wait: float) -> str:
        """The screen once it shows `sign`. When the program left before that, its last words are why."""
        end = time.monotonic() + wait
        while True:
            screen = self.text()
            if key := trust_step(screen):
                tmux('send-keys', '-t', f'={self.name}:', key)
            elif re.search(sign, screen):
                return screen
            elif 'kairos-left' in screen or time.monotonic() > end:
                raise RuntimeError(f'Claude Code in the cloud: {screen.strip()[-800:]}')
            time.sleep(0.3)

    def type(self, text: str) -> None:
        tmux('send-keys', '-t', f'={self.name}:', '-l', text)
        time.sleep(0.7)  # its list of commands comes up first
        tmux('send-keys', '-t', f'={self.name}:', 'Enter')


class Screen(Shown):
    """A window in which Claude Code runs as the ordinary program: `--cloud` and `--teleport` need one."""

    def __init__(self, name: str, folder: Path, notes: Path, env: dict[str, str], command: list[str]) -> None:
        super().__init__(name)
        self.last = notes / f'{name}.txt'  # what it showed when its program had left
        self.start = notes / f'{name}.sh'  # holds the values until the window has read them; see open()
        # tmux hands down what it was started with, which may hold another session's key. The window stays a
        # moment after the end, so that its last words can be read.
        whole = f'unset {" ".join(KEYS)}; {shlex.join(command)}; echo "kairos-left $?"; {self._keep()}'
        self._script = script(env, ['sh', '-c', whole])
        self._open = ('-d', '-s', name, '-x', '200', '-y', '50', '-c', str(folder), 'sh', str(self.start))
        self._given = env  # what the tmux server is started with, if none is there yet

    def _keep(self) -> str:
        """Whoever opened this window may be gone when its program leaves."""
        file = shlex.quote(str(self.last))
        look = f'tmux capture-pane -p -J -S -300 -t {shlex.quote(f"={self.name}:")} > {file}.new'
        shown = f'{look}; grep -q "kairos-left" {file}.new && break; sleep 0.2'
        return f'for _ in 1 2 3 4 5 6 7 8 9; do {shown}; done; mv {file}.new {file}; exec sleep 60'

    def open(self) -> None:
        self.close()
        self.last.unlink(missing_ok=True)
        # Written each time the window is opened, and removed by the script once it has read the values.
        self.start.unlink(missing_ok=True)
        self.start.touch(mode=0o700)
        self.start.write_text(self._script)
        tmux('new-session', *self._open, env=self._given)

    def __enter__(self) -> Self:
        self.open()
        return self

    def __exit__(self, *_: type[BaseException] | BaseException | TracebackType | None) -> None:
        self.close()


NO_SETTINGS = [
    '--setting-sources',
    '',
]  # no settings of the session's folder: its .claude can hold hooks, and they would run here


class Cloud:
    """One session there. What must outlive this program stands in cloud.json, in the session's notes."""

    def __init__(self, folder: Path, notes: Path, env: dict[str, str]) -> None:
        self.folder, self.notes, self.env = folder, notes, env
        self._kept = notes / 'cloud.json'
        kept = json.loads(self._kept.read_text()) if self._kept.exists() else {}
        self.id: str = kept.get('id', '')
        self.name: str = kept.get('name', '')
        self.sent: list[str] = kept.get('sent', [])
        self.told: list[str] = kept.get('told', [])  # what the hub heard already
        self.more: list[str] = kept.get('more', [])  # said to it before it began
        self.unsent: list[str] = kept.get('unsent', [])
        self.starting: bool = kept.get('starting', False)  # begun, and what came of it is not known
        self.working: bool = kept.get('working', False)  # its turn was not seen to be over
        self.stopping: bool = kept.get('stopping', False)  # somebody asked it to stop
        self.doubt: str = kept.get('doubt', '')  # why nobody knows now whether it works
        # By the words as they arrive there: the ids of the messages in them, for each time they are sent.
        self.ids: dict[str, list[list[str]]] = kept.get('ids', {})
        self.cut = False  # the turn that was seen to be over was cut off. Not kept: each look tells it again

    @property
    def away(self) -> bool:
        return self.starting or self.working

    @property
    def address(self) -> str:
        return f'https://claude.ai/code/{self.id}'.rstrip('/')

    @property
    def job(self) -> str:
        """For a session on a schedule, the branch it reads; '' for one on a ticket."""
        file = self.notes / 'order.json'
        return json.loads(file.read_text()).get('job', '') if file.exists() else ''

    def keep(self) -> None:
        names = ('id', 'name', 'sent', 'told', 'more', 'unsent', 'starting', 'working', 'stopping', 'doubt')
        names = (*names, 'ids')
        kept = {name: getattr(self, name) for name in names}
        fresh = self._kept.with_suffix('.new')
        fresh.write_text(json.dumps(kept))
        fresh.replace(self._kept)

    def git(self, *words: str) -> str:
        """What git prints in the session's folder, through the runner's own git folder for it: never the
        `.git` the session can write and point anywhere."""
        try:
            start = git_words(self.folder)
        except (
            Refused
        ) as no:  # the folder is not one the runner keeps: a problem of this session, as git's are
            raise RuntimeError(no.said) from None
        return _git_in(start, self.folder, words)

    def _has_submodules(self) -> bool:
        try:
            return submodules_in(self.folder)
        except Refused as no:
            raise RuntimeError(no.said) from None

    def prepare(self, text: str) -> list[str]:
        """The command that starts it. The cloud copies the branch from the repository's server, so first
        all of it goes there. The session cannot look up its ticket: what it was asked first goes along,
        also when an earlier start was refused."""
        order = json.loads((self.notes / 'order.json').read_text())
        if not order['first']:
            raise RuntimeError('What this session was asked is not known here any more. Start a new one.')
        if text != order['first'] and text not in self.more:
            self.more.append(text)
            self.keep()
        if self.job:  # its folder is on no branch, and the cloud begins on the one its folder is on
            self.git('checkout', '--quiet', '-B', self.job)
        branch = self.git('branch', '--show-current')
        if self._has_submodules() or self.git('status', '--porcelain', '--ignore-submodules=all'):
            raise RuntimeError(
                f'{self.folder} has changes that are in no commit. The cloud would not see them.'
            )
        told = (TOLD_JOB if self.job else TOLD).format(branch=branch)
        prompt = '\n\n'.join([order['role'], told, order['first'], *self.more])
        command = ['claude', '--cloud', prompt, '--permission-mode', order['mode'], *NO_SETTINGS]
        command += ['--model', order['model']] if order['model'] else []
        # Before anything goes to the server: a start that cannot happen leaves the branch as it was.
        if len(shlex.join(command).encode()) > ARGUMENT:
            raise RuntimeError(
                f'This ticket is too long for the cloud: its words are {len(prompt)} characters, and the'
                ' cloud takes a shorter start. Shorten the ticket, or give the role another coding agent.'
            )
        if not self.job:  # what a job reads is on the server already
            self.fetch(branch)
        # Looked at after the fetch: what it brought goes there too.
        if why := why_not_there(self.git, order.get('base') or self.job or 'main'):
            raise RuntimeError(why)
        if not self.job:
            self.git('push', '--quiet', '--set-upstream', 'origin', f'HEAD:refs/heads/{branch}')
        self.sent = [prompt]
        self.ids = {plain(prompt): [[id for times in self.ids.values() for ids in times for id in ids]]}
        return command

    def start(self, command: list[str]) -> None:
        """Its window is not closed here: what was begun goes on in it, also when this program ends."""
        self.starting = True
        self.keep()
        try:
            Screen(f'{self.window}-start', self.folder, self.notes, self.env, command).open()
        except RuntimeError:  # there is no window, so nothing began
            self.starting = False
            self.keep()
            raise

    def settle(self, wait: float) -> None:
        """What came of a start, also of one an earlier program made. `starting` stays when that cannot be
        told: it may have begun."""
        seen = self._seen_of_start(wait)
        left = re.search(r'kairos-left (\d+)', seen)
        if found := re.findall(r'claude\.ai/code/(session_\w+)', seen):
            self.id, self.working, self.more = found[-1], True, []
            self.name = next(iter(re.findall(r'Created cloud session: (.+)', seen)), '').strip()
        elif left is None or not 0 < int(left[1]) < 128:  # only then it said itself that nothing began
            return
        self.starting = False
        self.keep()
        self.forget_start()
        if not self.id:
            raise RuntimeError(f'Claude Code in the cloud: {seen.strip()[-800:]}')

    def _seen_of_start(self, wait: float) -> str:
        file = self.notes / f'{self.window}-start.txt'
        if not file.exists():
            with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):
                return Shown(f'{self.window}-start').until('kairos-left', wait)
            with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):
                return Shown(f'{self.window}-start').text()
        return file.read_text() if file.exists() else ''

    def forget_start(self) -> None:
        Shown(f'{self.window}-start').close()

    @property
    def window(self) -> str:
        return f'kairos-{self.notes.name[:8]}'

    def send(self) -> None:
        """The first of the words that wait."""
        text = self.unsent[0]
        done = subprocess.run(
            ['claude', '-p', '--cloud', self.id, '--output-format', 'json', *NO_SETTINGS],
            input=text, capture_output=True, text=True, timeout=60, cwd=self.folder, env=self.env,
        )  # fmt: skip
        if done.returncode:
            raise RuntimeError(f'Claude Code in the cloud: {(done.stderr or done.stdout).strip()[-600:]}')
        self.sent.append(self.unsent.pop(0))
        self.keep()

    def copy(self) -> list[str]:
        """The conversation as it stands. Made in an empty folder: a copy may switch the branch it is in."""
        empty = self.notes / 'look'
        if not (empty / '.git').exists():
            empty.mkdir(exist_ok=True)
            _git_in(_own_copy(empty), empty, ('init', '--quiet'))
            address = self.git('remote', 'get-url', 'origin')
            _git_in(_own_copy(empty), empty, ('remote', 'add', 'origin', address))
        command = ['claude', '--teleport', self.id, '--permission-mode', 'plan']
        command += ['--setting-sources', 'project', '--strict-mcp-config']
        with Screen(f'{self.window}-look', empty, self.notes, self.env, command) as screen:
            screen.until('plan mode on', 60)
            # It writes the copy down only once something was asked of it. This asks nothing of a model.
            screen.type(f'/export {self.notes / "talk.txt"}')
            screen.until('Conversation exported', 20)
            screen.type('/exit')
            seen = screen.until('kairos-left', 20)
        copy = re.findall(r'--resume ([0-9a-f-]{36})', seen)[-1:]
        files = [f for id in copy for f in (Path.home() / '.claude' / 'projects').glob(f'*/{id}.jsonl')]
        if not files:
            raise RuntimeError('Claude Code kept no copy of the conversation in the cloud.')
        lines = files[0].read_text().splitlines()
        for ours in (files[0], self.notes / 'talk.txt'):
            ours.unlink(missing_ok=True)
        return lines

    def news(self) -> tuple[list[str], bool, str]:
        """What was said since the last look, as lines for the runner, whether the turn is over, and what its
        last message says (when it is over)."""
        copy = self.copy()
        entries, over = turn(copy, self.sent)
        # Words that seemed not to arrive may have arrived after all.
        there = [plain(text_of(one)) for one in entries]
        while self.unsent and there.count(plain(self.unsent[0])) > sum(
            plain(text) == plain(self.unsent[0]) for text in self.sent
        ):
            self.sent.append(self.unsent.pop(0))
            over = turn(copy, self.sent)[1]
        self.cut = over and cut_off(entries)
        new = [one for one in entries if one.get('uuid') and one['uuid'] not in self.told]
        self.told += [one['uuid'] for one in new]
        seen: Counter[str] = Counter()
        lines = []
        for one in entries:
            words, fresh = plain(text_of(one)), any(one is other for other in new)
            ids = [] if one.get('type') == 'assistant' else self.ids.get(words, [])[seen[words] :][:1]
            seen[words] += bool(ids)
            if fresh:
                lines += [read(id) for id in (ids[0] if ids else [])]
                lines += [line for line in [said(json.dumps(one))] if line]
        texts = [text_of(one) for one in entries if one.get('type') == 'assistant' and text_of(one)]
        return lines, over, texts[-1] if over and texts else ''

    def fetch(self, branch: str) -> None:
        """What the server has of this branch comes into the folder here."""
        self.git('fetch', '--quiet', 'origin')
        if self.git('for-each-ref', f'refs/remotes/origin/{branch}'):
            self.git('merge', '--quiet', '--ff-only', f'refs/remotes/origin/{branch}')

    def result(self, final: str) -> Row:
        """What the last message of a turn holds, with the commit the branch has here now, as fetched."""
        if self.job:
            return findings_of(final)
        try:
            commit = self.git('rev-parse', 'HEAD')
        except PROBLEMS:
            commit = ''
        return result_of(final, commit)

    def arrived(self) -> str:
        try:
            branch, before = self.git('branch', '--show-current'), self.git('rev-parse', 'HEAD')
            self.fetch(branch)
            after = self.git('rev-parse', 'HEAD')
            if after == before:
                return note('tool', f'Nothing new was pushed to {branch}.')
            count = self.git('rev-list', '--count', f'{before}..{after}')
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as problem:
            return note('trouble', f'The branch could not be brought here: {problem}')
        return note('tool', f'The branch {branch} arrived, at {after[:7]}. New commits: {count}.')


def why_not_there(git: Callable[..., str], base: str) -> str:
    """Why this commit may not go to the cloud, in words for the ticket; '' when it may. The cloud loads the
    Claude settings a commit has and runs the commands they name as hooks, and the start cannot stop that. So
    a commit with such settings goes there only when it has exactly the files of the project's branch on the
    server now: then every file a hook can use was accepted there, and none needs to be read (KAI-409)."""
    if not any(
        SETTINGS.fullmatch(path)
        for path in git('ls-tree', '-r', '--name-only', 'HEAD', '--', '.claude').splitlines()
    ):
        return ''
    why = (
        "This branch has Claude settings of its own under .claude, and Claude's cloud runs the commands they"
        f' name as hooks. So it goes there only when its files are exactly those of {base} on the server now'
    )
    try:
        # The server's own word on where its branch is: no ref here, that a session may have moved, is read.
        tip = git('ls-remote', '--heads', 'origin', f'refs/heads/{base}').split('\t')[0]
        if not tip:
            raise RuntimeError(f'the server has no branch {base}')
        try:
            git('cat-file', '-e', f'{tip}^{{commit}}')
        except RuntimeError:
            git('fetch', '--quiet', 'origin', f'refs/heads/{base}')
        differ = git('diff-tree', '-r', '--no-renames', '--name-only', tip, 'HEAD').splitlines()
    except PROBLEMS as problem:
        return f'{why}, and {base} could not be read there: {str(problem).strip()[:300]}. {DEVICE}'
    if not differ:
        return ''
    shown = ', '.join(differ[:SHOWN]) + (f' and {len(differ) - SHOWN} more' if len(differ) > SHOWN else '')
    return f'{why}, and they are not: {shown} differ. {DEVICE}'


def _git_in(start: list[str], folder: Path, words: tuple[str, ...]) -> str:
    done = subprocess.run(
        [*start, *words], cwd=folder, capture_output=True, text=True, timeout=300,
        stdin=subprocess.DEVNULL, env=git_env(),
    )  # fmt: skip
    if done.returncode:
        raise RuntimeError(failure_said(words, done.stderr))
    return done.stdout.strip()


def _own_copy(empty: Path) -> list[str]:
    """The copy made for looking at the conversation, in the runner's notes: its git folder, made there."""
    return ['git', '--git-dir', str(empty / '.git'), '--work-tree', str(empty)]


def note(kind: str, text: str) -> str:
    return json.dumps({'type': NOTE, 'kind': kind, 'text': text})


class Post:
    """This program at its work: passes words on, and looks at the session while that may be at work."""

    def __init__(self, cloud: Cloud, look: float) -> None:
        self.cloud = cloud
        self.look = look
        self.given: queue.Queue[Row | None] = queue.Queue()
        self.heard_at = time.monotonic()
        self._missed = self._tries = 0
        self._fresh = cloud.starting  # what came of a start by an earlier program is looked up at once
        self._starting = self._leave = self._closed = False

    def leave(self, *_: Any) -> None:
        self._leave = True
        if not self._starting:  # else its address is known in a moment, and the next one need not look
            sys.exit(0)

    def listen(self) -> None:
        for line in sys.stdin:
            with contextlib.suppress(ValueError):
                self.given.put(json.loads(line))
        self.given.put(None)

    # What the runner hears

    def place(self) -> None:
        tell(json.dumps({'type': PLACE, 'address': self.cloud.address, 'name': self.cloud.name}))

    def stand(self, ended: bool = False) -> None:
        told = {'away': self.cloud.away, 'doubt': self.cloud.doubt, 'ended': ended}
        tell(json.dumps({'type': STAND, **told}))

    def doubt(self, why: str) -> None:
        """Nobody can know now whether it works. It is not over, and the owner can look."""
        if self.cloud.doubt:
            return
        again = ' again' if self.cloud.stopping and self.cloud.id else ''
        what = (
            f'When you see there that it is over, press Stop{again}.'
            if again or not self.cloud.id
            else 'Press Stop to have it stop.'
        )
        stays = 'It may still be at work there, so it keeps its ticket.'
        self.cloud.doubt = f'{why} {stays} Look at {self.cloud.address} {what}'
        tell(note('trouble', self.cloud.doubt))  # when the runner is gone this raises: then nothing is kept
        self.cloud.keep()
        self.stand()

    def sure(self) -> None:
        if self.cloud.doubt:
            self.cloud.doubt = ''
            self.cloud.keep()
            self.stand()

    # Its work

    def run(self) -> None:
        if self.cloud.id:
            self.place()
        if self.cloud.away:
            self.stand()
        while not self._leave and not (self._closed and not self.cloud.away):
            try:
                self._step()
            except (
                BrokenPipeError
            ):  # the runner that heard this is gone (killed): the session is still at work,
                _nobody_reads()  # and the next runner follows it from cloud.json, with nothing said about it
                return
            except PROBLEMS as problem:
                if self.cloud.away:
                    self.doubt(f'Following the session in the cloud went wrong: {problem}.')
                elif self.cloud.stopping:
                    tell(note('trouble', str(problem)))
                    self.ended()
                else:
                    self.nothing_there()
                    raise

    def nothing_there(self) -> None:
        """It failed, and nothing works in the cloud. What was said waits for the next start, if any."""
        cloud = self.cloud
        if not cloud.id:
            cloud.more += cloud.unsent
        cloud.unsent, cloud.doubt = [], ''
        cloud.keep()
        self.stand()

    def _step(self) -> None:
        try:
            wait, self._fresh = 0.1 if self._fresh else self.look, False
            given = self.given.get(timeout=wait if self.cloud.away else None)
        except queue.Empty:
            self.see()
            return
        if given is None:
            self._closed = True
        elif given.get('stop'):
            self.stop(bool(given.get('owner')))
        else:
            self.cloud.ids.setdefault(plain(given['message']['content']), []).append([given['uuid']])
            self.pass_on(given['message']['content'])

    def pass_on(self, text: str) -> None:
        cloud = self.cloud
        self.heard_at = time.monotonic()
        if cloud.stopping:
            tell(note('trouble', 'It was told to stop, so these words were not passed on.'))
            self.stand()
        elif cloud.starting or cloud.id:
            cloud.unsent.append(text)
            cloud.working = bool(cloud.id)  # before they go: they may arrive when it seems they did not
            cloud.keep()
            self.stand()
            self.settle() if cloud.starting else self.send()
        else:
            command = cloud.prepare(text)
            self._starting = True
            try:
                cloud.start(command)
                self.stand()
                self.settle()
            finally:
                self._starting = False

    def settle(self) -> None:
        self.cloud.settle(1 if self.cloud.doubt else 120)
        if self.cloud.starting:
            self.doubt('It is not known whether the session in the cloud began.')
            return
        self.place()
        self.sure()
        self.stand()
        self.send()

    def send(self) -> None:
        """What was not passed on yet. What cannot be sent now is tried again at the next look."""
        cloud = self.cloud
        while cloud.unsent:
            try:
                cloud.send()
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as problem:
                self._tries += 1
                if cloud.stopping:
                    self.doubt(f'The session in the cloud could not be told to stop: {problem}.')
                elif self._tries == 1:
                    why = f'These words did not reach the cloud, and are tried again: {problem}'
                    tell(note('trouble', why))
                return
            self._tries = 0
            self.heard_at = time.monotonic()
            if cloud.stopping:
                tell(note('trouble', TOLD_TO_STOP.format(address=cloud.address)))

    def stop(self, owner: bool) -> None:
        cloud = self.cloud
        if not cloud.away:
            self.ended()
        elif cloud.doubt and owner and (cloud.stopping or cloud.starting):
            tell(note('tool', 'The owner says that it is over.'))
            self.ended()
        elif cloud.stopping:
            tell(note('trouble', 'It was told to stop already, and was not seen to be over yet.'))
            self.stand()
        else:
            cloud.stopping, cloud.unsent = True, [STOP_JOB if cloud.job else STOP]
            self._tries = 0
            cloud.keep()
            if cloud.starting:
                self.see()
            else:
                self.sure()
                self.send()

    def see(self) -> None:
        cloud = self.cloud
        if cloud.starting:
            self.settle()
            return
        try:
            lines, over, final = cloud.news()
        except PROBLEMS as problem:
            self._missed += 1
            if self._missed >= UNSEEN:
                self.doubt(f'The session in the cloud cannot be read now: {problem}.')
            self.send()
            return
        self._missed = 0
        for line in lines:
            tell(line)
        cloud.keep()  # only now: better told twice than never
        if lines:
            self.heard_at = time.monotonic()
        if over and (cloud.stopping or not cloud.unsent):
            self.over(final)
        elif over and self._tries >= TRIES:
            cloud.working, cloud.unsent = False, []
            cloud.keep()
            raise RuntimeError('Your words could not be passed on to the cloud. It is not at work there.')
        elif time.monotonic() - self.heard_at > (SILENT_STOPPED if cloud.stopping else SILENT):
            self.doubt('Nothing new was heard from the cloud for a long time.')
            self.send()
        else:
            if not (cloud.stopping and cloud.unsent):
                self.sure()
            self.send()

    def over(self, final: str) -> None:
        if not self.cloud.job:  # nothing of a job comes back but its words
            tell(self.cloud.arrived())
        tell(json.dumps({'type': RESULT, **self.cloud.result(final)}))  # before the turn is said to be over
        if self.cloud.stopping:
            self.ended()
            return
        self.cloud.working, self.cloud.doubt = False, ''
        self.cloud.keep()
        self.stand()
        tell(json.dumps({'type': 'result', 'cut': self.cloud.cut}))

    def ended(self) -> None:
        cloud = self.cloud
        if cloud.starting:
            cloud.forget_start()
        cloud.starting = cloud.working = cloud.stopping = False
        cloud.doubt, cloud.unsent = '', []
        cloud.keep()
        self.stand(ended=True)
        self._leave = True


def tell(line: str) -> None:
    print(line, flush=True)


def _nobody_reads() -> None:
    """Nothing reads what this program says any more. Its output goes to nothing, so that it ends without a
    word (else the output still held at the end is written at once, and fails again)."""
    with contextlib.suppress(OSError, ValueError), open(os.devnull, 'w') as nothing:
        os.dup2(nothing.fileno(), sys.stdout.fileno())


def main(arguments: list[str]) -> int:
    folder, notes, look = arguments
    post = Post(Cloud(Path(folder), Path(notes), dict(os.environ)), float(look))
    signal.signal(signal.SIGTERM, post.leave)
    threading.Thread(target=post.listen, daemon=True).start()
    try:
        post.run()
    except PROBLEMS as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
