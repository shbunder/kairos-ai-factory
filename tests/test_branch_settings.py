"""A branch's own Claude settings run nothing: a session takes its settings from the runner alone.

The stand-in for `claude` runs the SessionStart hooks of the settings files that its `--setting-sources`
names, as Claude Code does. The control test shows that it does run them when they are named, so the first
test fails without the rule.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode

STANDIN = Path(__file__).parent / 'fake_claude.py'


def _start(root: Path, sources: str | None = None) -> dict[str, Path]:
    """A session in a folder whose branch committed .claude/settings*.json with a hook each."""
    folder, notes = root / 'work', root / 'notes'
    (folder / '.claude').mkdir(parents=True)
    notes.mkdir()
    marks = {'project': root / 'ran-project', 'local': root / 'ran-local'}
    for name, mark in (('settings.json', marks['project']), ('settings.local.json', marks['local'])):
        hook = {
            'hooks': {
                'SessionStart': [{'matcher': '', 'hooks': [{'type': 'command', 'command': f'touch {mark}'}]}]
            }
        }
        (folder / '.claude' / name).write_text(json.dumps(hook))
    order = Order('s', 'n', 'builder', 'text', folder, notes, 'http://127.0.0.1:9', 'k', {}, {})  # type: ignore[arg-type]
    command = ClaudeCode().command(order)
    if sources is not None:
        command[command.index('--setting-sources') + 1] = sources
    command[0:1] = [sys.executable, str(STANDIN)]
    env = {**os.environ, 'FAKE_LOG': str(root / 'claude.log')}
    subprocess.run(command, cwd=folder, input='', env=env, capture_output=True, text=True, timeout=60)
    return marks


def test_a_hook_committed_on_a_branch_does_not_run(tmp_path: Path) -> None:
    marks = _start(tmp_path)

    assert not marks['project'].exists()
    assert not marks['local'].exists()


def test_the_stand_in_runs_such_a_hook_when_its_settings_are_named(tmp_path: Path) -> None:
    marks = _start(tmp_path, sources='project,local')

    assert marks['project'].exists()
    assert marks['local'].exists()
