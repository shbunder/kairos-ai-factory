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


def _part(start: str, end: str) -> str:
    guide = (TOP / 'docs/install.md').read_text()
    return guide.split(f'\n{start}', 1)[1].split(f'\n{end}', 1)[0]


def test_the_move_brings_the_hubs_settings_before_the_new_hub_starts() -> None:
    move = _part('### Move', '### The way back')
    copy = 'sudo install -m 600 -o root -g root ~/.config/kairos/hub.env /etc/kairos/hub.env'
    assert copy in move
    assert move.index(copy) < move.index('sudo systemctl enable --now kairos-hub')
    assert 'no such file' in move  # what to do without one
    assert 'KAIROS_DATA' in move  # it would send the new hub to the owner's folder


def test_the_move_keeps_the_key_before_it_removes_the_file_and_brings_the_runners_settings() -> None:
    move = _part('### Move', '### The way back')
    assert move.index('cat ~/.kairos/owner.key') < move.index('rm -f ~/.kairos/owner.key')
    for line in ('repos', 'room', 'agents', '[rewrite]', '[environment]', 'pass_env', '[copy."..."]'):
        assert f'`{line}`' in move, line
    assert 'sudo chown -R kairos-run:kairos-run /var/lib/kairos-run/kairos-files' in move  # the files it copies


def test_the_way_back_says_which_settings_count_and_never_mixes_two_databases() -> None:
    back = _part('### The way back', '## ')
    assert '~/.config/kairos/hub.env' in back
    assert '/etc/kairos/hub.env' in back
    assert back.index('mv ~/.kairos ') < back.index('sudo cp -a /var/lib/kairos-hub/.kairos ~/.kairos')


def test_the_backup_reads_the_settings_of_the_hub() -> None:
    """KAIROS_DATA in it says where the data is: without it the copy is of another folder, or of nothing."""
    line = 'EnvironmentFile=-/etc/kairos/hub.env\n'
    assert line in _unit('kairos-hub.service')
    assert line in _unit('kairos-backup.service')


def test_kairos_as_the_hubs_user_never_starts_in_the_owners_folder() -> None:
    """The owner's folder is closed, and Kairos stops with an error in a folder it cannot look in."""
    lines = [
        line for line in (TOP / 'docs/install.md').read_text().splitlines()
        if line.startswith('sudo -H -u kairos-') and 'bin/kairos ' in line
    ]  # fmt: skip
    assert lines
    assert all("sh -c 'cd && " in line for line in lines), lines
