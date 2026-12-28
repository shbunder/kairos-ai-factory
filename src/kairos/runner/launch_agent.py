"""The runner on a Mac, from a launch agent: launchd starts it when its user logs in, and again when it ends
by a fault. `kairos launch-agent` writes the agent's file and hands it to launchd; `--remove` takes it away.

A launch agent does not read the shell's files, so the agent is given the `PATH` of the shell that set it
up, and the few names of the environment that say where certificates and settings are. Never a key: the
runner reads its key from runner.toml, as it always does. Not the address of the SSH agent either: launchd
gives each log-in its own, and one written down would be wrong after the next.
"""

import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from kairos.errors import Refused
from kairos.runner import config
from kairos.runner.agents import agents

MAC = sys.platform == 'darwin'
LABEL = 'kairos.runner'
LOG = (
    'kairos-runner.log'  # the log of the agent with the label above; another label has a log of its own name
)
# Carried from the shell when it has them: where programs are, which runner.toml, and where certificates are.
CARRIED = (
    'PATH', 'KAIROS_RUNNER', 'LANG', 'LC_ALL', 'LC_CTYPE',
    'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE', 'NODE_EXTRA_CA_CERTS',
    'GIT_SSL_CAINFO', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME',
)  # fmt: skip
SECRET = re.compile(r'KEY|TOKEN|SECRET|PASS|CREDENTIAL|AUTH|COOKIE', re.IGNORECASE)
SIGN_IN = re.compile(r'://[^/@\s]*@')  # a name or a password before the host of an address
NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
LABEL_FORM = re.compile(r'[A-Za-z0-9][A-Za-z0-9.-]*')
STOP = (
    40  # seconds launchd gives the runner to end its sessions before it kills it, as the Linux service does
)
AGAIN = 30  # seconds at least between two starts after a fault

_awake: list[subprocess.Popen[bytes]] = []  # kept, so that nothing waits for it before the runner ends


def agent_file(label: str) -> Path:
    """Where the launch agent of `label` is written: launchd reads it there at each log-in."""
    return Path.home() / 'Library' / 'LaunchAgents' / f'{label}.plist'


def log_file(label: str) -> Path:
    """What the runner of the launch agent of `label` writes."""
    return Path.home() / 'Library' / 'Logs' / (LOG if label == LABEL else f'{label}.log')


def set_up(label: str = LABEL, awake: bool = False, names: tuple[str, ...] = ()) -> str:
    """Writes the launch agent and starts it, in place of one of the same label. Returns what to tell."""
    _is_a_mac()
    _a_label(label)
    told = config.read(config.config_path())  # a machine that did not join would only fail again and again
    environment = _environment(names, told.key)
    _finds(told, environment['PATH'])
    kairos = shutil.which('kairos', path=environment['PATH'])
    if kairos is None:
        raise Refused('The launch agent would not find `kairos` on this PATH. Run this where `kairos` works.')
    log = log_file(label)
    log.parent.mkdir(parents=True, exist_ok=True)
    arguments = [kairos, 'runner', '--wait', '--log', str(log), *(['--awake'] if awake else [])]
    agent = {
        'Label': label,
        'ProgramArguments': arguments,
        'EnvironmentVariables': environment,
        'RunAtLoad': True,
        'KeepAlive': {'SuccessfulExit': False},  # a fault starts it again; an end that was asked for does not
        'ThrottleInterval': AGAIN,
        'ExitTimeOut': STOP,
        # Only what goes wrong before the runner opens its log itself lands here, in the same file.
        'StandardOutPath': str(log),
        'StandardErrorPath': str(log),
    }
    path = agent_file(label)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(agent))
    _stop(label)  # one of the same label from before
    _launchctl('bootstrap', _domain(), str(path))
    return (
        f'Written: {path}. The runner starts now and at every log-in of this user, and after a fault. '
        f'It writes to {log}.'
    )


def remove(label: str = LABEL) -> str:
    """Stops the runner of the launch agent and takes the agent away. Its log stays."""
    _is_a_mac()
    _a_label(label)
    path = agent_file(label)
    _stop(label)
    if not path.exists():
        return f'There is no launch agent {label}: nothing was taken away.'
    path.unlink()
    return f'Taken away: {path}. Its log stays: {log_file(label)}.'


def keep_awake() -> None:
    """The Mac does not go to sleep for being idle for as long as this program lives."""
    found = shutil.which('caffeinate')
    if found is None:
        print(
            'kairos: --awake needs `caffeinate`, which this machine does not have: it may sleep.', flush=True
        )
        return
    _awake.append(
        subprocess.Popen(
            [found, '-i', '-w', str(os.getpid())],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    )


def _is_a_mac() -> None:
    if not MAC:
        raise Refused('A launch agent is for a Mac. On Linux the runner is a service: see docs/install.md.')


def _a_label(label: str) -> None:
    if not LABEL_FORM.fullmatch(label):
        raise Refused('A label is letters, digits, dots and dashes, such as kairos.runner.')


def _environment(names: tuple[str, ...], key: str) -> dict[str, str]:
    for name in names:
        if not NAME.fullmatch(name):
            raise Refused('A name of the environment is letters, digits and _.')
        if name == 'SSH_AUTH_SOCK':
            raise Refused(
                'SSH_AUTH_SOCK is not written down: launchd gives the runner the SSH agent of each log-in.'
            )
        if SECRET.search(name):
            raise Refused(f'{name} may be a secret, and the launch agent holds none. Put it in runner.toml.')
    found = {name: os.environ[name] for name in (*CARRIED, *names) if name in os.environ}
    if 'KAIROS_RUNNER' in found:  # launchd starts the runner in another folder than this one
        found['KAIROS_RUNNER'] = str(config.config_path().absolute())
    if 'PATH' not in found:
        raise Refused('This shell has no PATH, so the launch agent would find no program.')
    for name, value in found.items():
        if config.holds_key(value, key) or SIGN_IN.search(value):
            raise Refused(f'{name} holds a key or a sign-in, and the launch agent holds none.')
    return found


def _finds(told: config.Config, path: str) -> None:
    """The programs the runner and its sessions need, on the PATH the launch agent gets: this shell's."""
    if shutil.which('git', path=path) is None:
        raise Refused('The launch agent would not find `git` on this PATH. Run this where it works.')
    known = agents()
    for name in told.agents:
        if name in known and not known[name].there():
            raise Refused(f'The launch agent would not find `{name}` on this PATH. Run this where it works.')


def _domain() -> str:
    return f'gui/{os.getuid()}'


def _stop(label: str) -> None:
    """launchd lets the runner end in the background: this waits until it has, as a new one of the same label
    cannot start before that."""
    _launchctl('bootout', f'{_domain()}/{label}', quiet=True)
    until = time.monotonic() + STOP + 5
    while _launchctl('print', f'{_domain()}/{label}', quiet=True) and time.monotonic() < until:
        time.sleep(0.2)


def _launchctl(*arguments: str, quiet: bool = False) -> bool:
    """Did it work? One that did not refuses, unless `quiet`."""
    done = subprocess.run(['launchctl', *arguments], capture_output=True, text=True)
    if done.returncode and not quiet:
        raise Refused(f'launchctl {arguments[0]} did not work: {done.stderr.strip() or done.returncode}')
    return done.returncode == 0
