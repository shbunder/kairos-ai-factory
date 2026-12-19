"""What this machine is: the name its owner gave it, and whether it is a server or a computer."""

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

LAPTOP_CHASSIS = {'8', '9', '10', '11', '14', '30', '31', '32'}


def ask(
    *command: str, wait: float = 20, folder: Path | None = None, env: dict[str, str] | None = None
) -> str:
    """What a program prints, or nothing when it fails or takes too long."""
    if shutil.which(command[0]) is None:
        return ''
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=wait,
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def name() -> str:
    """On a Mac the name from its settings, like `Ada's MacBook`; elsewhere the host name."""
    if platform.system() == 'Darwin':
        return ask('scutil', '--get', 'ComputerName') or platform.node()
    return ask('hostnamectl', '--pretty') or platform.node()


def kind() -> str:
    """`laptop`, `computer` or `server`. The config file can say it better."""
    if platform.system() == 'Darwin':
        return 'laptop' if 'MacBook' in ask('sysctl', '-n', 'hw.model') or 'MacBook' in name() else 'computer'
    if platform.system() != 'Linux':
        return 'computer'
    chassis = Path('/sys/class/dmi/id/chassis_type')
    return 'laptop' if chassis.is_file() and chassis.read_text().strip() in LAPTOP_CHASSIS else 'server'


def memory() -> int:
    """How much this machine has, in MB."""
    return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // 2**20


def free() -> float:
    """Which part of it programs can still get, from 0 to 1. All of it when this cannot be told."""
    if platform.system() == 'Darwin':
        found = re.search(r'free percentage: (\d+)%', ask('memory_pressure', '-Q'))
        return int(found[1]) / 100 if found else 1.0
    told = Path('/proc/meminfo')
    found = re.search(r'^MemAvailable:\s+(\d+) kB', told.read_text() if told.is_file() else '', re.MULTILINE)
    return int(found[1]) / 1024 / memory() if found else 1.0


def system() -> str:
    if platform.system() == 'Darwin':
        return f'macOS {platform.mac_ver()[0]}'
    release = Path('/etc/os-release')
    lines = release.read_text().splitlines() if release.is_file() else []
    pretty = next((line.split('=', 1)[1].strip('"') for line in lines if line.startswith('PRETTY_NAME=')), '')
    return pretty or platform.system()
