"""Stands in for the program `claude`: takes the same options and speaks the same lines, without a model.

What it does follows from words in the message: `please crash`, `please ask`, `please sign out`,
`please take long`, `please show` (where the app shows it), `please take along` (the next message, in
the same turn).
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def option(name: str) -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else ''


def tell(**what: object) -> None:
    print(json.dumps(what), flush=True)


def permission() -> str:
    hook = json.loads(option('--settings'))['hooks']['PermissionRequest'][0]['hooks'][0]['command']
    told = json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'rm -r old'}})
    done = subprocess.run(hook, shell=True, input=told, capture_output=True, text=True, check=False)  # noqa: S602 - that is how Claude Code runs a hook
    return json.loads(done.stdout)['hookSpecificOutput']['decision']['behavior']


def answer(text: str, turn: int) -> None:
    if 'please crash' in text:
        sys.exit('out of memory')
    if 'please take long' in text:
        time.sleep(60)
    if 'please show' in text:
        tell(type='kairos-place', address='https://app.example/s1', name='Kairos thing builder T-1')
    if 'please take along' in text:
        text = 'together ' + json.loads(sys.stdin.readline())['message']['content']
        tell(type='assistant', message={'content': [{'type': 'text', 'text': text}]})
        tell(type='result', is_error=False, total_cost_usd=0.5)
        return
    if 'please sign out' in text:
        tell(type='result', is_error=True, result='Please run /login', total_cost_usd=0)
        return
    said = f'permission: {permission()}' if 'please ask' in text else f'heard: {text}'
    use = {'type': 'tool_use', 'name': 'Bash', 'input': {'command': 'make check'}}
    tell(type='assistant', message={'content': [use, {'type': 'text', 'text': said}]})
    tell(type='result', is_error=False, total_cost_usd=turn * 0.5)


def main() -> None:
    if '--version' in sys.argv:
        print('9.9.9 (Claude Code)')
    elif sys.argv[1:3] == ['auth', 'status']:
        print(json.dumps({'loggedIn': True, 'loginExpiresAt': '2030-01-01T00:00:00.000Z'}))
    elif '/usage' in sys.argv:
        print('Current week (all models): 78% used · resets Dec 18, 2am (UTC)')
    elif sys.argv[1:2] == ['agents']:
        print(os.environ.get('FAKE_AGENTS', '[]'))
    elif sys.argv[1:2] == ['plugin']:
        given = sys.stdin.read()
        with Path(os.environ['FAKE_LOG']).open('a') as file:
            file.write(json.dumps({'args': sys.argv[1:], 'given': given}) + '\n')
        if sys.argv[2] == os.environ.get('FAKE_PLUGIN_FAILS'):
            sys.exit(f'no such thing: {given}')
    else:
        log = Path(os.environ['FAKE_LOG'])
        seen = {'args': sys.argv[1:], 'folder': str(Path.cwd()), 'env': sorted(os.environ)}
        with log.open('a') as file:
            file.write(json.dumps(seen) + '\n')
        tell(type='system', subtype='init')
        for turn, line in enumerate(sys.stdin, 1):
            answer(json.loads(line)['message']['content'], turn)


if __name__ == '__main__':
    main()
