"""What a session did between two sentences, in one line (KAI-393): the runner names the kind of each step,
the hub keeps it, and the page counts the kinds by plain code (web/js/steps.js). Every kind is counted, a step
that failed is said, and a kind nobody knows is one of the "other steps", never lost."""

import base64
import json
import subprocess
from typing import Any

import pytest

from kairos import projects
from kairos.floor import sessions as floor_sessions
from kairos.hub import WEB
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.store import Store
from kairos.who import OWNER

STEPS = WEB / 'js' / 'steps.js'


def _run(call: str) -> Any:
    # Node reads a .js file here as CommonJS, so the module is loaded from a data address.
    source = base64.b64encode(STEPS.read_bytes()).decode()
    script = (
        f"const {{ fold, said, stepLine }} = await import('data:text/javascript;base64,{source}');\n"
        f'console.log(JSON.stringify({call}));'
    )
    run = ['node', '--input-type=module', '-e', script]
    return json.loads(subprocess.run(run, capture_output=True, text=True, check=True, timeout=60).stdout)


def _line(n: int, step: str, text: str) -> dict[str, Any]:
    return {'id': n, 'kind': 'tool', 'step': step, 'text': text}


def _words(*lines: tuple[str, str]) -> dict[str, Any]:
    return _run(f'said({json.dumps([_line(n, step, text) for n, (step, text) in enumerate(lines)])})')


@pytest.mark.parametrize(
    ('lines', 'words'),
    [
        ([('read', 'Read a.py'), ('read', 'Read b.py'), ('read', 'Read a.py')], 'Looked in 2 files'),
        ([('search', 'Grep foo'), ('search', 'Glob *.py')], 'Searched twice'),
        ([('change', 'Edit a.py'), ('change', 'Write b.py')], 'Changed 2 files'),
        ([('test', 'Bash uv run pytest'), ('passed', '212 passed')], 'Ran the tests: 212 passed'),
        ([('run', 'Bash ls'), ('run', 'Bash git status')], 'Ran 2 commands'),
        ([('web', 'WebFetch https://example.com')], 'Read 1 page on the web'),
        ([('kairos', 'mcp__kairos__ticket KAI-1')], '1 step in Kairos'),
        ([('agent', 'Task look')], 'Asked 1 helper'),
        ([('plan', 'TodoWrite')], 'Kept its list of what to do'),
        ([('change', 'Edit a.py'), ('change', 'Edit b.py'), ('test', 'Bash make check'),
          ('passed', '212 passed')],
         'Changed 2 files, ran the tests: 212 passed'),
    ],
)  # fmt: skip
def test_each_kind_of_step_is_counted(lines: list[tuple[str, str]], words: str) -> None:
    assert _words(*lines) == {'words': words, 'failed': False}


def test_a_step_that_failed_is_said_in_the_line_itself() -> None:
    assert _words(('run', 'Bash git push'), ('failed', 'rejected')) == {
        'words': 'Ran 1 command, 1 step failed',
        'failed': True,
    }
    assert _words(('test', 'Bash pytest'), ('failed', '3 failed, 209 passed')) == {
        'words': 'Ran the tests: 3 failed, 209 passed',
        'failed': True,
    }


def test_a_test_run_that_failed_stays_said_when_a_later_one_passes() -> None:
    lines = [('test', 'Bash pytest'), ('failed', '3 failed, 209 passed'), ('change', 'Edit a.py'),
             ('test', 'Bash pytest'), ('passed', '212 passed')]  # fmt: skip
    assert _words(*lines) == {
        'words': 'Changed 1 file, ran the tests: 3 failed, 209 passed, then 212 passed',
        'failed': True,
    }


def test_a_kind_nobody_knows_is_one_of_the_other_steps_and_is_not_lost() -> None:
    lines = [('dance', 'Dance once'), ('', 'Old a runner that names none'), ('juggle', 'Juggle')]
    assert _words(*lines) == {'words': '3 other steps', 'failed': False}
    folded = _run(f'fold({json.dumps([_line(n, s, t) for n, (s, t) in enumerate(lines)])})')
    assert [len(part['steps']) for part in folded] == [3]  # all three are in it, to be opened


def test_the_steps_between_two_sentences_are_one_fold_that_keeps_its_place() -> None:
    log = [
        {'id': 1, 'kind': 'said', 'text': 'First'},
        _line(2, 'read', 'Read a'),
        _line(3, 'read', 'Read b'),
        {'id': 4, 'kind': 'said', 'text': 'Then'},
        {'id': 5, 'kind': 'trouble', 'text': 'It could not reach the model'},
        _line(6, 'change', 'Edit a'),
    ]
    parts = _run(f'fold({json.dumps(log)})')
    assert [part['key'] for part in parts] == ['line-1', 'steps-2', 'line-4', 'line-5', 'steps-6']
    more = _run(f'fold({json.dumps([*log, _line(7, "change", "Edit b")])})')
    assert more[-1]['key'] == 'steps-6' and more[-1]['words'] == 'Changed 2 files'
    assert _run(f'stepLine({json.dumps(_line(8, "failed", "fatal: no"))})') == {
        'name': 'Failed',
        'what': 'fatal: no',
        'failed': True,
    }


# The runner names the kinds, and the hub keeps them.


def _heard(line: dict[str, Any]) -> list[dict[str, Any]]:
    return ClaudeCode().read(json.dumps(line)).lines


def _used(name: str, given: dict[str, Any]) -> dict[str, Any]:
    message = {'content': [{'type': 'tool_use', 'name': name, 'input': given}]}
    (one,) = _heard({'type': 'assistant', 'message': message})
    return one


@pytest.mark.parametrize(
    ('name', 'given', 'step'),
    [
        ('Read', {'file_path': 'a.py'}, 'read'),
        ('Grep', {'pattern': 'x'}, 'search'),
        ('Edit', {'file_path': 'a.py'}, 'change'),
        ('Bash', {'command': 'uv run pytest -q'}, 'test'),
        ('Bash', {'command': 'make check'}, 'test'),
        ('Bash', {'command': 'git status'}, 'run'),
        ('WebFetch', {'url': 'x'}, 'web'),
        ('mcp__kairos__ticket', {'key': 'KAI-1'}, 'kairos'),
        ('Task', {}, 'agent'),
        ('SomethingNew', {}, ''),
    ],
)
def test_the_runner_names_the_kind_of_each_step(name: str, given: dict[str, Any], step: str) -> None:
    assert _used(name, given)['step'] == step


def _result(
    content: Any, error: bool = False, step: tuple[str, str] = ('Bash', 'uv run pytest')
) -> list[Any]:
    agent = ClaudeCode()
    name, command = step
    asked = {'type': 'tool_use', 'id': 't', 'name': name, 'input': {'command': command, 'file_path': command}}
    agent.read(json.dumps({'type': 'assistant', 'message': {'content': [asked]}}))
    part = {'type': 'tool_result', 'tool_use_id': 't', 'content': content, 'is_error': error}
    return agent.read(
        json.dumps({'type': 'user', 'uuid': 'u1', 'message': {'role': 'user', 'content': [part]}})
    ).lines


def test_the_runner_says_what_failed_and_how_many_tests_passed() -> None:
    assert _result('fatal: rejected\nmore', error=True) == [
        {'kind': 'tool', 'step': 'failed', 'text': 'fatal: rejected'}
    ]
    assert _result([{'type': 'text', 'text': '... 212 passed in 3.1s'}]) == [
        {'kind': 'tool', 'step': 'passed', 'text': '212 passed'}
    ]
    assert _result('==== 3 failed, 209 passed ====', error=True) == [
        {'kind': 'tool', 'step': 'failed', 'text': '3 failed, 209 passed'}
    ]
    assert _result('some output') == []  # what a step gave back is left out, as before


@pytest.mark.parametrize('step', [('Read', 'check.log'), ('Grep', 'failed'), ('Bash', 'cat check.log')])
def test_counts_in_what_another_step_gave_back_are_no_test_run(step: tuple[str, str]) -> None:
    assert _result('== 3 failed, 209 passed ==', step=step) == []
    assert _result('3 failed', error=True, step=step) == [
        {'kind': 'tool', 'step': 'failed', 'text': '3 failed'}
    ]


def test_the_hub_keeps_the_kind_of_step_and_an_older_runner_still_tells_its_lines(store: Store) -> None:
    projects.create(
        store, OWNER, 'thing', 'Thing', 'Does things.', 'https://github.com/me/t.git', {'prefix': 'T'}
    )
    floor_sessions.hello(store, 'box', {'name': 'Box', 'agents': ['claude-code']})
    store.add('sessions', id='s1', project='thing', machine='box', role='builder', state='working', ours=1,
              started=1, updated=1)  # fmt: skip
    lines = [
        {'kind': 'tool', 'step': 'read', 'text': 'Read a', 'mark': 'a'},
        {'kind': 'tool', 'text': 'Read b', 'mark': 'b'},  # from a runner that names none
        {'kind': 'tool', 'step': ['no'], 'text': 'Read c', 'mark': 'c'},  # no word: kept, without a kind
    ]
    floor_sessions.heard(store, 'box', 's1', {'lines': lines})
    kept = store.all('SELECT text, step FROM session_log WHERE session = ? ORDER BY id', 's1')
    assert kept == [
        {'text': 'Read a', 'step': 'read'},
        {'text': 'Read b', 'step': ''},
        {'text': 'Read c', 'step': ''},
    ]
