"""Claude Code in Claude's own cloud: it counts on the plan of the person at this machine, and works in a
computer of Anthropic's, on the ticket's branch in the repository.

A small program stands here for each such session. It starts the session and sends it words with
`claude --cloud`, reads what was said from a copy that `claude --teleport` makes, and fetches the branch
when a turn is over. No key of the hub goes along, so the session has none of the factory's tools.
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
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from kairos.errors import Refused
from kairos.runner.agents import Heard, Order
from kairos.runner.agents.claude_code import ClaudeCode, _clean_environment
from kairos.runner.agents.claude_seen import PLACE, said, script, tmux, trust_step
from kairos.store import Row

MODES = ('auto', 'acceptEdits', 'plan')  # the cloud has no way to ask the owner
NOTE = 'kairos-note'  # a line of our own: what this program itself did or saw
COPIED = 'This session is being continued from another machine.'
SILENT = 7200.0  # nothing new for this long: it is taken to have failed
KEYS = ('KAIROS_KEY', 'KAIROS_ADDRESS', 'KAIROS_HEADERS')
STOP = (
    'Stop now. End what is running, commit nothing more and push nothing more.'
    ' Say in one sentence how far you were.'
)
TOLD = (
    "You run in Claude's cloud, not on a machine of the factory, so you do not have the `kairos` tools that"
    ' the text above may name. What there is to know of your ticket stands below. Where a step needs those'
    ' tools, do the rest, and say in your last message what should be done with them: a question for the'
    ' owner, a finding, the state the ticket should go to.\n\n'
    'Work on the branch {branch}. Begin with `git fetch origin {branch} && git checkout -B {branch}'
    ' origin/{branch}`, commit there and push to {branch} on origin. Push nothing else, also when another'
    ' branch was made for you. Open no pull request, follow none, and plan no later check: your work is over'
    ' when you have pushed and said your last words. That goes before any other rule about pull requests.'
)


class ClaudeCloud(ClaudeCode):
    id = 'claude-cloud'
    look = 45.0  # seconds between two looks at a session that is at work

    def there(self) -> bool:
        return super().there() and shutil.which('tmux') is not None

    def command(self, order: Order) -> list[str]:
        if order.role == 'orchestrator':
            raise Refused("The orchestrator needs the factory's tools, and the cloud does not have them.")
        if order.permission_mode not in MODES:
            raise Refused(
                f'In the cloud a session cannot ask you. Its permission mode is {" or ".join(MODES)}.'
            )
        told = {'role': order.role_text, 'mode': order.permission_mode, 'model': order.model}
        (order.notes / 'order.json').write_text(json.dumps(told))
        place = [str(order.folder), str(order.notes), str(self.look)]
        return [sys.executable, '-I', '-m', __name__, *place]

    def environment(self, order: Order) -> dict[str, str]:
        clean = {k: v for k, v in _clean_environment().items() if k not in KEYS}
        return {**clean, **order.environment}

    def read(self, line: str) -> Heard:
        with contextlib.suppress(ValueError):
            told = json.loads(line)
            if told.get('type') == NOTE:
                return Heard(lines=[{'kind': told['kind'], 'text': told['text']}])
        return super().read(line)

    def stop(self, order: Order) -> str:
        cloud = Cloud(order.folder, order.notes, self.environment(order))
        if not cloud.id:
            return ''
        try:
            cloud.send(STOP)
        except (RuntimeError, subprocess.TimeoutExpired):
            return f'The session in the cloud could not be told to stop. Stop it at {cloud.address}'
        return f'The session in the cloud was told to stop. Nothing can force it: see {cloud.address}'

    def state(self) -> Row:
        return {}  # the sign-in and the plan are those of Claude Code on this machine

    def others(self) -> list[Row]:
        return []


def turn(lines: list[str], sent: list[str]) -> tuple[list[Row], bool]:
    """What a copy of the conversation holds, and whether the turn is over: everything that was `sent` is
    there, and after it Claude said something that ends a turn."""
    entries: list[Row] = []
    for line in lines:
        with contextlib.suppress(ValueError):
            entries.append(json.loads(line))
    cut = [i for i, one in enumerate(entries) if one.get('isMeta') and _text(one).startswith(COPIED)]
    entries = [one for one in entries[: cut[-1] if cut else None] if not _made_up(one)]
    entries = [one for one in entries if not one.get('isSidechain')]
    last = _plain(sent[-1])
    places = [i for i, one in enumerate(entries) if _plain(_text(one)) == last]
    if len(places) < sum(_plain(text) == last for text in sent):
        return entries, False
    over = False
    for one in entries[places[-1] + 1 :]:
        if one.get('type') == 'assistant':
            over = bool(_text(one)) and one['message'].get('stop_reason') not in (None, 'tool_use')
        elif one.get('type') == 'user' or _text(one):
            over = _text(one).startswith('[Request interrupted')
    return entries, over


def _text(one: Row) -> str:
    """The words in a line: of a person, of Claude, or sent while Claude was at work."""
    queued = one.get('attachment') or {}
    if queued.get('type') == 'queued_command':
        return str(queued.get('prompt') or '')
    content = (one.get('message') or {}).get('content') or ''
    if isinstance(content, str):
        return content
    return ' '.join(part['text'] for part in content if part.get('type') == 'text')


def _plain(text: str) -> str:
    return ' '.join(text.split())


def _made_up(one: Row) -> bool:
    """A copy taken in the middle of a turn closes it with words Claude never said."""
    return (one.get('message') or {}).get('model') == '<synthetic>' and not one.get('isApiErrorMessage')


class Screen:
    """A window in which Claude Code runs as the ordinary program: `--cloud` and `--teleport` need one."""

    def __init__(self, name: str, folder: Path, notes: Path, env: dict[str, str], command: list[str]) -> None:
        self.name = name
        start = notes / f'{name}.sh'
        start.touch(mode=0o700)
        # tmux hands down what it was started with, which may hold another session's key. The window stays a
        # moment after the end, so that its last words can be read.
        whole = f'unset {" ".join(KEYS)}; {shlex.join(command)}; echo "kairos-left $?"; exec sleep 60'
        start.write_text(script(env, ['sh', '-c', whole]))
        self._open = ('-d', '-s', name, '-x', '200', '-y', '50', '-c', str(folder), 'sh', str(start))

    def __enter__(self) -> Self:
        self.close()
        tmux('new-session', *self._open)
        return self

    def __exit__(self, *_: type[BaseException] | BaseException | TracebackType | None) -> None:
        self.close()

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

    @property
    def address(self) -> str:
        return f'https://claude.ai/code/{self.id}'

    def keep(self) -> None:
        kept = {'id': self.id, 'name': self.name, 'sent': self.sent, 'told': self.told}
        fresh = self._kept.with_suffix('.new')
        fresh.write_text(json.dumps(kept))
        fresh.replace(self._kept)

    def git(self, *words: str, folder: Path | None = None) -> str:
        done = subprocess.run(
            ['git', '-C', str(folder or self.folder), *words], capture_output=True, text=True, timeout=300,
            stdin=subprocess.DEVNULL, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'},
        )  # fmt: skip
        if done.returncode:
            raise RuntimeError(f'git {words[0]}: {done.stderr.strip()[-600:]}')
        return done.stdout.strip()

    def start(self, text: str) -> None:
        """The cloud copies the branch from the repository's server, so first all of it goes there."""
        order = json.loads((self.notes / 'order.json').read_text())
        branch = self.git('branch', '--show-current')
        if self.git('status', '--porcelain'):
            raise RuntimeError(
                f'{self.folder} has changes that are in no commit. The cloud would not see them.'
            )
        self.fetch(branch)
        self.git('push', '--quiet', '--set-upstream', 'origin', f'HEAD:refs/heads/{branch}')
        prompt = '\n\n'.join([order['role'], TOLD.format(branch=branch), text])
        command = ['claude', '--cloud', prompt, '--permission-mode', order['mode']]
        if order['model']:
            command += ['--model', order['model']]
        with Screen(f'{self.window}-start', self.folder, self.notes, self.env, command) as screen:
            seen = screen.until(r'claude\.ai/code/session_\w+[\s\S]*kairos-left', 120)
        self.id = re.findall(r'claude\.ai/code/(session_\w+)', seen)[-1]
        self.name = next(iter(re.findall(r'Created cloud session: (.+)', seen)), '').strip()
        self.sent = [prompt]
        self.keep()

    @property
    def window(self) -> str:
        return f'kairos-{self.notes.name[:8]}'

    def send(self, text: str) -> None:
        done = subprocess.run(
            ['claude', '-p', '--cloud', self.id, '--output-format', 'json'],
            input=text, capture_output=True, text=True, timeout=60, cwd=self.folder, env=self.env,
        )  # fmt: skip
        if done.returncode:
            raise RuntimeError(f'Claude Code in the cloud: {(done.stderr or done.stdout).strip()[-600:]}')
        self.sent.append(text)
        self.keep()

    def copy(self) -> list[str]:
        """The conversation as it stands. Made in an empty folder: a copy may switch the branch it is in."""
        empty = self.notes / 'look'
        if not (empty / '.git').exists():
            empty.mkdir(exist_ok=True)
            self.git('init', '--quiet', folder=empty)
            self.git('remote', 'add', 'origin', self.git('remote', 'get-url', 'origin'), folder=empty)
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

    def news(self) -> tuple[list[str], bool]:
        """What was said since the last look, as lines for the runner, and whether the turn is over."""
        entries, over = turn(self.copy(), self.sent)
        new = [one for one in entries if one.get('uuid') and one['uuid'] not in self.told]
        self.told += [one['uuid'] for one in new]
        return [line for one in new if (line := said(json.dumps(one)))], over

    def fetch(self, branch: str) -> None:
        """What the server has of this branch comes into the folder here."""
        self.git('fetch', '--quiet', 'origin')
        if self.git('for-each-ref', f'refs/remotes/origin/{branch}'):
            self.git('merge', '--quiet', '--ff-only', f'refs/remotes/origin/{branch}')

    def arrived(self) -> str:
        branch, before = self.git('branch', '--show-current'), self.git('rev-parse', 'HEAD')
        try:
            self.fetch(branch)
        except (RuntimeError, subprocess.TimeoutExpired) as problem:
            return note('trouble', f'The branch {branch} could not be brought here: {problem}')
        after = self.git('rev-parse', 'HEAD')
        if after == before:
            return note('tool', f'Nothing new was pushed to {branch}.')
        count = self.git('rev-list', '--count', f'{before}..{after}')
        return note('tool', f'The branch {branch} arrived, at {after[:7]}. New commits: {count}.')


def note(kind: str, text: str) -> str:
    return json.dumps({'type': NOTE, 'kind': kind, 'text': text})


class Post:
    """This program at its work: passes words on, and looks at the session while that is at work."""

    def __init__(self, cloud: Cloud, look: float) -> None:
        self.cloud = cloud
        self.look = look
        self.words: queue.Queue[str | None] = queue.Queue()
        self.working = False
        self.heard_at = time.monotonic()
        self._missed = 0
        self._starting = self._leave = False

    def leave(self, *_: Any) -> None:
        self._leave = True
        if not self._starting:  # else its address would be lost, and nobody could stop it
            sys.exit(0)

    def listen(self) -> None:
        for line in sys.stdin:
            with contextlib.suppress(ValueError, KeyError):
                self.words.put(json.loads(line)['message']['content'])
        self.words.put(None)

    def place(self) -> None:
        tell(json.dumps({'type': PLACE, 'address': self.cloud.address, 'name': self.cloud.name}))

    def run(self) -> None:
        if self.cloud.id:
            self.place()
        while not self._leave:
            try:
                text = self.words.get(timeout=self.look if self.working else None)
            except queue.Empty:
                self.see()
                continue
            if text is None:
                return
            self.pass_on(text)

    def pass_on(self, text: str) -> None:
        if self.cloud.id:
            self.cloud.send(text)
        else:
            self._starting = True
            self.cloud.start(text)
            self._starting = False
            self.place()
        self.working, self.heard_at = True, time.monotonic()

    def see(self) -> None:
        lines, over = self._news()
        for line in lines:
            tell(line)
        self.cloud.keep()  # only now: better told twice than never
        if over:
            tell(self.cloud.arrived())
            tell(json.dumps({'type': 'result'}))
            self.working = False
        elif lines:
            self.heard_at = time.monotonic()
        elif time.monotonic() - self.heard_at > SILENT:
            raise RuntimeError(f'Nothing was heard from the cloud for two hours: {self.cloud.address}')

    def _news(self) -> tuple[list[str], bool]:
        try:
            news = self.cloud.news()
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as problem:
            self._missed += 1
            if self._missed == 3:
                tell(note('trouble', f'The session in the cloud cannot be read now: {problem}'))
            return [], False
        self._missed = 0
        return news


def tell(line: str) -> None:
    print(line, flush=True)


def main(arguments: list[str]) -> int:
    folder, notes, look = arguments
    post = Post(Cloud(Path(folder), Path(notes), dict(os.environ)), float(look))
    signal.signal(signal.SIGTERM, post.leave)
    threading.Thread(target=post.listen, daemon=True).start()
    try:
        post.run()
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
