"""On a Mac a launch agent starts the runner at log-in and again after a fault (KAI-353).
`kairos launch-agent` writes it and hands it to launchd; here launchd is a stand-in that writes down what it
was asked."""

import os
import plistlib
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import until

import kairos.runner.launch_agent as launch
from kairos.cli import main
from kairos.runner import config, output
from kairos.runner.hold import hold

KEY = 'kairos_machine_' + 'Ab3d' * 8
ASKED = 'launchctl.txt'  # what the stand-in for launchctl was asked, one call a line


def program(folder: Path, name: str, code: str = '') -> None:
    path = folder / name
    path.write_text(f'#!/bin/sh\n{code}\n')
    path.chmod(0o755)


@pytest.fixture
def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a runner that joined, and programs on its PATH: a coding agent, git and launchctl."""
    home = tmp_path / 'home'
    home.mkdir(exist_ok=True)
    bin = tmp_path / 'bin'
    bin.mkdir()
    program(bin, 'claude')
    # launchd, which lets a runner it was told to stop end in the background, for as long as `ending` is there
    ending = tmp_path / 'ending'
    stand_in = f'echo "$@" >> {tmp_path / ASKED}\n'
    stand_in += f'if [ "$1" = print ]; then [ -e {ending} ] && /bin/rm {ending} && exit 0; exit 1; fi'
    program(bin, 'launchctl', stand_in)
    (bin / 'git').symlink_to(subprocess.check_output(['which', 'git'], text=True).strip())
    program(bin, 'kairos')
    settings = tmp_path / 'try' / 'runner.toml'
    config.write(settings, 'https://factory.example.com', KEY, ['github.com/me/*'], {})
    monkeypatch.setattr(launch, 'MAC', True)
    for name in (*launch.CARRIED, 'SECRET_TOKEN'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('PATH', str(bin))
    monkeypatch.setenv('KAIROS_RUNNER', str(settings))
    return tmp_path


def agent_file(mac: Path, label: str = launch.LABEL) -> Path:
    return mac / 'home' / 'Library' / 'LaunchAgents' / f'{label}.plist'


def asked(mac: Path) -> list[str]:
    path = mac / ASKED
    return path.read_text().splitlines() if path.exists() else []


def test_it_writes_a_launch_agent_that_starts_the_runner_at_log_in_and_after_a_fault(mac: Path) -> None:
    os.environ['SSL_CERT_FILE'] = '/etc/certs.pem'
    main(['launch-agent'])
    told = plistlib.loads(agent_file(mac).read_bytes())
    log = str(mac / 'home' / 'Library' / 'Logs' / 'kairos-runner.log')
    assert told['Label'] == launch.LABEL
    assert told['ProgramArguments'] == [str(mac / 'bin' / 'kairos'), 'runner', '--wait', '--log', log]
    assert told['RunAtLoad'] is True
    assert told['KeepAlive'] == {
        'SuccessfulExit': False
    }  # a fault starts it again; a stop on purpose does not
    assert told['StandardOutPath'] == told['StandardErrorPath'] == log
    assert told['EnvironmentVariables'] == {
        'PATH': str(mac / 'bin'),
        'KAIROS_RUNNER': os.environ['KAIROS_RUNNER'],
        'SSL_CERT_FILE': '/etc/certs.pem',
    }
    uid = os.getuid()
    there = f'gui/{uid}/{launch.LABEL}'
    assert asked(mac) == [f'bootout {there}', f'print {there}', f'bootstrap gui/{uid} {agent_file(mac)}']


def test_one_from_before_has_ended_before_the_new_one_starts(mac: Path) -> None:
    (mac / 'ending').touch()  # launchd is still ending the one from before
    main(['launch-agent'])
    there = f'gui/{os.getuid()}/{launch.LABEL}'
    assert asked(mac) == [
        f'bootout {there}',
        f'print {there}',
        f'print {there}',
        f'bootstrap gui/{os.getuid()} {agent_file(mac)}',
    ]


def test_the_launch_agent_holds_no_key(mac: Path) -> None:
    main(['launch-agent', '--awake'])
    text = agent_file(mac).read_text()
    assert not config.holds_key(text, KEY)
    assert 'kairos_' not in text


def test_keeping_the_mac_awake_is_off_unless_asked_for(mac: Path) -> None:
    main(['launch-agent'])
    assert '--awake' not in plistlib.loads(agent_file(mac).read_bytes())['ProgramArguments']
    main(['launch-agent', '--awake'])
    assert plistlib.loads(agent_file(mac).read_bytes())['ProgramArguments'][-1] == '--awake'


def test_another_name_is_another_launch_agent_with_a_log_of_its_own(mac: Path) -> None:
    main(['launch-agent', '--label', 'kairos.try'])
    told = plistlib.loads(agent_file(mac, 'kairos.try').read_bytes())
    assert told['Label'] == 'kairos.try'
    assert told['StandardOutPath'].endswith('/Library/Logs/kairos.try.log')
    assert not agent_file(mac).exists()


def test_a_name_that_looks_like_a_secret_is_not_carried(mac: Path) -> None:
    os.environ['SECRET_TOKEN'] = 'x'
    with pytest.raises(SystemExit, match='SECRET_TOKEN'):
        main(['launch-agent', '--env', 'SECRET_TOKEN'])
    assert not agent_file(mac).exists() and not asked(mac)


def test_the_address_of_the_ssh_agent_is_not_carried(mac: Path) -> None:
    with pytest.raises(SystemExit, match='launchd'):
        main(['launch-agent', '--env', 'SSH_AUTH_SOCK'])
    assert not agent_file(mac).exists()


def test_a_value_that_holds_the_key_is_not_carried(mac: Path) -> None:
    os.environ['LANG'] = KEY
    with pytest.raises(SystemExit) as no:
        main(['launch-agent'])
    assert 'LANG' in str(no.value) and KEY not in str(no.value)
    assert not agent_file(mac).exists()


def test_a_value_with_a_sign_in_is_not_carried(mac: Path) -> None:
    os.environ['HTTPS_PROXY'] = 'http://me:secret@proxy:8080'
    try:
        with pytest.raises(SystemExit, match='HTTPS_PROXY'):
            main(['launch-agent', '--env', 'HTTPS_PROXY'])
    finally:
        del os.environ['HTTPS_PROXY']
    assert not agent_file(mac).exists()


def test_a_name_asked_for_that_is_set_is_carried(mac: Path) -> None:
    os.environ['GOPATH'] = '/tmp/go'
    try:
        main(['launch-agent', '--env', 'GOPATH'])
    finally:
        del os.environ['GOPATH']
    assert plistlib.loads(agent_file(mac).read_bytes())['EnvironmentVariables']['GOPATH'] == '/tmp/go'


@pytest.mark.parametrize(('gone', 'said'), [('claude', 'claude-code'), ('git', 'git'), ('kairos', 'kairos')])
def test_a_program_the_runner_needs_that_this_path_does_not_find_refuses(
    mac: Path, gone: str, said: str
) -> None:
    (mac / 'bin' / gone).unlink()
    with pytest.raises(SystemExit, match=f'`{said}`'):
        main(['launch-agent'])
    assert not agent_file(mac).exists() and not asked(mac)


def test_a_machine_that_did_not_join_gets_no_launch_agent(mac: Path) -> None:
    Path(os.environ['KAIROS_RUNNER']).unlink()
    with pytest.raises(SystemExit, match='kairos join'):
        main(['launch-agent'])
    assert not agent_file(mac).exists()


def test_it_is_for_a_mac(mac: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launch, 'MAC', False)
    with pytest.raises(SystemExit, match='Mac'):
        main(['launch-agent'])
    assert not agent_file(mac).exists()


def test_taking_it_away_stops_it_and_removes_its_file(mac: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(['launch-agent'])
    (mac / ASKED).unlink()
    main(['launch-agent', '--remove'])
    assert not agent_file(mac).exists()
    there = f'gui/{os.getuid()}/{launch.LABEL}'
    assert asked(mac) == [f'bootout {there}', f'print {there}']
    assert 'kairos-runner.log' in capsys.readouterr().out  # the log stays, and it says where


# The runner's own side: its log, its wait for the folder, its end, and the Mac awake.


def test_a_log_that_is_full_is_moved_aside_and_begun_again(tmp_path: Path) -> None:
    log = tmp_path / 'runner.log'
    log.write_text('from before\n')
    file = output.to_log(log, most=100)
    out = output.Output(file)
    out.log = (log, 100, (file,))
    for number in range(40):
        out.write(f'line {number:02}\n')
    until(lambda: not out._waiting and not out._writing)
    assert log.stat().st_size <= 100 + len('line 00\n')
    old = log.with_name('runner.log.1')
    assert old.stat().st_size <= 100 + len('line 00\n')
    assert log.read_text().splitlines()[-1] == 'line 39'
    assert not log.with_name('runner.log.2').exists()


def test_a_log_that_is_full_at_the_start_is_moved_aside_first(tmp_path: Path) -> None:
    log = tmp_path / 'runner.log'
    log.write_text('x' * 200)
    file = output.to_log(log, most=100)
    os.close(file)
    assert log.read_text() == ''
    assert log.with_name('runner.log.1').read_text() == 'x' * 200


def runner(tmp_path: Path, *options: str) -> subprocess.Popen[str]:
    settings = tmp_path / 'runner.toml'
    root = tmp_path / 'root'
    if not settings.exists():
        config.write(settings, 'http://127.0.0.1:9', KEY, [], {}, root)
    return subprocess.Popen(
        [sys.executable, '-m', 'kairos.cli', 'runner', *options],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        env={**os.environ, 'KAIROS_RUNNER': str(settings)},
    )  # fmt: skip


def test_a_runner_that_waits_for_its_folder_waits_and_says_why_once(tmp_path: Path) -> None:
    first = hold(tmp_path / 'root')
    second = runner(tmp_path, '--wait', '--log', str(tmp_path / 'runner.log'))
    log = tmp_path / 'runner.log'
    until(lambda: log.exists() and 'Another runner holds this folder' in log.read_text(), 30)
    time.sleep(1)
    assert second.poll() is None  # it waits: it is not tried again and again
    assert log.read_text().count('Another runner') == 1
    first.close()
    until(lambda: 'cannot reach' in log.read_text() or 'factory' in log.read_text(), 30)  # it works now
    second.send_signal(signal.SIGTERM)
    assert second.wait(30) == 0


def test_a_runner_stopped_on_purpose_while_it_waits_ends_well(tmp_path: Path) -> None:
    """So that launchd, which starts it again after a fault, leaves it stopped."""
    first = hold(tmp_path / 'root')
    second = runner(tmp_path, '--wait')
    assert second.stdout is not None
    assert 'Another runner holds this folder' in second.stdout.readline()
    second.send_signal(signal.SIGTERM)
    assert second.wait(30) == 0
    first.close()


def test_a_runner_that_does_not_wait_still_refuses_after_its_minute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = hold(tmp_path / 'root')
    with pytest.raises(SystemExit, match='Another runner'):
        hold_refused(tmp_path, monkeypatch)
    first.close()


def hold_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import kairos.runner.hold as locks

    monkeypatch.setattr(locks, 'WAIT', 0.3)
    config.write(tmp_path / 'runner.toml', 'http://127.0.0.1:9', KEY, [], {}, tmp_path / 'root')
    monkeypatch.setenv('KAIROS_RUNNER', str(tmp_path / 'runner.toml'))
    monkeypatch.setattr(output, 'never_waits', lambda log: None)
    main(['runner'])


def test_awake_keeps_the_mac_awake_for_as_long_as_the_runner_lives(tmp_path: Path) -> None:
    bin = tmp_path / 'bin'
    bin.mkdir()
    program(bin, 'caffeinate', f'echo "$@" > {tmp_path / "awake.txt"}')
    settings = tmp_path / 'runner.toml'
    config.write(settings, 'http://127.0.0.1:9', KEY, [], {}, tmp_path / 'root')
    one = subprocess.Popen(
        [sys.executable, '-m', 'kairos.cli', 'runner', '--awake'],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ, 'KAIROS_RUNNER': str(settings), 'PATH': f'{bin}:{os.environ["PATH"]}'},
    )  # fmt: skip
    awake = tmp_path / 'awake.txt'
    until(lambda: awake.exists() and awake.read_text().strip(), 30)
    assert awake.read_text().split() == ['-i', '-w', str(one.pid)]
    one.send_signal(signal.SIGTERM)
    assert one.wait(30) == 0


def test_awake_without_caffeinate_says_so_and_works_on(tmp_path: Path) -> None:
    settings = tmp_path / 'runner.toml'
    config.write(settings, 'http://127.0.0.1:9', KEY, [], {}, tmp_path / 'root')
    one = subprocess.Popen(
        [sys.executable, '-m', 'kairos.cli', 'runner', '--awake'],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        env={**os.environ, 'KAIROS_RUNNER': str(settings), 'PATH': str(Path(sys.executable).parent)},
    )  # fmt: skip
    assert one.stdout is not None
    assert 'caffeinate' in one.stdout.readline()
    assert one.poll() is None
    one.send_signal(signal.SIGTERM)
    assert one.wait(30) == 0
