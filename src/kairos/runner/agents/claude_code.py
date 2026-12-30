"""Claude Code, as it is installed: the same program, under the sign-in of the person at this machine.

The sign-in is never read, copied or sent anywhere.
"""

import hashlib
import json
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, ClassVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from kairos.errors import Refused
from kairos.runner.agents import Heard, Order, claude_window
from kairos.runner.config import without
from kairos.runner.machine import ask
from kairos.runner.workspace import failure_said, git_dir_of, git_env, git_words
from kairos.store import Row

# The orchestrator orders the work; it has no hands of its own.
# LAZY_READING: reading.py imports the MCP library, which takes about three seconds to load. Only a challenger
# needs it, so it is imported where a challenger is set up, not here: the cloud's program imports this module
# and starts once for each words, and must not pay for it each time.
READ_ONLY = 'Read,Glob,Grep,WebSearch,WebFetch,ToolSearch'
# How much of its talk a lead holds, in tokens: it runs for days, and reads all of it again at each step. What
# must last is in tickets and documents. Claude Code shortens the talk about 33,000 before this (2.1.354).
LEAD_WINDOW = '150000'
# A challenger has no tool of Claude Code's own: no file, shell or web tool. Its files come from one MCP
# server, which serves one commit of the repository and nothing else (see reading.py). "" is none.
CHALLENGER_TOOLS = ''
# Where the plugin comes from, and the name it has once it is there. The marketplace is listed from main, but
# the plugin it installs is the commit that its entry names in .claude-plugin/marketplace.json, so what lands
# on main does not become hooks by itself: a new plugin is a new commit named there.
MARKETPLACE = 'shbunder/kairos-ai-factory'
MARKETPLACE_NAME = 'kairos'
PLUGIN = f'kairos@{MARKETPLACE_NAME}'
STATES = {'busy': 'working', 'idle': 'idle', 'waiting': 'waiting'}
SIGNED_OUT = re.compile(r'/login|not logged in|authentication_error|oauth token', re.IGNORECASE)
MODEL = re.compile(r'[\w.:][\w.:/@\[\]-]{0,199}')  # a model's name; never one that starts as an option does
PLAN_USED = re.compile(r'usage limit|limit reached', re.IGNORECASE)  # the Claude plan has no room for it now


class ClaudeCode:
    id = 'claude-code'
    far = False
    place = ''
    has: tuple[str, ...] = ()  # on this machine, its runner looks for each need itself
    offers: ClassVar[Row] = {
        # Names that stand for the newest of each, so that they do not grow old here.
        'models': [
            {'id': 'fable', 'name': 'Fable'},
            {'id': 'opus', 'name': 'Opus'},
            {'id': 'sonnet', 'name': 'Sonnet'},
            {'id': 'haiku', 'name': 'Haiku'},
        ],
        'efforts': ['low', 'medium', 'high', 'xhigh', 'max'],
    }

    def __init__(self) -> None:
        # The steps that ran the tests, by the id their result comes back with: only their result is read for
        # how many passed or failed, so that a log read by another step is not taken for a test run. One
        # agent reads all sessions, and ids are unique, so one table serves them all.
        self._tests: dict[str, None] = {}

    def there(self) -> bool:
        return shutil.which('claude') is not None

    def command(self, order: Order) -> list[str]:
        tools = order.notes / 'tools.json'
        tools.touch(mode=0o600)
        headers = {**order.headers, 'Authorization': f'Bearer {order.key}'}
        kairos = {'type': 'http', 'url': f'{order.hub}/mcp/', 'headers': headers}
        servers: Row = {'kairos': kairos}
        if order.reads_only:  # the files of the commit it is given, from the runner's own clone
            from kairos.runner import reading  # see LAZY_READING

            told = reading.command(
                git_dir_of(order.folder), order.commit
            )  # the runner's, not the folder's .git
            servers[reading.NAME] = {'type': 'stdio', 'command': told[0], 'args': told[1:]}
        tools.write_text(json.dumps({'mcpServers': servers}))
        # A name somebody chose: at the start of an option's value, a dash would make it another option.
        name = ' '.join(order.name.split()).lstrip('- ') or order.role
        command = [
            'claude', '--print', '--verbose', '--input-format', 'stream-json',
            '--output-format', 'stream-json',
            '--replay-user-messages',  # it repeats each message at the moment it reads it
            '--resume' if order.resume else '--session-id', order.session, '--name', name,
            '--permission-mode', order.permission_mode,
            '--append-system-prompt-file', str(_prompt_file(order)),
            # No settings of the project or the user are read: a settings file's hooks would run, and a
            # session could write one itself. The memory of main comes in the prompt file above. Skills and
            # agents of .claude are not read either (checked with the real Claude, 2.1.352).
            '--setting-sources', '', '--settings',
            json.dumps(self._settings(order.notes, reads=order.reads_only)),
            '--mcp-config', str(tools), '--strict-mcp-config',
        ]  # fmt: skip
        if order.most_cost:
            command += ['--max-budget-usd', f'{order.most_cost:.2f}']
        if order.lead:
            command += ['--tools', READ_ONLY, '--autocompact', LEAD_WINDOW]
        if order.reads_only:
            command += ['--tools', CHALLENGER_TOOLS]
        if model := order.model or machine_model(order.environment):
            command += ['--model', model]
        if order.effort:
            command += ['--effort', order.effort]
        return command

    def _settings(self, notes: Path, reads: bool = False) -> Row:
        # -I: a file in the folder it works in must not stand in for one of ours.
        told = shlex.quote(str(notes / claude_window.NOTED))
        command = f'"{sys.executable}" -I -m kairos.runner.approve {told}'
        approve = {'type': 'command', 'command': command, 'timeout': 43200}
        hooks: dict[str, list[Row]] = {'PermissionRequest': [{'matcher': '', 'hooks': [approve]}]}
        allow = ['mcp__kairos']
        if reads:
            from kairos.runner import reading  # see LAZY_READING

            allow.append(f'mcp__{reading.NAME}')
        return {
            'permissions': {'allow': allow, 'disableBypassPermissionsMode': 'disable'},
            'hooks': hooks,
        }

    def environment(self, order: Order) -> dict[str, str]:
        # What the session is given is order.environment, made by Config.session_environment: nothing else.
        return {
            **order.environment,
            'KAIROS_ADDRESS': order.hub,
            'KAIROS_KEY': order.key,
            'KAIROS_HEADERS': json.dumps(order.headers),
        }

    def message(self, text: str, id: str) -> str:
        return json.dumps({'type': 'user', 'uuid': id, 'message': {'role': 'user', 'content': text}})

    def beside(self, order: Order) -> Callable[[], list[str]]:
        return claude_window.Tail(order.notes / claude_window.NOTED, from_end=True).lines

    def read(self, line: str) -> Heard:
        try:
            told = json.loads(line)
        except ValueError:
            return Heard()
        if told.get('hook_event_name') == claude_window.WITHDRAWN:
            return Heard(settled=[told['ask']])
        if told.get('hook_event_name') == claude_window.ASKED:
            return Heard(asked=[told['ask']])
        if told.get('hook_event_name') == claude_window.ANSWERED:
            return Heard(answered=[told['ask']])
        if told.get('type') == 'assistant' and not told.get('parent_tool_use_id'):
            message = told.get('message', {})
            parts = message.get('content') or []
            lines = [said for part in parts if (said := _line(part))]
            self._note_tests(parts)
            # Claude Code says itself that it could not reach the model, in such a message.
            mark = str(told.get('uuid') or '')
            took = message.get('model') != '<synthetic>'
            return Heard(lines=lines, took=took, mark=mark)
        if told.get('type') == 'user' and told.get('isReplay') and told.get('uuid'):
            return Heard(read=[told['uuid']])
        if told.get('type') == 'user' and not told.get('parent_tool_use_id'):
            content = (told.get('message') or {}).get('content')
            parts = content if isinstance(content, list) else []
            outcomes = [
                said
                for part in parts
                if isinstance(part, dict) and (said := _outcome(part, self._tested(part)))
            ]
            return Heard(lines=outcomes, mark=str(told.get('uuid') or '')) if outcomes else Heard()
        if told.get('type') == 'result':
            return self._result(told)
        if told.get('type') == claude_window.PLACE:
            return Heard(address=told['address'], seen_as=told['name'])
        return Heard()

    def _note_tests(self, parts: list[Row]) -> None:
        tests = [part for part in parts if part.get('type') == 'tool_use' and part.get('id')]
        for part in tests:
            if _step(part['name'], part.get('input') or {}) == 'test':
                self._tests[str(part['id'])] = None
        while len(self._tests) > 1000:  # a result that never came back does not keep its place for ever
            del self._tests[next(iter(self._tests))]

    def _tested(self, part: Row) -> bool:
        asked = str(part.get('tool_use_id'))
        tested = asked in self._tests
        self._tests.pop(asked, None)
        return tested

    def _result(self, told: Row) -> Heard:
        went_wrong = bool(told.get('is_error'))
        # Such as when a program it left running in the background ends.
        origin = told.get('origin')
        own = isinstance(origin, dict) and origin.get('kind') == 'task-notification'
        # A turn is over whatever shape the rest of the line has: one that is not told of holds its ticket.
        counted, errors = told.get('total_cost_usd'), told.get('errors')
        cost = float(counted) if isinstance(counted, (int, float)) else 0.0
        heard = Heard(turn_over=True, took=not went_wrong, own=own, cost=cost)
        if went_wrong:
            listed = '; '.join(map(str, errors)) if isinstance(errors, list) else str(errors or '')
            why = str(told.get('result') or listed or told.get('subtype'))
            heard.lines.append({'kind': 'trouble', 'text': why})
            if SIGNED_OUT.search(why):
                heard.trouble = 'Claude Code is signed out on this machine. Run: claude auth login'
        return heard

    def away(self, order: Order) -> bool:
        return False  # it ends with its program

    def reason_of(self, text: str) -> str:
        """Why a session that failed with these words failed, as the hub names it: its sign-in or the plan.
        Otherwise '': the hub then says that it does not know a reason that passes."""
        if SIGNED_OUT.search(text) or 'signed out' in text.lower():
            return 'sign_in'
        if PLAN_USED.search(text):
            return 'plan'
        return ''

    def farewell(self, owner: bool) -> str:
        return ''

    def state(self, environment: dict[str, str]) -> Row:
        env = environment  # what a session is given: no agent, no bus, no secret of the runner
        out: Row = {'version': ask('claude', '--version', env=env)}
        login = _json(ask('claude', 'auth', 'status', '--json', env=env)) or {}
        if login.get('loggedIn') is False:
            out['trouble'] = 'Claude Code is signed out on this machine. Run: claude auth login'
        if ends := login.get('loginExpiresAt'):
            out['signed_in_until'] = datetime.fromisoformat(ends).timestamp()
        out['model'] = machine_model(env)  # '' too: the page then says that none is chosen
        if account := _account(login):
            out['account'] = account
        now = time.time()
        out['plan'] = _plan_lines(
            ask('claude', '-p', '/usage', '--no-session-persistence', wait=60, env=env), now
        )
        out['windows'] = _windows(out['plan'], now)
        return out

    def connect(self, address: str, key: str) -> None:
        """The plugin, for this user. Asked by the person at the machine, so in their own environment."""
        try:
            _plugin('install', 'kairos', '--marketplace', MARKETPLACE)
        except Refused:
            if _from_elsewhere():
                raise Refused(
                    'The Kairos plugin on this machine came from another place, such as a folder: run '
                    f'`claude plugin marketplace remove {MARKETPLACE_NAME}`, and then `kairos connect` again.'
                ) from None
            raise
        # Install leaves one that is there as it is, and update looks only at what was fetched last.
        _plugin('marketplace', 'update', MARKETPLACE_NAME)
        _plugin('update', PLUGIN)
        _plugin('configure', PLUGIN, '--values-stdin', given=json.dumps({'address': address, 'key': key}))

    def others(self, environment: dict[str, str]) -> list[Row] | None:
        listed = _json(ask('claude', 'agents', '--json', env=environment))
        if listed is None:
            return None
        return [
            {
                'id': one['sessionId'],
                'name': one.get('name') or '',
                'state': STATES.get(one.get('status', ''), 'working'),
                'waiting': str(one.get('waitingFor') or ''),
                'folder': one.get('cwd') or '',
                'started': float(one.get('startedAt') or 0) / 1000,
            }
            for one in listed
            if one.get('sessionId')
        ]


# What Claude Code loads from a project as memory when it starts, and what a runner session is given instead.
# Claude Code reads these only together with the settings, which no session reads, so the runner builds the
# text itself. It is read from main, as the runner's own clone of the project has it, and never from the
# session's folder: a session can write any file there, on its branch. CLAUDE.local.md is not in git, so it is
# not main's and is left out.
MEMORY = ('CLAUDE.md', '.claude/CLAUDE.md')
HOPS = 5  # how many imports deep an @import may go, as Claude Code allows
IMPORT = re.compile(r'(?<![\w@])@([^\s@]+)')  # `@path`, not in the middle of a word or an address
TAKEN_BYTES = 64_000  # the most memory text a session is given, in bytes of the files of main
TAKEN_FILES = 40  # the most files of main read for it: the memory files, their imports and nested ones
SAY_BYTES = 2_000  # kept back from TAKEN_BYTES for the one closing sentence, which names what was left out


def machine_model(environment: dict[str, str]) -> str:
    """The model the person at this machine chose in their own Claude settings; '' when they chose none. A
    session reads no settings (`--setting-sources ''`), and Claude Code then takes a small one without
    saying so (KAI-339). So this one word is read here and given on the command line, and nothing else of that
    file."""
    folder = Path(environment.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    try:
        told = json.loads((folder / 'settings.json').read_text())
    except (OSError, ValueError):
        return ''
    model = told.get('model') if isinstance(told, dict) else None
    return model if isinstance(model, str) and MODEL.fullmatch(model) else ''


def _prompt_file(order: Order) -> Path:
    """The role text and the memory, in a file in the runner's own folder for the session (the notes), which
    is not in the session's folder. Not on the command line, where another user of the machine could read it
    in the list of processes, and with no limit on its length. Claude Code reads it once, when the session
    starts; a resumed session keeps what it read then."""
    told = order.notes / 'prompt.md'
    told.touch(mode=0o600)
    memory = _memory(order.main, order.main_ref)
    told.write_text('\n\n'.join(part for part in (order.role_text, memory) if part))
    return told


def _memory(main: Path | None, ref: str) -> str:
    """What Claude Code would load as memory from the project at `ref`, as text: the root CLAUDE.md and
    .claude/CLAUDE.md, with their @imports expanded, then the CLAUDE.md of each folder below the top (not
    .claude), all as main's files stand in git. What the caps leave out
    is named in one sentence at the end."""
    if main is None:
        raise Refused('The runner has no clone of the project to read its memory from.')
    taken = _Taken(main, ref)
    parts = []
    for rel in MEMORY:
        text = taken.take(rel) if rel in taken.files else None
        if text is not None:
            parts.append(taken.expand(rel, text, (rel,)))
    for rel in taken.nested():
        head = f'The CLAUDE.md of {posixpath.dirname(rel)}, as main has it:\n\n'
        text = taken.take(rel, extra=len(head.encode()))  # its heading counts against the cap too
        if text is not None:
            parts.append(head + taken.expand(rel, text, (rel,)))
    if taken.left:
        parts.append(taken.closing())
    return '\n\n'.join(parts)


class _Taken:
    """The files of main that the memory is made of, read from the runner's own clone of the project with
    git: no file of a session's folder is read, and no git filter runs, so the text is what main stores.
    Keeps count of what it takes, against the caps, and of what it leaves out."""

    def __init__(self, main: Path, ref: str) -> None:
        self.main = main
        self.files: dict[str, str] = {}  # path -> object id, for each regular file of `ref`; a link is none
        listed = _git(main, 'ls-tree', '-r', '-z', ref) if _has_commit(main, ref) else b''
        for line in listed.split(b'\0'):
            if line:
                meta, path = line.decode('utf-8', 'surrogateescape').split('\t', 1)
                mode, kind, sha = meta.split()
                if kind == 'blob' and mode in ('100644', '100755'):
                    self.files[path] = sha
        self.size = 0
        self.count = 0
        self.left: list[str] = []

    def closing(self) -> str:
        """The one sentence at the end of the memory: what was left out, named as far as the room under
        TAKEN_BYTES goes, and how many more were left out. The sentence is inside that limit too."""
        names = list(dict.fromkeys(self.left))
        says = (
            f'Not all of the memory of main is here: at most {TAKEN_FILES} files and '
            f'{TAKEN_BYTES // 1000} KB are given, and these were left out, so they are not in your '
            'instructions'
        )
        room = (
            TAKEN_BYTES
            - self.size
            - len(f'{says}, and {len(names)} more were left out, none of them named here.'.encode())
        )
        named = []
        for name in names:
            if len(name.encode()) + 2 > room:
                break
            room -= len(name.encode()) + 2
            named.append(name)
        more = len(names) - len(named)
        if not named:
            return f'{says}, and {more} more were left out, none of them named here.'
        listed = ', '.join(named)
        return f'{says}: {listed}' + (f', and {more} more were left out.' if more else '.')

    def nested(self) -> list[str]:
        """The CLAUDE.md files of the folders below the top, other than .claude's, in order."""
        return sorted(
            path
            for path in self.files
            if posixpath.basename(path) == 'CLAUDE.md' and '/' in path and not path.startswith('.claude/')
        )

    def take(self, rel: str, extra: int = 0) -> str | None:
        """The text of a file of main, or None when the caps leave it out: it is then named as left out.
        `extra` is the bytes of what is written around the text, such as its heading."""
        if self.count < TAKEN_FILES:
            data = _git(self.main, 'cat-file', 'blob', self.files[rel])
            if self.size + len(data) + extra <= TAKEN_BYTES - SAY_BYTES:
                self.count += 1
                self.size += len(data) + extra
                return data.decode('utf-8', 'replace')
        self.left.append(rel)
        return None

    def expand(self, rel: str, text: str, chain: tuple[str, ...]) -> str:
        """`text`, the file `rel` of main, with each @import in it in place of the import, as Claude Code
        expands them: an import is `@path` outside code (a fenced block or a code span), taken from the folder
        of the file that holds it, only when it is a file of main, not already on its way in (`chain`), and
        not too deep. One that is not taken stays in the text with a note."""
        out = []
        fenced = False
        for line in text.splitlines(keepends=True):
            if line.lstrip().startswith(('```', '~~~')):
                fenced = not fenced
            elif not fenced:
                line = self._imports_in(rel, line, chain)
            out.append(line)
        return ''.join(out)

    def _imports_in(self, rel: str, line: str, chain: tuple[str, ...]) -> str:
        parts = line.split('`')  # the odd parts lie between two backticks: code spans, which hold no import
        for i in range(0, len(parts), 2):
            parts[i] = IMPORT.sub(lambda found: self._import(rel, found.group(1), chain), parts[i])
        return '`'.join(parts)

    def _import(self, rel: str, token: str, chain: tuple[str, ...]) -> str:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), token))
        if target in self.files and target not in chain and len(chain) <= HOPS:
            text = self.take(target)
            if text is not None:
                return self.expand(target, text, (*chain, target))
            return f'@{token} (left out: the memory text is full)'
        return f'@{token} (not loaded: not a file of main, or a loop, or too deep)'


def _has_commit(main: Path, ref: str) -> bool:
    """Whether `ref` names a commit of the runner's clone. A repository with no commit yet has no main to
    read, and its sessions get no memory from it (KAI-193)."""
    done = subprocess.run(
        [*git_words(main), 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=300,
        check=False,
        env=git_env(),
    )
    return done.returncode == 0


def _git(main: Path, *words: str) -> bytes:
    """What git prints in the runner's own clone of the project: through the git folder the runner owns for
    it, with the runner's environment, so no configuration a session can write is read."""
    done = subprocess.run(
        [*git_words(main), *words],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=300,
        check=False,
        env=git_env(),
    )
    if done.returncode:
        raise Refused(failure_said(words, done.stderr.decode('utf-8', 'replace'), 300))
    return done.stdout


def _from_elsewhere() -> bool:
    """Claude Code adds no second marketplace under a name it has."""
    listed = _json(ask('claude', 'plugin', 'marketplace', 'list', '--json')) or []
    return any(one['name'] == MARKETPLACE_NAME and one.get('repo') != MARKETPLACE for one in listed)


def _plugin(*words: str, given: str = '') -> None:
    command = ['claude', 'plugin', *words]
    try:
        done = subprocess.run(
            command, input=given, capture_output=True, text=True, timeout=180, check=False
        )  # fmt: skip
        said = '' if done.returncode == 0 else (done.stderr.strip() or done.stdout.strip() or 'nothing')
    except subprocess.TimeoutExpired:
        said = 'nothing, for three minutes'
    if said:
        if given:  # it may repeat the key it was given
            said = without(said, json.loads(given)['key'])
        raise Refused(
            f'`{" ".join(command)}` did not work. Claude Code said: {said[-500:]}\n'
            'An old Claude Code may not know this command: run `claude update` and try again.'
        )


def _account(login: Any) -> str:
    """The mark of the Claude account a sign-in is for: a one-way hash of its email and organisation id. Two
    machines on one account give the same mark, and the mark says neither the email nor the id. The email
    alone could be guessed back by trying addresses; the organisation id is random, so with it that does not
    work. A sign-in that is not in, an API key, or one without both gives no mark: ''."""
    if not isinstance(login, dict) or login.get('loggedIn') is not True:
        return ''
    email, org = login.get('email'), login.get('orgId')
    if not (isinstance(email, str) and isinstance(org, str) and email.strip() and org.strip()):
        return ''
    told = f'kairos account\n{email.strip().lower()}\n{org.strip()}'
    return hashlib.sha256(told.encode()).hexdigest()


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _line(part: Row) -> Row | None:
    if part.get('type') == 'text' and part['text'].strip():
        return {'kind': 'said', 'text': part['text'].strip()}
    if part.get('type') == 'tool_use':
        given = part.get('input') or {}
        detail = next(
            (given[k] for k in ('command', 'file_path', 'pattern', 'query', 'key') if given.get(k)), ''
        )
        return {
            'kind': 'tool',
            'step': _step(part['name'], given),
            'text': f'{part["name"]} {detail}'.strip()[:2000],
        }
    return None


# The kind of each step, named for the hub: the page counts them in one line between two sentences ("Looked in
# 9 files"). A tool not named here is one of the other steps.
STEPS = {
    'Read': 'read', 'NotebookRead': 'read',
    'Grep': 'search', 'Glob': 'search', 'LS': 'search',
    'Edit': 'change', 'MultiEdit': 'change', 'Write': 'change', 'NotebookEdit': 'change',
    'WebFetch': 'web', 'WebSearch': 'web',
    'Task': 'agent', 'Agent': 'agent',
    'TodoWrite': 'plan',
}  # fmt: skip
TESTS = re.compile(
    r'\b(pytest|make (check|test)|(npm|pnpm|yarn|bun)( run)? test|cargo test|go test|jest|vitest|unittest'
    r'|tox)\b'
)
COUNTED = re.compile(r'\b(\d+) (passed|failed)\b')


def _step(name: str, given: Row) -> str:
    if name == 'Bash':
        return 'test' if TESTS.search(str(given.get('command') or '')) else 'run'
    if name.startswith('mcp__kairos__'):
        return 'kairos'
    return STEPS.get(name, '')


def _outcome(part: Row, tested: bool) -> Row | None:
    """What the page must not fold away unsaid: a step that failed, and, for a step that ran the tests, how
    many passed or failed. Anything else a step gave back is left out, as before."""
    if part.get('type') != 'tool_result':
        return None
    given = part.get('content')
    text = given if isinstance(given, str) else ''
    if isinstance(given, list):
        text = '\n'.join(str(one.get('text') or '') for one in given if isinstance(one, dict))
    counts = {kind: int(n) for n, kind in COUNTED.findall(text)} if tested else {}
    counted = ', '.join(f'{counts[kind]} {kind}' for kind in ('failed', 'passed') if kind in counts)
    if part.get('is_error') or counts.get('failed'):
        first = next((line.strip() for line in text.splitlines() if line.strip()), 'It failed.')
        return {'kind': 'tool', 'step': 'failed', 'text': (counted or first)[:300]}
    return {'kind': 'tool', 'step': 'passed', 'text': counted} if counted else None


def _plan(text: str) -> list[Row]:
    """`Current week (all models): 32% used · day 1 of 7 · resets Dec 25, 2am (UTC)` is one line of the plan.
    What follows `% used` is read as a whole: `day 1 of 7` sits between the percent and the reset."""
    found = re.findall(r'^\W*(Current [^:\n]+):\s*(\d+)% used(.*)$', text, re.MULTILINE)
    out = []
    for title, used, rest in found:
        reset = re.search(r'resets ([^·\n]+)', rest)
        out.append({'title': title, 'percent': int(used), 'resets': reset.group(1).strip() if reset else ''})
    return out


# The plan's windows that the owner's reserve is kept on, by the title Claude Code gives them: the key the hub
# knows them by, what the board calls them, and how long each lasts in seconds. The all-models week only: a
# week for one model is not what the owner's own work runs on.
DAY = 86400.0
WINDOWS = {
    'Current week (all models)': ('week', 'the weekly window', 7 * DAY),
    'Current session': ('five_hour', 'the five-hour window', 5 * 3600.0),
}
# What a reset reads as: `Dec 25, 2am (UTC)`, `Dec 25 at 3:30am (Europe/Brussels)`, or `6pm`; with a year
# after the day around New Year: `Jan 1, 2027, 2am (UTC)`, `Jan 1, 2027 at 3am (Europe/Brussels)`. The date,
# its year and the zone in brackets are each optional. The zone is an IANA name, or UTC.
RESET = re.compile(
    r'(?:([A-Za-z]{3}) (\d{1,2})(?:, (20\d{2}))?,?(?: at)? )?'
    r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)(?: \(([^()]+)\))?',
    re.IGNORECASE,
)


def _zone(name: str) -> tzinfo | None:
    """The zone a reset names: `UTC`, or a name such as `Europe/Brussels`. None when this machine does not
    know it."""
    if name == 'UTC':
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _when(text: str, now: float) -> int | None:
    """`Dec 25, 2am (UTC)` or `Dec 25 at 3am (Europe/Brussels)` as unix seconds, on the zone's own clock with
    its summer and winter time. A year that is given is used. Without one it is the year that puts the reset
    nearest to now, so a January reset read in December is the coming one. `6pm` alone is the next such
    time of day after now. Without a zone the time is this machine's. None when the text is not a reset, or
    its zone or hour is not one this machine can read."""
    found = RESET.fullmatch(text.strip())
    if found is None:
        return None
    month, day, year, hour, minute, half, name = found.groups()
    hour, minute = int(hour), int(minute or 0)
    if not (1 <= hour <= 12 and minute < 60):
        return None
    hour = hour % 12 + (12 if half.lower() == 'pm' else 0)
    zone = _zone(name) if name else None
    if name and zone is None:
        return None
    if month is None:
        return _time_of_day(hour, minute, zone, now)
    return _date(month, day, year, hour, minute, zone, now)


def _time_of_day(hour: int, minute: int, zone: tzinfo | None, now: float) -> int:
    at = datetime.fromtimestamp(now, zone).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if at.timestamp() <= now:
        at += timedelta(days=1)
    return int(at.timestamp())


def _date(
    month: str, day: str, given: str | None, hour: int, minute: int, zone: tzinfo | None, now: float
) -> int | None:
    try:
        number = datetime.strptime(month, '%b').month
    except ValueError:
        return None
    year = datetime.fromtimestamp(now, zone).year
    options = []
    for one in (int(given),) if given else (year - 1, year, year + 1):
        with suppress(ValueError):  # such as the 29th of February in a year without one
            options.append(datetime(one, number, int(day), hour, minute, tzinfo=zone))
    if not options:
        return None
    return int(min(options, key=lambda at: abs(at.timestamp() - now)).timestamp())


def _plan_lines(text: str, now: float) -> list[Row]:
    """The lines of the plan as the hub gets them, each with the unix time of its reset: None where the reset
    cannot be read here. The hub names such a line, and it holds nothing."""
    lines = _plan(text)
    for line in lines:
        line['reset_at'] = _when(line['resets'], now)
        line['seen'] = int(now)  # when these numbers were read: the newest reading of an account is shown
    return lines


def _windows(lines: list[Row], now: float) -> list[Row]:
    """The windows of the plan as plain numbers: which window, how much is used (percent), when it resets
    (unix seconds), when these numbers were read, and how long the window lasts. Nothing else leaves here."""
    out = []
    for line in lines:
        known = WINDOWS.get(line['title'])
        resets = _when(line['resets'], now) if line['resets'] else None
        if known and resets is not None:
            window, label, length = known
            out.append({
                'window': window, 'label': label, 'length': length, 'used': line['percent'],
                'resets': resets, 'seen': int(now),
            })  # fmt: skip
    return out
