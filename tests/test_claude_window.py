"""What stands between the runner and a window Claude Code runs in, for a session in Claude's cloud."""

import json
import subprocess
from pathlib import Path

from kairos.runner.agents import Order
from kairos.runner.agents import claude_window as seen
from kairos.runner.agents.claude_code import ClaudeCode


def order(tmp_path: Path, **more: object) -> Order:
    return Order(
        '1234567890', 'builder T-1', 'builder', 'text', tmp_path, tmp_path, 'http://h', 'k', {}, {}, **more
    )  # type: ignore[arg-type]


def test_the_start_forgets_what_a_surrounding_session_left(tmp_path: Path) -> None:
    start = tmp_path / 'start.sh'
    start.write_text(
        seen.script({'KEPT': "it's here"}, ['sh', '-c', 'echo "$KEPT|$CLAUDE_X|$ANTHROPIC_API_KEY"'])
    )
    env = {'PATH': '/usr/bin:/bin', 'CLAUDE_X': 'a', 'ANTHROPIC_API_KEY': 'b'}
    assert (
        subprocess.run(['sh', str(start)], capture_output=True, text=True, env=env).stdout == "it's here||\n"
    )


def test_the_question_about_the_folder_is_answered_with_yes_only_when_yes_is_chosen() -> None:
    asks = ' Quick safety check\n ❯ No, exit\n   Yes, I trust this folder\n enter to confirm'
    assert seen.trust_step(asks) == 'Down'
    assert seen.trust_step(asks.replace('❯ No', '  No').replace('   Yes', ' ❯ Yes')) == 'Enter'
    assert seen.trust_step('❯ \n auto mode on') is None


def test_only_what_claude_itself_said_goes_to_the_runner() -> None:
    line = {
        'type': 'assistant',
        'isSidechain': False,
        'message': {'content': [{'type': 'text', 'text': 'Hi'}]},
    }
    assert ClaudeCode().read(seen.said(json.dumps(line)) or '').lines == [{'kind': 'said', 'text': 'Hi'}]
    assert seen.said(json.dumps({**line, 'isSidechain': True})) is None
    assert seen.said(json.dumps({**line, 'type': 'user'})) is None
    assert seen.said('half a li') is None
