"""What this machine is allowed to do. Only the person at the machine writes this file; the hub never does."""

import json
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from kairos.errors import Refused
from kairos.given import only
from kairos.projects import allowed
from kairos.runner import copies

KEY = re.compile(r'kairos_(?:owner|machine|agent)_([A-Za-z0-9_-]+)')
HEADER = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
VARIABLE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
# A name a person wrote: a key has capitals, digits or underscores.
PLAIN_NAME = re.compile(r'[a-z][a-z-]{0,23}')

# What a session is given of the runner's environment, and nothing else of it: the way to find programs, a
# home for the sign-in of Claude Code, the way out to the internet and the certificates a machine trusts.
# Not the address of an SSH agent, not D-Bus, not a key or a secret somebody exported. A project or a machine
# that needs more names it in runner.toml, as `pass_env`, or in `environment`, and the owner chose that.
SESSION_NAMES = (
    'PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM', 'TZ', 'TMPDIR',
    'TMUX_TMPDIR',  # where tmux keeps its socket: a window of a cloud session reads its own words there
    'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME',
    'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'ALL_PROXY',
    'http_proxy', 'https_proxy', 'no_proxy', 'all_proxy',
    'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE', 'NODE_EXTRA_CA_CERTS',
    'GIT_SSL_CAINFO',
)  # fmt: skip

HIDDEN_LINE = 'a line whose name is not shown, as it may be a key'
HIDDEN_HEADER = 'a header'

# What each line of runner.toml must be. In `rewrite`, `headers` and `environment`, every value is text.
SHAPE = {
    'address': str, 'key': str, 'repos': [str], 'name': str, 'kind': str, 'root': str, 'room': int,
    'horae': int, 'agents': [str], 'rewrite': dict, 'headers': dict, 'environment': dict, 'pass_env': [str],
    'copy': dict,
}  # fmt: skip


def _wanted(name: str) -> tuple[str, str]:
    """What a line of this name must be, and how to write it: the words a person reads on the file's line."""
    kind = SHAPE[name]
    if isinstance(kind, list):
        return 'a list', f'in brackets, like {name} = ["text"]'
    if kind is dict:
        return 'a set of named values', f'as a table under its own heading, like [{name}]'
    if kind is int:
        return 'a whole number', f'without quotes, like {name} = 3'
    return 'text', f'between quotes, like {name} = "text"'


def _named(name: str, where: str) -> str:
    """The name of a line, in backquotes, when it is a plain word a person wrote. Else `where`, which says
    where the line stands without the name: a name that may be a key is never shown."""
    return f'`{name}`' if PLAIN_NAME.fullmatch(name) else where


def _unknown(path: Path, unknown: set[str]) -> str:
    """Names the lines Kairos does not know, but only the names a person wrote."""
    named = list(dict.fromkeys(_named(name, HIDDEN_LINE) for name in sorted(unknown)))
    took = 'it' if len(unknown) == 1 else 'them'
    return f'{path} has {", ".join(named)}, which Kairos does not know: take {took} out.'


def _shape(path: Path, told: dict[str, Any]) -> dict[str, Any]:
    """The lines of the kinds Kairos takes, each of its kind; the first that is not, in one sentence."""
    try:
        return only(told, SHAPE)
    except Refused as no:
        name = next((one for one in SHAPE if no.said.startswith(f'{one} ')), None)  # only() names its line
        if name is None:
            raise
        kind, how = _wanted(name)
        raise Refused(f'{path}: the line `{name}` must be {kind}, so write it {how}.') from None


def config_path() -> Path:
    return Path(os.environ.get('KAIROS_RUNNER', '~/.config/kairos/runner.toml')).expanduser()


# These look before anything is sent: the error of a library repeats what it could not send. And none of
# them says what it was given: it may be a key, or a piece of one, in the wrong place.


def a_key(text: str) -> str:
    key = text.strip()
    if not KEY.fullmatch(key):
        raise Refused(
            'That is not a key of Kairos. Copy it whole from the settings page: it starts with kairos_'
        )
    return key


def an_address(text: str) -> str:
    try:
        url = httpx.URL(text)
    except httpx.InvalidURL:
        url = httpx.URL('')
    if url.scheme not in ('http', 'https') or not url.host:
        raise Refused('The address of the factory must be like https://factory.example.com')
    return text.rstrip('/')


def a_variable(text: str) -> str:
    if not VARIABLE.fullmatch(text) or text.startswith('KAIROS_'):
        raise Refused(
            'pass_env takes the plain names of variables, like SSH_AUTH_SOCK, and never a Kairos one.'
        )
    return text


def a_header_name(text: str) -> str:
    if not HEADER.fullmatch(text) or KEY.fullmatch(text):
        raise Refused('A header is given by its name only, like X-Door. What goes in it is asked for.')
    return text


def a_header(name: str, value: str) -> str:
    value = value.strip()
    if not value or not value.isascii() or not value.isprintable():
        raise Refused(f'What was given for {_named(name, HIDDEN_HEADER)} cannot be sent. Copy it again.')
    return value


def holds_key(text: str, key: str) -> bool:
    """Is a piece of the key in the text? Only letters and digits are compared, on both sides, so a key
    broken up by dashes, spaces or line breaks is still found. Four in a row are a piece."""
    found = KEY.fullmatch(key)
    part = _letters(found[1] if found else key)
    said = _letters(text)
    return bool(part) and any(part[at : at + 4] in said for at in range(max(1, len(part) - 3)))


def without(text: str, key: str) -> str:
    """What another program said, unless a piece of the key is in it."""
    return '(not shown here, because the key is in it)' if holds_key(text, key) else text


def _letters(text: str) -> str:
    return re.sub(r'[^A-Za-z0-9]', '', text)


@dataclass(frozen=True)
class Config:
    """`repos`: which repositories may be worked on here, like github.com/me/*. `headers`: sent with every
    call, for a door in front of the hub. `environment`: given to the coding agent, like an API key.
    `pass_env`: names of variables of this machine's own environment that sessions are given too, such as
    SSH_AUTH_SOCK for a Mac that pushes over SSH. See `session_environment`. `copy`: per repository, the files
    git does not know that each new folder of a ticket gets. See `copies`."""

    address: str
    key: str = field(repr=False)
    repos: tuple[str, ...]
    name: str = ''
    kind: str = ''
    root: Path = field(default_factory=lambda: Path('~/kairos').expanduser())  # the home folder, when built
    room: int = 3
    horae: int = 1  # how many sessions on a schedule at once
    agents: tuple[str, ...] = ('claude-code',)  # which coding agents may work here
    # How this machine reaches a repository, when not by the address the project gives. The start of the
    # address as given, and what to use for it: "https://github.com/" = "git@github.com:"
    rewrite: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    environment: dict[str, str] = field(default_factory=dict, repr=False)
    pass_env: tuple[str, ...] = ()
    copy: dict[str, copies.Copy] = field(default_factory=dict)

    def allows(self, repo: str) -> bool:
        return allowed(repo, self.repos)

    def session_environment(self, environ: Mapping[str, str] | None = None) -> dict[str, str]:
        """What every session is given: SESSION_NAMES and `pass_env` from this machine's environment, then the
        values of `environment`. Every program the runner starts for a session takes this, and no other."""
        environ = os.environ if environ is None else environ
        names = (*SESSION_NAMES, *self.pass_env)
        return {**{name: environ[name] for name in names if name in environ}, **self.environment}


def read(path: Path) -> Config:
    if not path.is_file():
        raise Refused(f'This machine has not joined a factory: {path} is not there. Run `kairos join`.')
    try:
        told = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as problem:
        where = re.search(r'\(at [a-z0-9, ]+\)$', str(problem))
        raise Refused(f'{path} cannot be read {where[0] if where else ""}. Is a quote missing?') from None
    unknown = set(told) - set(Config.__dataclass_fields__)
    if 'show' in unknown:  # a line of an earlier version; any other is not named, as it may be a key
        raise Refused(f'{path} has a line `show`, which Kairos no longer knows. Take it out.')
    if unknown:
        raise Refused(_unknown(path, unknown))
    if not told.get('address') or not told.get('key'):
        raise Refused(f'{path} needs an address and a key.')
    told = _shape(path, told)
    try:
        for part in ('headers', 'environment', 'rewrite'):
            for name, value in told.get(part, {}).items():
                if not isinstance(value, str):  # the name of a header is shown only when it is a plain word
                    line = (
                        f'{_named(name, HIDDEN_HEADER)} in [{part}]'
                        if part == 'headers'
                        else f'a line in [{part}]'
                    )
                    raise Refused(f'{line} is not text: put what is after the = between quotes.')
        safe = {
            'address': an_address(told['address']),
            'key': a_key(told['key']),
            'headers': {a_header_name(k): a_header(k, v) for k, v in told.get('headers', {}).items()},
            'pass_env': tuple(a_variable(name) for name in told.get('pass_env', [])),
            'copy': copies.read(told.get('copy', {})),
        }
    except Refused as no:
        raise Refused(f'{path}: {no.said}') from None
    return Config(
        **{
            **told,
            **safe,
            'repos': tuple(told.get('repos', [])),
            'agents': tuple(told.get('agents', Config.agents)),
            'root': Path(told.get('root', '~/kairos')).expanduser(),
        }
    )


def write(
    path: Path, address: str, key: str, repos: list[str], headers: dict[str, str], root: Path | None = None
) -> None:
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
        '# How many of those may be sessions on a schedule, the Horae.',
        'horae = 1',
    ]
    if root is not None:
        lines += ['# The folder where the work is kept.', f'root = {say(str(root))}']
    if headers:
        lines += ['', '[headers]', *(f'{say(k)} = {say(v)}' for k, v in headers.items())]
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text('\n'.join(lines) + '\n')
