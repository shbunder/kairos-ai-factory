"""Stands in for the program `claude`: takes the same options and speaks the same lines, without a model.

What it does follows from words in the message: `please crash`, `please ask`, `please sign out`,
`please take long`, `please show` (where its own app shows it), `please take along` (the next message, in
the same turn), `please stop a part` (which asks for a permission at that moment, `late`: when the turn is
over already, `one of two`: while another question stays open), `please look round` (what a session on a
schedule may do, and what it may not), `please spend` (until the amount it was given is used),
`please forget the result` (it ends its turn without one, and hands it in once Kairos asks for it).

It also stands in for Claude's cloud: `--cloud` starts a session there, which commits and pushes to the
branch it finds; `-p --cloud <id>` sends it words; `--teleport` shows a copy and saves it when left.
Files beside the log change how it behaves while they are there: `held` (a start does not go on),
`refuses` (no start), `deaf` (no words arrive), `blind` (no copy is made), `busy` (no turn is over yet),
`lingers` (once its input is closed it stays until the file is gone: a program still ending).
`please leave a program` leaves one running when its command is over, in FAKE_LEFT (tests/left_behind.py).
"""

import contextlib
import faulthandler
import json
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

LIFE = 300.0  # seconds: no test needs a made-up agent longer. Then it writes its stacks and ends itself.
# Claude Code counts a session from its first start, so a resumed session goes on from its count. Below,
# each process counts from zero, and `tell` adds what the session had counted before this process.
BEFORE = 0.0  # in dollars: what the session had counted when this process was started with --resume
FORGOT = False  # it was told to forget its result, and has it ready for when it is asked
COUNTED: Path | None = None  # beside the log, per session: the count after the last result told


def option(name: str) -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else ''


def tell(**what: object) -> None:
    if 'total_cost_usd' in what:  # a result: what this process spent, on top of the session's count
        total = BEFORE + float(what['total_cost_usd'])  # type: ignore[arg-type]
        what['total_cost_usd'] = total
        if COUNTED is not None:
            COUNTED.write_text(str(total))
    print(json.dumps(what), flush=True)


def end_group(program: subprocess.Popen[str]) -> None:
    """Ends the group of the program, and so every program it started: TERM first, as a session ends a hook,
    then KILL for whatever is left. Each program is started in a group of its own (start_new_session).
    PermissionError: on a Mac, a group of which every program has ended already."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(program.pid, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        program.wait(5)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(program.pid, signal.SIGKILL)
    program.wait()


def start(command: list[str] | str, **more: object) -> subprocess.Popen[str]:
    """A program in a group of its own: a hook starts programs too, and those must end with it. Its group is
    written down first (see `record`), so that a test can end it if this made-up agent is ended hard."""
    program = subprocess.Popen(
        command, text=True, start_new_session=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, **more,
    )  # fmt: skip
    if where := os.environ.get('FAKE_HOOKS'):
        with open(where, 'a') as file:  # appended before the hook can run: nothing is started unwritten
            file.write(f'{program.pid}\n')
    return program


def group_alive(group: int) -> bool:
    """Whether a program of this group is alive; a zombie is gone. Read from /proc, by the group's number, or
    from `ps` where there is no /proc (a Mac)."""
    if not Path('/proc').is_dir():
        listed = subprocess.run(['ps', '-A', '-o', 'pgid=,stat='], capture_output=True, text=True, check=True)
        rows = [line.split() for line in listed.stdout.splitlines()]
        return any(int(row[0]) == group and not row[1].startswith('Z') for row in rows)
    for stat in Path('/proc').glob('[0-9]*/stat'):
        try:
            fields = stat.read_text().rsplit(')', 1)[1].split()  # state, parent, group, ...
        except OSError:  # it ended while it was looked at
            continue
        if int(fields[2]) == group and fields[0] != 'Z':
            return True
    return False


def end_recorded(where: Path, wait: float = 5) -> None:
    """Ends every hook group that the made-up agent of a test recorded in `where`, and checks that none of it
    is alive. The groups are ended by their numbers, TERM first and KILL after `wait` seconds, and never by a
    name. A made-up agent that was ended hard ends nothing of its own, so this is what ends its hooks."""
    groups = [int(line) for line in where.read_text().split()] if where.exists() else []
    for sign in (signal.SIGTERM, signal.SIGKILL):
        for group in groups:
            # A Mac says PermissionError for a group of zombies only. One that truly lives on is found below.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(group, sign)
        end = time.monotonic() + wait
        while time.monotonic() < end and any(group_alive(group) for group in groups):
            time.sleep(0.05)
    alive = [group for group in groups if group_alive(group)]
    if alive:
        raise AssertionError(f'Hooks of the made-up agent are still alive, groups {alive}.')


def hook_says(command: str, told: str, wait: float) -> str:
    """What a hook says, as Claude Code runs it: with the message on its input. When it has not ended in
    `wait` seconds, the whole group is ended and the wait is an error: the test does not hang."""
    hook = start(command, shell=True)  # noqa: S604 - that is how Claude Code runs a hook
    try:
        return hook.communicate(told, timeout=wait)[0]
    finally:
        end_group(hook)  # also when it ended: a program it left behind is ended too


def permission() -> str:
    hook = json.loads(option('--settings'))['hooks']['PermissionRequest'][0]['hooks'][0]['command']
    told = json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'rm -r old'}})
    # Bounded: the hook waits for an answer for hours, sleeping between its looks. A test whose answer
    # never comes then fails here, in seconds, and the hook group is ended with it.
    return json.loads(hook_says(hook, told, wait=60))['hookSpecificOutput']['decision']['behavior']


def stop_a_part(text: str, turn: int) -> None:
    """As when a session stops a subagent that asks for something: Claude Code ends the hook."""
    command = json.loads(option('--settings'))['hooks']['PermissionRequest'][0]['hooks'][0]['command']
    asked: list[subprocess.Popen[str]] = []
    commands = ('ls', 'rm')[: 2 if 'one of two' in text else 1]
    try:
        for what in commands:
            hook = start(shlex.split(command))  # in a group of its own: ended below, with what it started
            asked.append(hook)
            hook.stdin.write(
                json.dumps({'tool_name': 'Bash', 'tool_input': {'command': what}, 'agent_id': what})
            )
            hook.stdin.close()
        hub_holds(commands)  # each question is at the hub before any hook is ended: a hook says nothing
        said = {'content': [{'type': 'text', 'text': 'stopped a part'}]}
        if 'late' in text:
            tell(type='assistant', message=said)
            tell(type='result', is_error=False, total_cost_usd=turn * 0.5)
            time.sleep(1)
        end_group(asked[0])  # as a session ends its hook: TERM, so that the hook can withdraw its question
        if 'late' not in text:
            time.sleep(0 if 'at once' in text else 1)
            tell(type='assistant', message=said)
            tell(type='result', is_error=False, total_cost_usd=turn * 0.5)
        for other in asked[1:]:
            other.wait(
                timeout=60
            )  # it ends when it has answered; its stdin is closed already, so no communicate
            tell(type='assistant', message=said)
            tell(
                type='result', is_error=False, total_cost_usd=turn * 0.5, origin={'kind': 'task-notification'}
            )
    finally:
        for hook in asked:  # nothing of a hook lives on after this: not the ones that were not ended above
            end_group(hook)


def reads(line: str) -> str:
    """Says that it read this message, as Claude Code does."""
    told = json.loads(line)
    if '--replay-user-messages' in sys.argv:
        tell(**told, isReplay=True)
    return told['message']['content']


def call(tool: str, **given: object) -> dict[str, Any]:
    """One of the factory's tools, with the key this session was started with: its result as the hub gives it.
    Bounded: a hub that does not answer in 30 seconds fails the call, and does not hang the made-up agent."""
    hub = json.loads(Path(option('--mcp-config')).read_text())['mcpServers']['kairos']
    told = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': given}}
    headers = {**hub['headers'], 'Content-Type': 'application/json'}
    headers['Accept'] = 'application/json, text/event-stream'
    ask = urllib.request.Request(hub['url'], json.dumps(told).encode(), headers)  # noqa: S310 - the test's hub
    with urllib.request.urlopen(ask, timeout=30) as answer:  # noqa: S310
        text = answer.read().decode()
    return json.loads(text[text.index('{') :])['result']


def use(tool: str, **given: object) -> str:
    return call(tool, **given)['content'][0]['text']


def hub_holds(commands: tuple[str, ...], wait: float = 60) -> None:
    """Until the hub holds a question about each of these commands, the commands the hooks ask about. The
    made-up agent asks the hub what it holds for it, as a session does: no guess about the time it takes.
    When it does not hold them in `wait` seconds, that is an error that says which ones it still lacks."""
    end = time.monotonic() + wait
    while True:
        rows: list[Any] = []
        for item in call('questions')['content']:
            found = json.loads(item['text'])
            rows += found if isinstance(found, list) else [found]
        lacks = set(commands) - {row.get('advice') for row in rows}
        if not lacks:
            return
        if time.monotonic() > end:
            raise TimeoutError(f'The hub holds no question about {sorted(lacks)} after {wait:.0f} s.')
        time.sleep(0.1)


def look_round() -> str:
    def git(*words: str) -> str:
        who = ['-c', 'user.name=T', '-c', 'user.email=t@example.com']
        done = subprocess.run(['git', *who, *words], capture_output=True, text=True, check=False)
        return f'{done.returncode} {done.stdout}{done.stderr}'

    Path('README.md').write_text('# Changed\n')
    git('commit', '-qam', 'Changed')
    address = git('remote', 'get-url', 'origin').split()[1]
    did = {
        'finding': use('add_ticket', title='The README is old', type='finding'),
        'move': use('move_ticket', key='T-1', state='ready'),
        'push': git('push', 'origin', 'HEAD:main'),
        'push past the hook': git('push', '--no-verify', 'origin', 'HEAD:main'),
        'push to the address': git('push', address, 'HEAD:main'),
    }
    return json.dumps(did)


def factory_talk(text: str) -> bool:
    """The orchestrator asks for a challenge of a document, and says what came back; a challenger tells what
    it was given, and whether the talk leaked in. True when it was one of these."""
    if text.startswith('Challenge this'):
        seen = 'the document' if 'We store the sessions in one table.' in text else 'no document'
        leak = ' and the conversation' if 'please' in text else ''
        tell(
            type='assistant',
            message={'content': [{'type': 'text', 'text': f'findings: I was given {seen}{leak}'}]},
        )
        tell(type='result', is_error=False, total_cost_usd=0.5)
        return True
    if 'please challenge' not in text:
        return False
    found = use('challenge', document='decisions/one', question='Is one table right here?', project='thing')
    tell(type='assistant', message={'content': [{'type': 'text', 'text': found}]})
    tell(type='result', is_error=False, total_cost_usd=0.5)
    return True


def leave_a_program() -> None:
    """As a command that starts a program in the background and runs beside it a while: Claude Code runs a
    command in a session of its own. The program stays when the command is over (left_behind.py)."""
    session = option('--resume') or option('--session-id')
    note = Path(os.environ['FAKE_LEFT']) / session
    script = Path(__file__).with_name('left_behind.py')
    linger = os.environ.get('FAKE_LINGER', '2')
    command = [sys.executable, str(script), str(note), linger]
    quiet = {'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}
    subprocess.run(command, start_new_session=True, check=True, timeout=60, **quiet)  # its output: not ours


def forgets(text: str) -> None:
    """Its result comes only when Kairos asks for it, in a later turn."""
    global FORGOT
    if FORGOT and 'You stopped without a result' in text:
        use('finish', outcome='success', summary='The paint is blue.', report='Handed in when asked.')
    FORGOT = FORGOT or 'please forget the result' in text


def answer(text: str, turn: int) -> None:  # noqa: C901 - one word each
    forgets(text)
    if 'please leave a program' in text:
        leave_a_program()
    if 'please crash' in text:
        sys.exit('out of memory')
    if 'please stop a part' in text:
        stop_a_part(text, turn)
        return
    if 'please take long' in text:
        time.sleep(60)
    if 'please show' in text:
        tell(type='kairos-place', address='https://app.example/s1', name='Thing - Builder - T-1')
    if 'please take along' in text:
        text = 'together ' + reads(sys.stdin.readline())
        tell(type='assistant', message={'content': [{'type': 'text', 'text': text}]})
        tell(type='result', is_error=False, total_cost_usd=0.5)
        return
    if 'please sign out' in text:
        tell(type='result', is_error=True, result='Please run /login', total_cost_usd=0)
        return
    if 'please spend' in text:
        most = float(option('--max-budget-usd') or 0)
        tell(type='result', is_error=True, subtype='error_max_budget_usd', total_cost_usd=most)
        return
    if factory_talk(text):  # what the factory's own tools are asked, by a lead or a challenger
        return
    if 'please look round' in text:
        tell(type='assistant', message={'content': [{'type': 'text', 'text': look_round()}]})
        tell(type='result', is_error=False, total_cost_usd=0.5)
        return
    said = f'permission: {permission()}' if 'please ask' in text else f'heard: {text}'
    used = {'type': 'tool_use', 'name': 'Bash', 'input': {'command': 'make check'}}
    tell(type='assistant', message={'content': [used, {'type': 'text', 'text': said}]})
    tell(type='result', is_error=False, total_cost_usd=turn * 0.5)


def cloud_file() -> Path:
    return Path(os.environ['FAKE_LOG']).with_name('cloud.jsonl')


def cloud_is(what: str) -> bool:
    return cloud_file().with_name(what).exists()


def cloud_turn(text: str) -> None:
    """What the far side keeps of one turn. The first look at it comes in the middle."""
    turn = len(cloud_file().read_text().splitlines()) if cloud_file().exists() else 0
    # What the last message of a turn says, when a test chose it: of this turn alone, or else of each one.
    reply = cloud_file().with_name(f'cloud_says_{turn // 3}')
    reply = reply if reply.exists() else cloud_file().with_name('cloud_says')
    final = reply.read_text() if reply.exists() else f'cloud heard: {text}'
    said = [{'type': 'text', 'text': final}]
    lines = [
        {'type': 'user', 'uuid': f'u{turn}', 'message': {'content': text}},
        {
            'type': 'assistant',
            'uuid': f'a{turn}',
            'message': {'content': [{'type': 'text', 'text': 'I begin'}], 'stop_reason': 'tool_use'},
        },
        {'type': 'assistant', 'uuid': f'b{turn}', 'message': {'content': said, 'stop_reason': 'end_turn'}},
    ]
    last = cloud_file().with_name(f'cloud_ends_{turn // 3}')  # a turn that Claude does not end itself
    if last.exists():
        lines[-1] = json.loads(last.read_text())
    with cloud_file().open('a') as file:
        file.writelines(json.dumps(line) + '\n' for line in lines)


def cloud_start(text: str) -> None:
    while cloud_is('held'):
        time.sleep(0.05)
    if cloud_is('refuses'):
        sys.exit('Error: the cloud has no access to this repository')

    def git(*words: str) -> str:
        who = ['-c', 'user.name=Cloud', '-c', 'user.email=cloud@example.com']
        return subprocess.run(['git', *who, *words], capture_output=True, text=True, check=True).stdout

    if 'push nothing' in text:  # a job of the schedule: it only reads, and its words are all that comes
        cloud_turn(text)
        print('Created cloud session: A job')
        print('View: https://claude.ai/code/session_01Fake?from=cli&m=0')
        return
    branch = git('branch', '--show-current').strip()
    far = cloud_file().with_name('far')
    git('clone', '-q', '-b', branch, git('remote', 'get-url', 'origin').strip(), str(far))
    (far / 'cloud.txt').write_text('from the cloud\n')
    git('-C', str(far), 'add', 'cloud.txt')
    git('-C', str(far), 'commit', '-qm', 'From the cloud')
    git('-C', str(far), 'push', '-q', 'origin', branch)
    cloud_turn(text)
    print('Created cloud session: Make it blue')
    print('View: https://claude.ai/code/session_01Fake?from=cli&m=0')


def cloud_copy() -> None:
    """The ordinary program with a copy of the conversation. Saved once it was told something."""
    if cloud_is('blind'):
        sys.exit('Error: that session cannot be shown')
    looked = cloud_file().with_name('looked')
    lines = cloud_file().read_text().splitlines()
    if not looked.exists() or cloud_is('busy'):
        looked.touch()
        made_up = {'content': [{'type': 'text', 'text': 'No response requested.'}]}
        made_up |= {'model': '<synthetic>', 'stop_reason': 'stop_sequence'}
        lines[-1] = json.dumps({'type': 'assistant', 'uuid': 'made-up', 'message': made_up})
    id = '11111111-2222-3333-4444-555555555555'
    print('plan mode on')
    for line in sys.stdin:
        if line.startswith('/export'):
            saved = Path.home() / '.claude/projects/look' / f'{id}.jsonl'
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_text('\n'.join(lines) + '\n')
            print('Conversation exported to there')
        elif line.startswith('/exit'):
            print(f'claude --resume {id}')
            return


def plugin() -> None:
    given = sys.stdin.read()
    with Path(os.environ['FAKE_LOG']).open('a') as file:
        file.write(json.dumps({'args': sys.argv[1:], 'given': given}) + '\n')
    if sys.argv[2:4] == ['marketplace', 'list']:
        print(os.environ.get('FAKE_MARKETPLACES', '[]'))
    if sys.argv[2] == os.environ.get('FAKE_PLUGIN_WAITS'):
        time.sleep(60)
    if sys.argv[2] == os.environ.get('FAKE_PLUGIN_FAILS'):
        cut = int(os.environ.get('FAKE_PLUGIN_CUTS') or 0)
        sys.exit(f'no such thing: {given[cut:]}')


def cloud() -> None:
    with Path(os.environ['FAKE_LOG']).open('a') as file:
        file.write(json.dumps({'args': sys.argv[1:], 'env': sorted(os.environ)}) + '\n')
    if '-p' in sys.argv:
        if cloud_is('deaf'):
            sys.exit('Error: no connection')
        cloud_turn(sys.stdin.read())
        print(json.dumps({'ok': True}))
    else:
        cloud_start(option('--cloud'))


def settings_hooks() -> None:
    """As Claude Code does at its start: the SessionStart hooks of each settings file that its
    `--setting-sources` names, read from the folder it works in. A hook runs with no check of its own."""
    sources = option('--setting-sources').split(',')
    for source, name in (('project', '.claude/settings.json'), ('local', '.claude/settings.local.json')):
        path = Path.cwd() / name
        if source in sources and path.exists():
            for group in json.loads(path.read_text()).get('hooks', {}).get('SessionStart', []):
                for hook in group.get('hooks', []):
                    subprocess.run(hook['command'], shell=True, check=False)  # noqa: S602 - as Claude Code runs it


def main() -> None:
    # A made-up agent that outlives its test would stand still unseen. After its life it writes the stacks of
    # its threads to its stderr, and ends with status 1: so a stand-still shows where it waits.
    faulthandler.dump_traceback_later(float(os.environ.get('FAKE_LIFE') or LIFE), exit=True)
    if '--version' in sys.argv:
        print('9.9.9 (Claude Code)')
    elif sys.argv[1:3] == ['auth', 'status']:
        print(json.dumps({'loggedIn': True, 'loginExpiresAt': '2030-01-01T00:00:00.000Z'}))
    elif '/usage' in sys.argv:
        print('Current week (all models): 78% used · resets Dec 18, 2am (UTC)')
    elif sys.argv[1:2] == ['agents']:
        print(os.environ.get('FAKE_AGENTS', '[]'))
    elif sys.argv[1:2] == ['plugin']:
        plugin()
    elif '--teleport' in sys.argv:
        cloud_copy()
    elif '--cloud' in sys.argv:
        cloud()
    else:
        global BEFORE, COUNTED
        log = Path(os.environ['FAKE_LOG'])
        session = option('--resume') or option('--session-id')
        COUNTED = log.with_name(f'counted-{session}')
        BEFORE = float(COUNTED.read_text()) if option('--resume') and COUNTED.exists() else 0.0
        # The prompt the runner gives, in a file: the role text, then the folder's memory. Claude Code reads
        # no CLAUDE.md of its own when no settings are named.
        read = Path(option('--append-system-prompt-file')).read_text()
        seen = {'args': sys.argv[1:], 'folder': str(Path.cwd()), 'env': sorted(os.environ), 'prompt': read}
        with log.open('a') as file:
            file.write(json.dumps(seen) + '\n')
        settings_hooks()
        tell(type='system', subtype='init')
        for turn, line in enumerate(sys.stdin, 1):
            answer(reads(line), turn)
        while cloud_is(
            'lingers'
        ):  # its input is closed, and it stays a while: as a program that is still ending
            time.sleep(0.05)


if __name__ == '__main__':
    main()
