"""The install guide runs the hub and the runner each under a Linux user of its own; the unit files say so.

The names in `deploy/` must be the names the guide creates, or the guide and the units do not fit together.
"""

import re
from pathlib import Path

TOP = Path(__file__).parent.parent
HUB_USER = 'kairos-hub'
RUN_USER = 'kairos-run'


def _unit(name: str) -> str:
    return (TOP / 'deploy' / name).read_text()


def test_the_guide_creates_the_two_users() -> None:
    guide = (TOP / 'docs/install.md').read_text()
    made = re.findall(r'useradd --system\b.*?\s(\S+)$', guide, re.MULTILINE)
    assert made == [HUB_USER, RUN_USER], made


def test_the_hub_and_its_backup_run_as_the_hub_user() -> None:
    for unit in ('kairos-hub.service', 'kairos-backup.service'):
        assert f'User={HUB_USER}\n' in _unit(unit), unit


def test_the_runner_runs_as_its_own_user_and_is_not_in_docker() -> None:
    unit = _unit('kairos-runner.service')
    assert f'User={RUN_USER}\n' in unit
    lines = [line for line in unit.splitlines() if not line.startswith('#')]  # its comments may say so
    assert not any('docker' in line or 'SupplementaryGroups' in line for line in lines)


def test_the_units_are_system_units_not_the_owners_user_units() -> None:
    for unit in ('kairos-hub.service', 'kairos-runner.service', 'kairos-backup.service'):
        assert '%h/' not in _unit(unit), unit  # the owner's folder is no place for these
    for unit in ('kairos-hub.service', 'kairos-runner.service'):
        assert 'WantedBy=multi-user.target' in _unit(unit), unit  # started at boot, not at a login
    assert 'WantedBy=timers.target' in (TOP / 'deploy/kairos-backup.timer').read_text()


def test_the_owner_key_is_read_once_and_taken_off_the_server_by_the_guide() -> None:
    guide = (TOP / 'docs/install.md').read_text()
    assert f'/var/lib/{HUB_USER}/.kairos/owner.key' in guide
    assert 'sudo rm' in guide
    assert 'kairos key owner' in guide  # how the owner gets in again
