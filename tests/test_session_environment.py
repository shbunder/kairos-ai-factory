"""What a session is given of the runner's environment: a short list, and what the machine names itself.

The runner's own environment holds the address of the owner's SSH agent, the address of D-Bus and whatever a
person exported. None of that goes to a session. A machine that needs one of them names it in runner.toml.
"""

import json
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, until

from kairos import docs, tickets_write
from kairos.errors import Refused
from kairos.floor import orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.runner import config as runner_config
from kairos.runner import reading
from kairos.runner.agents import Order, claude_window
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.runner.session import Running
from kairos.who import OWNER

# Made up: none of these is a value of a real machine.
LEAKS = ('SSH_AUTH_SOCK', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR', 'MADE_UP_SECRET')


@pytest.fixture
def runner_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """What a runner started by a login has: an agent, a bus, a secret, and the way out to the net."""
    monkeypatch.setenv('SSH_AUTH_SOCK', '/tmp/made-up/agent.sock')
    monkeypatch.setenv('DBUS_SESSION_BUS_ADDRESS', 'unix:path=/tmp/made-up/bus')
    monkeypatch.setenv('XDG_RUNTIME_DIR', '/tmp/made-up/runtime')
    monkeypatch.setenv('MADE_UP_SECRET', 'made-up-secret-value')
    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.example:3128')
    monkeypatch.setenv('SSL_CERT_FILE', '/tmp/made-up/ca.pem')


def config(**more: object) -> Config:
    return Config(address='http://hub.example', key='kairos_machine_made-up', repos=(), **more)  # type: ignore[arg-type]


def order_for(folder: Path, given: dict[str, str]) -> Order:
    notes = folder / 'notes'
    notes.mkdir(parents=True, exist_ok=True)
    return Order(
        's-1', 'Builder', 'builder', 'text', folder, notes, 'http://hub.example', 'kairos_agent_x', {}, given
    )


def test_a_session_gets_no_agent_bus_or_secret_of_the_runner(
    tmp_path: Path, runner_environment: None
) -> None:
    given = config().session_environment()
    env = ClaudeCode().environment(order_for(tmp_path, given))

    assert not [name for name in LEAKS if name in env]
    assert env['HTTPS_PROXY'] == 'http://proxy.example:3128'  # a machine's way out is kept
    assert env['SSL_CERT_FILE'] == '/tmp/made-up/ca.pem'
    assert 'HOME' in env and 'PATH' in env  # Claude's sign-in is found under HOME; git and uv need PATH


def test_the_cloud_helper_gets_no_agent_bus_or_secret_either(
    tmp_path: Path, runner_environment: None
) -> None:
    env = ClaudeCloud().environment(order_for(tmp_path, config().session_environment()))

    assert not [name for name in LEAKS if name in env]


def test_a_session_started_by_the_runner_has_none_of_them(tmp_path: Path, runner_environment: None) -> None:
    """Through the same start as a session really has: `Running` starts the program with the environment."""
    seen = tmp_path / 'seen.json'

    class Lists(ClaudeCode):
        def command(self, order: Order) -> list[str]:
            # under another name first: `seen` is there only once it is whole
            dump = (
                'import json, os, sys; from pathlib import Path; part = Path(sys.argv[1] + ".part"); '
                'part.write_text(json.dumps(dict(os.environ))); part.replace(sys.argv[1])'
            )
            return [sys.executable, '-c', dump, str(seen)]

    order = order_for(tmp_path, config().session_environment())
    Running(Lists(), order, lambda *_: '')
    deadline = time.monotonic() + 30
    while not seen.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    env = json.loads(seen.read_text())

    assert not [name for name in LEAKS if name in env]
    assert 'PATH' in env


def test_git_push_still_works_from_a_session(tmp_path: Path, runner_environment: None) -> None:
    """A push to a repository on this machine needs the way git finds itself, and no agent."""
    remote, work = tmp_path / 'remote.git', tmp_path / 'work'
    env = config().session_environment()
    git = ['git', '-c', 'init.defaultBranch=main']
    subprocess.run([*git, 'init', '--bare', '--quiet', str(remote)], check=True, env=env)
    subprocess.run([*git, 'init', '--quiet', str(work)], check=True, env=env)
    (work / 'file.txt').write_text('made up\n')
    for words in (
        ['add', 'file.txt'],
        ['-c', 'user.name=Made Up', '-c', 'user.email=made@up.example', 'commit', '--quiet', '-m', 'one'],
        ['remote', 'add', 'origin', str(remote)],
        ['push', '--quiet', 'origin', 'HEAD:refs/heads/story/made-up'],
    ):
        subprocess.run(['git', '-C', str(work), *words], check=True, env=env, capture_output=True)
    assert (
        'story/made-up'
        in subprocess.run(
            ['git', '-C', str(remote), 'branch', '--list'], env=env, capture_output=True, text=True
        ).stdout
    )


def test_the_window_a_cloud_session_runs_in_has_none_of_them(
    tmp_path: Path, runner_environment: None
) -> None:
    """tmux may hand down what its server was started with: the window gets only what is named for it."""
    start = tmp_path / 'start.sh'
    start.write_text(claude_window.script({'KEPT': 'yes'}, ['sh', '-c', 'env']))
    env = {'PATH': '/usr/bin:/bin', 'SSH_AUTH_SOCK': '/tmp/made-up/agent.sock', 'MADE_UP_SECRET': 'x'}
    out = subprocess.run(['sh', str(start)], capture_output=True, text=True, env=env).stdout

    assert 'KEPT=yes' in out
    assert 'SSH_AUTH_SOCK' not in out and 'MADE_UP_SECRET' not in out
    assert not start.exists()  # the script removed itself once it had read the values


def test_the_window_script_removes_itself_before_its_program_starts(
    tmp_path: Path, runner_environment: None
) -> None:
    """The values are on disk only until the script has read them: the program already has them, and the
    file is gone while the program runs."""
    start = tmp_path / 'start.sh'
    start.write_text(claude_window.script({'KEPT': 'made-up-value'}, ['sh', '-c', 'env']))
    out = subprocess.run(
        ['sh', str(start)], capture_output=True, text=True, env={'PATH': '/usr/bin:/bin'}
    ).stdout

    assert 'KEPT=made-up-value' in out
    assert not start.exists()


def test_a_session_woken_up_gets_none_of_them(tmp_path: Path, runner_environment: None, monkeypatch) -> None:
    """The road that follows a session again after this machine was away: its order is the one a session
    is woken up with, and that order is built from the list as well."""
    seen: list[Order] = []

    class Remembers:
        id = 'claude-code'
        far = False

        def there(self) -> bool:
            return True

        def away(self, order: Order) -> bool:
            seen.append(order)
            return False

    monkeypatch.delenv('SSL_CERT_FILE')  # the made-up file of the fixture is not there: a Runner reads it
    root = tmp_path / 'kairos'
    begun = root / 'sessions' / 'sess-1' / 'begun'
    begun.parent.mkdir(parents=True)
    begun.write_text(json.dumps({'agent': 'claude-code', 'folder': str(tmp_path), 'first': ''}))
    runner = Runner(config(root=root), {'claude-code': Remembers()})
    monkeypatch.setattr(runner, 'tell', lambda *_: '')

    runner._look({'session': 'sess-1'})

    assert len(seen) == 1
    assert not [name for name in LEAKS if name in seen[0].environment]
    assert 'PATH' in seen[0].environment


def test_no_value_the_window_gives_stands_on_a_command_line(tmp_path: Path, runner_environment: None) -> None:
    """A process list shows the arguments of every program. The values of a window are in its script, which
    only the owner of the folder reads: a stand-in for `env` records each argument it is given."""
    made_up = 'made-up-window-value'
    real_env = shutil.which('env')
    assert real_env is not None
    bin, log = tmp_path / 'bin', tmp_path / 'arguments.log'
    bin.mkdir()
    wrapper = bin / 'env'
    wrapper.write_text(
        '#!/bin/sh\n'
        + f'printf "%s\\n" "$*" >> {shlex.quote(str(log))}\n'
        + f'exec {shlex.quote(real_env)} "$@"\n'
    )
    wrapper.chmod(0o755)
    start = tmp_path / 'start.sh'
    start.write_text(claude_window.script({'KEPT': made_up}, ['sh', '-c', 'env']))
    text = start.read_text()  # read before it runs: the script removes itself

    out = subprocess.run(
        ['sh', str(start)], capture_output=True, text=True, env={'PATH': f'{bin}:/usr/bin:/bin'}
    ).stdout

    assert f'KEPT={made_up}' in out  # it arrives in the window ...
    assert log.exists() and made_up not in log.read_text()  # ... and on no command line
    # The wrapper is on PATH only before the script clears it, so the text is checked as well: the value
    # is written only as an `export`, in the file that only the owner of the folder can read.
    assert [line for line in text.splitlines() if made_up in line] == [f'export KEPT={shlex.quote(made_up)}']


def test_the_runners_own_calls_of_claude_are_given_the_list(
    runner_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner asks Claude Code its version, sign-in, plan and sessions with what a session is given."""
    asked: list[dict[str, str]] = []

    def record(*command: str, env: dict[str, str] | None = None, **_: object) -> str:
        asked.append(env or {})
        return ''

    monkeypatch.setattr('kairos.runner.agents.claude_code.ask', record)
    given = config().session_environment()
    ClaudeCode().state(given)
    ClaudeCode().others(given)

    assert len(asked) >= 4
    assert not [name for name in LEAKS if any(name in env for env in asked)]


def test_the_runner_asks_claude_with_the_list_at_its_own_call_sites(
    runner_environment: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through Runner._look_at_plan and Runner._others, as the runner makes them: the agent writes down what
    it is given, and no name of the runner's environment is in it."""
    written: list[dict[str, str]] = []

    class Writes(ClaudeCode):
        def there(self) -> bool:
            return True  # made up: the test needs no Claude Code on the machine

        def state(self, environment: dict[str, str]) -> dict:
            written.append(dict(environment))
            return {}

        def others(self, environment: dict[str, str]) -> list:
            written.append(dict(environment))
            return []

    monkeypatch.delenv('SSL_CERT_FILE')  # the made-up file of the fixture is not there: a Runner reads it
    runner = Runner(config(root=tmp_path / 'kairos'), {'claude-code': Writes()})
    runner._look_at_plan()
    assert runner._others() == []

    assert len(written) == 2
    assert all('PATH' in env for env in written)
    assert not [name for name in LEAKS if any(name in env for env in written)]


def test_the_challenger_file_server_is_started_with_the_list(
    go: Callable[..., Floor], runner_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start check of a challenger's file server is given what a session is given, and no more."""
    given_to: list[dict[str, str]] = []
    probe = reading.probe

    def record(git_dir: Path, commit: str, given: dict[str, str]) -> None:
        given_to.append(dict(given))
        probe(git_dir, commit, given)

    monkeypatch.setattr(reading, 'probe', record)
    monkeypatch.delenv('SSL_CERT_FILE')  # the made-up file of the fixture is not there: a Runner reads it
    it = go()
    docs.save(it.store, OWNER, 'thing', 'decisions/one', 'We store the sessions in one table.')
    orchestrator.talk(it.store, OWNER, 'thing', 'please challenge it')
    until(lambda: given_to)

    assert len(given_to) == 1
    assert 'PATH' in given_to[0]
    assert not [name for name in LEAKS if name in given_to[0]]


def test_a_session_started_for_a_ticket_gets_none_of_them(
    go: Callable[..., Floor], runner_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first start of a session, as the runner makes it: the program the fake Claude stands for is given
    the list, and no agent, bus or secret of the runner's environment."""
    monkeypatch.delenv('SSL_CERT_FILE')  # the made-up file of the fixture is not there: a Runner reads it
    it = go()
    tickets_write.add(
        it.store, OWNER, 'thing', 'Make it blue', key='T-1', body='All of it.', done_when='It is blue.'
    )
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(id, 'ended')

    (seen,) = it.started()
    assert not [name for name in LEAKS if name in seen['env']]
    assert 'PATH' in seen['env']


def test_a_machine_may_name_a_variable_to_hand_on(tmp_path: Path, runner_environment: None) -> None:
    """A Mac that pushes over SSH names its agent itself: that choice is the owner's, not the default."""
    found = config(pass_env=('SSH_AUTH_SOCK',)).session_environment()

    assert found['SSH_AUTH_SOCK'] == '/tmp/made-up/agent.sock'
    assert 'DBUS_SESSION_BUS_ADDRESS' not in found  # only what is named


def test_runner_toml_names_variables_to_hand_on_and_refuses_the_rest(tmp_path: Path) -> None:
    head = 'address = "http://hub.example"\nkey = "kairos_machine_made-up"\nrepos = []\n'
    path = tmp_path / 'runner.toml'

    path.write_text(head + 'pass_env = ["SSH_AUTH_SOCK"]\n')
    assert runner_config.read(path).pass_env == ('SSH_AUTH_SOCK',)

    for line in ('pass_env = ["KAIROS_KEY"]', 'pass_env = ["not a name"]', 'pass_env = ["X=y"]'):
        path.write_text(head + line + '\n')
        with pytest.raises(Refused):
            runner_config.read(path)


def test_the_list_is_short_and_has_no_agent_bus_or_key_in_it() -> None:
    assert not set(runner_config.SESSION_NAMES) & set(LEAKS)
    assert not [
        name for name in runner_config.SESSION_NAMES if name.startswith(('KAIROS', 'CLAUDE', 'ANTHROPIC'))
    ]


def test_the_command_gets_its_names_and_no_key_of_kairos(tmp_path: Path, runner_environment: None) -> None:
    """A command of a project (KAI-315) is started with the names a session gets, and the KAIROS_ names of its
    own, and none of the leaks: its environment is dumped by the command itself."""
    from kairos.runner import command

    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    dump = tmp_path / 'env.json'
    script = f'python3 -c "import json, os; json.dump(dict(os.environ), open({str(dump)!r}, \'w\'))"'
    spec = {'job': 'job1', 'command': script, 'commit': 'abc123', 'minutes': 1}
    folder = command.folder_of(tmp_path / 'root', 'job1')
    proc = command.start(folder, checkout, spec, config().session_environment())
    assert command.wait(folder, proc)['outcome'] == 'success'
    env = json.loads(dump.read_text())
    assert not [name for name in LEAKS if name in env]
    assert env['KAIROS_COMMIT'] == 'abc123' and 'KAIROS_RESULT' in env
    assert 'PATH' in env
