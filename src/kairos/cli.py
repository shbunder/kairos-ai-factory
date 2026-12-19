"""The `kairos` command: the hub, a machine's runner, and keys."""

import argparse
import contextlib
import getpass
import signal
import sys
import threading
import warnings
from pathlib import Path
from typing import NoReturn

import uvicorn

from kairos.backup import copy_to
from kairos.errors import Refused
from kairos.hub import Server, make_hub
from kairos.runner import checks, config
from kairos.runner.agents import agents
from kairos.runner.connect import connect as connect_agents
from kairos.runner.run import Runner
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import make_key


def hub(args: argparse.Namespace) -> None:
    settings = Settings.from_environment()
    store = Store(settings.data)
    _first_key(store)
    told = uvicorn.Config(
        make_hub(settings, store), host=args.host, port=args.port, access_log=False, proxy_headers=True,
        timeout_graceful_shutdown=3,
    )  # fmt: skip
    server = Server(told, store)
    with contextlib.suppress(KeyboardInterrupt):
        server.run()
    if not server.started:
        sys.exit(3)  # so that systemd tries again


def _first_key(store: Store) -> None:
    """The very first start makes the owner's key and leaves it in a file only its owner can read."""
    if store.one("SELECT id FROM keys WHERE kind = 'owner' AND revoked = 0"):
        return
    path = store.folder / 'owner.key'
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(make_key(store, 'owner', 'owner') + '\n')
    print(f'kairos: your key to sign in is in {path}', flush=True)


def key(args: argparse.Namespace) -> None:
    """Straight in the hub's own data, so only somebody on the hub's machine can do this."""
    print(make_key(Store(Settings.from_environment().data), args.kind, args.name, args.project or None))


def join(args: argparse.Namespace) -> None:
    path = config.config_path()
    if path.exists() and not args.again:
        raise Refused(f'{path} is already there. Add --again to replace it.')
    address = config.an_address(args.address)
    names = [config.a_header_name(one) for one in args.header]
    secret = config.a_key(_asked("The machine's key, from Settings, Let a machine join"))
    headers = {name: config.a_header(name, _asked(f'What goes in the header {name}')) for name in names}
    config.write(path, address, secret, args.repo, headers)
    print(f'Written: {path}. Start with `kairos runner`.')
    if args.connect:
        _connect(address)
    else:
        print(
            'To let the sessions you open here yourself reach the factory too: make a key under Settings, '
            'Connect Claude Code, and run `kairos connect`.'
        )


def connect(args: argparse.Namespace) -> None:
    _connect(config.an_address(args.address or config.read(config.config_path()).address))


def read_key(args: argparse.Namespace) -> None:
    repo = checks.a_repo(args.repo)
    if args.remove:
        checks.keep(repo, '')
        print(f'This machine no longer has a read key for {repo}. End the key at GitHub too.')
        return
    key = checks.a_read_key(_asked(f'A key of GitHub that may only read {repo}'))
    checks.try_key(repo, key)
    path = checks.keep(repo, key)
    print(f'Kept in {path}, which only you can read. The runner here uses it from its next look on.')


def _asked(what: str) -> str:
    """Never from the command line: that stays in the shell's history, and every user here can read it."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().strip()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            return getpass.getpass(f'{what} (it does not show): ').strip()
    except getpass.GetPassWarning:
        raise Refused('This terminal would show the key. Give it as the input of the command.') from None
    except (EOFError, KeyboardInterrupt):
        raise Refused('Stopped: no key was given.') from None


def _connect(address: str) -> None:
    try:
        key = _asked('The key for Claude Code, from Settings, Connect Claude Code')
        connect_agents(address, key, agents())
    except KeyboardInterrupt:
        raise Refused('Stopped before Claude Code was connected: run `kairos connect` again.') from None
    print(f'Connected to {address}. Every session you open here from now on reaches the factory.')


def runner(_: argparse.Namespace) -> None:
    worker = Runner(config.read(config.config_path()))
    for how in (signal.SIGTERM, signal.SIGINT):
        signal.signal(how, lambda *_: worker.over.set())
    refused: list[Refused] = []

    def work() -> None:
        try:
            worker.run()
        except Refused as no:  # in a thread nothing would show it, and the exit would be 0
            refused.append(no)

    main = threading.Thread(target=work)
    main.start()
    while main.is_alive():
        main.join(0.5)
    if refused:
        raise refused[0]


def backup(args: argparse.Namespace) -> None:
    print(copy_to(Settings.from_environment().data, args.folder, args.keep))


class Commands(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """Without `message`: it repeats what was typed, and that may be a key."""
        self.print_usage(sys.stderr)
        self.exit(
            2, f'{self.prog}: that does not fit the line above. A key is never part of it: it is asked for.\n'
        )


def build() -> argparse.ArgumentParser:
    top = Commands(prog='kairos', description='An AI factory for software projects.')
    commands = top.add_subparsers(required=True)

    one = commands.add_parser('hub', help='run the factory itself')
    one.add_argument('--host', default='127.0.0.1')
    one.add_argument('--port', type=int, default=7450)
    one.set_defaults(do=hub)

    one = commands.add_parser('key', help="make a key, on the hub's machine")
    one.add_argument('kind', choices=['owner', 'machine', 'agent'])
    one.add_argument('name', help='what it is for; for a machine: a short id for it')
    one.add_argument('--project', help='an agent key for one project only')
    one.set_defaults(do=key)

    one = commands.add_parser('backup', help='copy everything the hub keeps, while it runs')
    one.add_argument('folder', type=Path)
    one.add_argument('--keep', type=int, default=14, help='how many copies to keep')
    one.set_defaults(do=backup)

    one = commands.add_parser('join', help="let this machine work for a factory; asks for the machine's key")
    one.add_argument('address', help='where the factory is, like https://factory.example.com')
    one.add_argument(
        '--repo', action='append', default=[], help='a repository it may work on: github.com/me/*'
    )
    one.add_argument(
        '--header', action='append', default=[], metavar='NAME',
        help='the name of a header sent with every call; what goes in it is asked for',
    )  # fmt: skip
    one.add_argument('--again', action='store_true', help='replace what was there')
    one.add_argument(
        '--connect',
        action='store_true',
        help='then also do what `kairos connect` does; asks for that key too',
    )
    one.set_defaults(do=join)

    one = commands.add_parser(
        'connect', help='let the sessions you open yourself on this machine reach the factory; asks for a key'
    )
    one.add_argument('address', nargs='?', help='where the factory is; left out, the one this machine joined')
    one.set_defaults(do=connect)

    one = commands.add_parser(
        'read-key', help='let this machine read the checks of a repository at GitHub; asks for a key'
    )
    one.add_argument('repo', help='the repository: github.com/me/thing')
    one.add_argument('--remove', action='store_true', help='forget the key that is here')
    one.set_defaults(do=read_key)

    one = commands.add_parser('runner', help='do the work on this machine')
    one.set_defaults(do=runner)
    return top


def main(argv: list[str] | None = None) -> None:
    args = build().parse_args(argv)
    try:
        args.do(args)
    except Refused as no:
        sys.exit(no.said)


if __name__ == '__main__':
    main()
