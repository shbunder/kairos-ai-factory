"""Claude Code, as it is installed: the same program, under the sign-in of the person at this machine.

The sign-in is never read, copied or sent anywhere.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kairos.errors import Refused
from kairos.runner.agents import Heard, Order, claude_seen
from kairos.runner.config import without
from kairos.runner.machine import ask
from kairos.store import Row

# A lead talks with people; it has no hands of its own.
READ_ONLY = 'Read,Glob,Grep,WebSearch,WebFetch,ToolSearch'
# Where the plugin comes from, and the name it has once it is there.
MARKETPLACE = 'shbunder/kairos-ai-factory'
MARKETPLACE_NAME = 'kairos'
PLUGIN = f'kairos@{MARKETPLACE_NAME}'
STATES = {'busy': 'working', 'idle': 'idle', 'waiting': 'waiting'}
SIGNED_OUT = re.compile(r'/login|not logged in|authentication_error|oauth token', re.IGNORECASE)

# What `/color` takes.
COLOURS = {'red', 'orange', 'yellow', 'green', 'cyan', 'blue', 'purple', 'pink'}


def _clean_environment() -> dict[str, str]:
    """Without what a surrounding Claude session or a forgotten key would leave behind."""
    return {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'ANTHROPIC_'))}


class ClaudeCode:
    id = 'claude-code'
    far = False
    weighs = 150  # measured after hours of quiet: 120 for Claude Code, 25 for what stands beside it

    def there(self) -> bool:
        return shutil.which('claude') is not None

    def command(self, order: Order) -> list[str]:
        tools = order.notes / 'tools.json'
        tools.touch(mode=0o600)
        headers = {**order.headers, 'Authorization': f'Bearer {order.key}'}
        kairos = {'type': 'http', 'url': f'{order.hub}/mcp/', 'headers': headers}
        tools.write_text(json.dumps({'mcpServers': {'kairos': kairos}}))
        seen = order.show and self.shows()
        # A name somebody chose: at the start of an option's value, a dash would make it another option.
        name = ' '.join(order.name.split()).lstrip('- ') or order.role
        hidden = ['--print', '--verbose', '--input-format', 'stream-json', '--output-format', 'stream-json']
        hidden += ['--replay-user-messages']  # it repeats each message at the moment it reads it
        if order.most_cost:
            hidden += ['--max-budget-usd', f'{order.most_cost:.2f}']  # only the hidden kind keeps to it
        command = [
            'claude', *(['--remote-control', name] if seen else hidden),
            '--resume' if order.resume else '--session-id', order.session, '--name', name,
            '--permission-mode', order.permission_mode, '--append-system-prompt', order.role_text,
            '--setting-sources', 'project', '--settings', json.dumps(self._settings(order.notes, seen)),
            '--mcp-config', str(tools), '--strict-mcp-config',
        ]  # fmt: skip
        if order.lead:
            command += ['--tools', READ_ONLY]
        if order.model:
            command += ['--model', order.model]
        if not seen:
            return command
        if order.lead and order.colour in COLOURS:
            command += [
                '--',
                f'/color {order.colour}',
            ]  # no words for the model: the program does this itself
        start = order.notes / 'start.sh'
        start.touch(mode=0o700)
        start.write_text(claude_seen.script(self.environment(order), command))
        window = _window(order.session)
        told = [] if order.told is None else [order.told]
        seen_by = [sys.executable, '-I', '-m', claude_seen.__name__]
        return [*seen_by, window, str(order.folder), str(order.notes), *told]

    def shows(self) -> bool:
        """Remote Control needs the ordinary program, and that needs a window to run in."""
        return shutil.which('tmux') is not None

    def _settings(self, notes: Path, seen: bool) -> Row:
        # -I: a file in the folder it works in must not stand in for one of ours.
        python = f'"{sys.executable}" -I -m'
        told = shlex.quote(str(notes / claude_seen.NOTED))
        approve = {'type': 'command', 'command': f'{python} kairos.runner.approve {told}', 'timeout': 43200}
        hooks: dict[str, list[Row]] = {'PermissionRequest': [{'matcher': '', 'hooks': [approve]}]}
        if seen:
            keep = {'type': 'command', 'command': f'{python} {claude_seen.__name__} --note {told}'}
            for event in claude_seen.EVENTS:
                hooks[event] = [{'matcher': '', 'hooks': [keep]}]
            for event in claude_seen.RAN:
                hooks[event] = [{'matcher': '', 'hooks': [{**keep, 'async': True}]}]
        return {
            'permissions': {'allow': ['mcp__kairos'], 'disableBypassPermissionsMode': 'disable'},
            'hooks': hooks,
        }

    def environment(self, order: Order) -> dict[str, str]:
        return {
            **_clean_environment(),
            **order.environment,
            'KAIROS_ADDRESS': order.hub,
            'KAIROS_KEY': order.key,
            'KAIROS_HEADERS': json.dumps(order.headers),
        }

    def message(self, text: str, id: str) -> str:
        return json.dumps({'type': 'user', 'uuid': id, 'message': {'role': 'user', 'content': text}})

    def beside(self, order: Order) -> Callable[[], list[str]]:
        if order.show and self.shows():
            return list  # the window reads them itself, with much more
        return claude_seen.Tail(order.notes / claude_seen.NOTED, from_end=True).lines

    def read(self, line: str) -> Heard:
        try:
            told = json.loads(line)
        except ValueError:
            return Heard()
        if told.get('hook_event_name') == claude_seen.WITHDRAWN:
            return Heard(settled=[told['ask']])
        if told.get('type') == 'assistant' and not told.get('parent_tool_use_id'):
            message = told.get('message', {})
            lines = [said for part in message.get('content') or [] if (said := _line(part))]
            # Claude Code says itself that it could not reach the model, in such a message.
            mark = str(told.get('uuid') or '')
            took = message.get('model') != '<synthetic>' and not told.get('late')
            return Heard(lines=lines, took=took, mark=mark)
        if told.get('type') == 'user' and told.get('isReplay') and told.get('uuid'):
            return Heard(read=[told['uuid']])
        if told.get('type') == 'result':
            return self._result(told)
        if told.get('type') == claude_seen.PLACE:
            return Heard(address=told['address'], seen_as=told['name'])
        if told.get('type') == claude_seen.TYPED:
            unread = {'unread': True} if told.get('unread') else {}
            return Heard(lines=[{'kind': 'typed', 'text': told['text'], **unread}], mark=told['uuid'])
        if told.get('type') == claude_seen.CUT:
            return Heard(cut=True)
        if told.get('type') == claude_seen.HERE:
            return Heard(at_work=told['at_work'], settled=told['settled'])
        return Heard()

    def _result(self, told: Row) -> Heard:
        went_wrong = bool(told.get('is_error'))
        # Such as when a program it left running in the background ends.
        origin = told.get('origin')
        own = isinstance(origin, dict) and origin.get('kind') == 'task-notification'
        cost = float(told.get('total_cost_usd') or 0)
        heard = Heard(turn_over=True, took=not went_wrong, own=own, cost=cost)
        if went_wrong:
            why = str(
                told.get('result') or '; '.join(map(str, told.get('errors') or [])) or told.get('subtype')
            )
            heard.lines.append({'kind': 'trouble', 'text': why})
            if SIGNED_OUT.search(why):
                heard.trouble = 'Claude Code is signed out on this machine. Run: claude auth login'
        return heard

    def away(self, order: Order) -> bool:
        return False  # it ends with its program

    def farewell(self, owner: bool) -> str:
        return ''

    def clear(self, session: str) -> None:
        if shutil.which('tmux') is not None:
            claude_seen.Window(_window(session), Path()).close()

    def state(self) -> Row:
        env = _clean_environment()
        out: Row = {'version': ask('claude', '--version', env=env), 'shows': self.shows()}
        login = _json(ask('claude', 'auth', 'status', '--json', env=env)) or {}
        if login.get('loggedIn') is False:
            out['trouble'] = 'Claude Code is signed out on this machine. Run: claude auth login'
        if ends := login.get('loginExpiresAt'):
            out['signed_in_until'] = datetime.fromisoformat(ends).timestamp()
        out['plan'] = _plan(ask('claude', '-p', '/usage', '--no-session-persistence', wait=60, env=env))
        out['windows'] = _windows(out['plan'], time.time())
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

    def others(self) -> list[Row] | None:
        listed = _json(ask('claude', 'agents', '--json', env=_clean_environment()))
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


def _window(session: str) -> str:
    return f'kairos-{session[:8]}'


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
        return {'kind': 'tool', 'text': f'{part["name"]} {detail}'.strip()[:2000]}
    return None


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
RESET = re.compile(r'([A-Za-z]{3}) (\d{1,2}), (\d{1,2})(?::(\d{2}))?\s*(am|pm)(?: \(UTC\))?', re.IGNORECASE)


def _when(text: str, now: float) -> int | None:
    """`Dec 25, 2am (UTC)` as unix seconds. Claude Code gives no year: it is this year, or the next one when
    that was half a year ago. Without `(UTC)` the time is this machine's."""
    found = RESET.fullmatch(text.strip())
    if found is None:
        return None
    month, day, hour, minute, half = found.groups()
    hour = int(hour) % 12 + (12 if half.lower() == 'pm' else 0)
    zone = UTC if 'UTC' in text else None
    year = datetime.fromtimestamp(now, zone).year
    try:
        at = datetime(
            year, datetime.strptime(month, '%b').month, int(day), hour, int(minute or 0), tzinfo=zone
        )
    except ValueError:
        return None
    if at.timestamp() < now - HALF_A_YEAR:
        at = at.replace(year=year + 1)
    return int(at.timestamp())


HALF_A_YEAR = 182 * 86400.0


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
