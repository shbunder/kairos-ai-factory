"""The units and the polkit rule of a session user (KAI-227), as files: what they say, that systemd takes
them, and that the rule lets the runner's user start and stop those places and nothing else.

Each rule has a test that fails without it: the names and paths the runner uses, the user and the socket each
unit has, and the three places and their two verbs in the rule.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from kairos.runner import slots

UNITS = Path(__file__).parent.parent / 'deploy' / 'session-user'
PLACES = (1, 2, 3)


def read(name: str) -> dict[str, str]:
    """A unit file as its settings: `Key=value` lines, under their sections, as one dict per name."""
    settings: dict[str, str] = {}
    for line in (UNITS / name).read_text().splitlines():
        if line and not line.startswith('#') and '=' in line and not line.startswith('['):
            key, value = line.split('=', 1)
            settings[key] = value
    return settings


@pytest.mark.parametrize('place', PLACES)
def test_the_socket_is_the_runners_and_the_one_the_runner_connects_to(place: int) -> None:
    socket = read(f'kairos-session-{place}.socket')
    assert socket['ListenStream'] == str(slots.socket_path(place))  # where the runner connects
    assert socket['SocketUser'] == 'kairos-runner'  # the runner owns it, so the session user cannot connect
    assert socket['SocketMode'] == '0600'
    assert socket['Accept'] == 'no'  # one session at a time: the connection is the unit's input and output


@pytest.mark.parametrize('place', PLACES)
def test_the_service_runs_the_slot_as_the_session_user_with_no_new_rights(place: int) -> None:
    service = read(f'kairos-session-{place}.service')
    assert service['User'] == 'kairos-session'
    assert service['Group'] == 'kairos-session'
    assert service['NoNewPrivileges'] == 'yes'
    assert service['KillMode'] == 'control-group'  # stopping it ends every process in the unit
    assert service['Requires'] == f'kairos-session-{place}.socket'
    # The slot's folder list is the one the runner writes for this place, and its input is the socket (fd 3).
    assert f'--listed {slots.LIST_ROOT / str(place) / slots.LISTED}' in service['ExecStart']
    assert service['ExecStart'].endswith('--listen-fd 3')


def test_the_runner_has_as_many_places_as_its_units() -> None:
    assert len(PLACES) == slots.PLACES
    names = {p.name for p in UNITS.glob('kairos-session-*.service')}
    assert names == {slots.unit_name(place) for place in PLACES}


def test_systemd_takes_the_units(tmp_path: Path) -> None:
    """systemd-analyze reads them. The program is the owner's, installed elsewhere, so a real file stands in
    for it here: the rest of each unit is the file as it is."""
    if shutil.which('systemd-analyze') is None:
        pytest.skip('no systemd here')
    names = [f'kairos-session-{p}.{kind}' for p in PLACES for kind in ('socket', 'service')]
    for name in names:
        text = (UNITS / name).read_text().replace('/usr/local/libexec/kairos/session-slot', '/bin/cat')
        (tmp_path / name).write_text(text)
    done = subprocess.run(
        ['systemd-analyze', 'verify', *names], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_the_rule_is_javascript_that_polkit_reads(tmp_path: Path) -> None:
    if shutil.which('node') is None:
        pytest.skip('no node here')
    copy = tmp_path / 'rule.js'  # node reads a file of this name as JavaScript
    shutil.copy(UNITS / '50-kairos-session.rules', copy)
    assert subprocess.run(['node', '--check', str(copy)], check=False).returncode == 0


# The rule is run with a stand-in for polkit: each case is an action of the runner's user, or of someone else.
CASES = [
    # (action, user, unit, verb, what the rule must say: 'YES', or '' for no answer)
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-1.service', 'start', 'YES'),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-3.service', 'stop', 'YES'),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-2.socket', 'start', 'YES'),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-2.socket', 'stop', 'YES'),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-1.service', 'restart', ''),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-1.service', 'kill', ''),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-4.service', 'start', 'YES'),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-x.service', 'start', ''),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-session-1.service.d', 'start', ''),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'sshd.service', 'start', ''),
    ('org.freedesktop.systemd1.manage-units', 'kairos-runner', 'kairos-hub.service', 'stop', ''),
    ('org.freedesktop.systemd1.manage-units', 'someone', 'kairos-session-1.service', 'start', ''),
    ('org.freedesktop.systemd1.reload-daemon', 'kairos-runner', 'kairos-session-1.service', 'start', ''),
    ('org.freedesktop.systemd1.manage-unit-files', 'kairos-runner', 'kairos-session-1.service', 'start', ''),
]


def test_the_rule_allows_only_start_and_stop_of_the_places(tmp_path: Path) -> None:
    if shutil.which('node') is None:
        pytest.skip('no node here')
    script = tmp_path / 'run.js'
    script.write_text(
        """
const fs = require('fs'), vm = require('vm');
const rules = [];
const polkit = { Result: { YES: 'YES' }, addRule: (rule) => rules.push(rule) };
vm.runInNewContext(fs.readFileSync(process.argv[2], 'utf8'), { polkit });
const answers = JSON.parse(process.argv[3]).map(([action, user, unit, verb]) => {
    const found = { id: action, lookup: (key) => ({ unit, verb })[key] };
    return rules[0](found, { user }) || '';
});
console.log(JSON.stringify(answers));
"""
    )
    done = subprocess.run(
        [
            'node',
            str(script),
            str(UNITS / '50-kairos-session.rules'),
            json.dumps([list(c[:4]) for c in CASES]),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(done.stdout) == [c[4] for c in CASES]


def test_the_rule_names_any_place_by_its_number_and_no_other_unit() -> None:
    # Any number, so a machine with more places needs no new rule. A unit must still be kairos-session-N.
    rule = (UNITS / '50-kairos-session.rules').read_text()
    assert '[0-9]+' in rule
    assert 'kairos-runner' in rule
