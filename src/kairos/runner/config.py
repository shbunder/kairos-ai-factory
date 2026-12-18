"""What this machine is allowed to do. Only the person at the machine writes this file; the hub never does."""

import fnmatch
import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from kairos.errors import Refused
from kairos.projects import is_plain, repo_key


def config_path() -> Path:
    return Path(os.environ.get('KAIROS_RUNNER', '~/.config/kairos/runner.toml')).expanduser()


@dataclass(frozen=True)
class Config:
    """`repos`: which repositories may be worked on here, like github.com/me/*. `headers`: sent with every
    call, for a door in front of the hub. `environment`: given to the coding agent, like an API key."""

    address: str
    key: str
    repos: tuple[str, ...]
    name: str = ''
    kind: str = ''
    root: Path = Path('~/kairos')
    room: int = 3
    agents: tuple[str, ...] = ('claude-code',)  # which coding agents may work here
    show: bool = True  # sessions started here are also seen in the coding agent's own app
    # How this machine reaches a repository, when not by the address the project gives. The start of the
    # address as given, and what to use for it: "https://github.com/" = "git@github.com:"
    rewrite: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    environment: dict[str, str] = field(default_factory=dict)

    def allows(self, repo: str) -> bool:
        key = repo_key(repo)
        return (
            bool(key) and is_plain(repo) and any(fnmatch.fnmatchcase(key, one.lower()) for one in self.repos)
        )


def read(path: Path) -> Config:
    if not path.is_file():
        raise Refused(f'This machine has not joined a factory: {path} is not there. Run `kairos join`.')
    told = tomllib.loads(path.read_text())
    unknown = set(told) - set(Config.__dataclass_fields__)
    if unknown or not told.get('address') or not told.get('key'):
        raise Refused(f'{path} needs an address and a key{", and has unknown lines" if unknown else ""}.')
    return Config(
        **{
            **told,
            'address': told['address'].rstrip('/'),
            'repos': tuple(told.get('repos', [])),
            'agents': tuple(told.get('agents', Config.agents)),
            'root': Path(told.get('root', '~/kairos')).expanduser(),
        }
    )


def write(path: Path, address: str, key: str, repos: list[str], headers: dict[str, str]) -> None:
    """A JSON string is also a TOML string, so no library is needed to write one."""
    say = json.dumps
    lines = [
        '# What this machine may do for the factory. Only you change this file.',
        f'address = {say(address)}',
        f'key = {say(key)}',
        '# The repositories that may be worked on here.',
        f'repos = {say(repos)}',
        '# How many sessions at once.',
        'room = 3',
    ]
    if headers:
        lines += ['', '[headers]', *(f'{say(k)} = {say(v)}' for k, v in headers.items())]
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text('\n'.join(lines) + '\n')
