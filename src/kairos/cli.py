"""The `kairos` command: the hub, a machine's runner, and keys."""

import argparse
import contextlib
import signal
import sys
import threading
from pathlib import Path

import uvicorn

from kairos.backup import copy_to
from kairos.errors import Refused
from kairos.hub import Server, make_hub
from kairos.runner import config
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
    secret = args.key or sys.stdin.readline().strip()
    headers = dict(one.split('=', 1) for one in args.header)
    config.write(path, args.address, secret, args.repo, headers)
    print(f'Written: {path}. Start with `kairos runner`.')


def runner(_: argparse.Namespace) -> None:
    worker = Runner(config.read(config.config_path()))
    for how in (signal.SIGTERM, signal.SIGINT):
        signal.signal(how, lambda *_: worker.over.set())
    main = threading.Thread(target=worker.run)
    main.start()
    while main.is_alive():
        main.join(0.5)


def backup(args: argparse.Namespace) -> None:
    print(copy_to(Settings.from_environment().data, args.folder, args.keep))


def build() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog='kairos', description='An AI factory for software projects.')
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

    one = commands.add_parser('join', help='let this machine work for a factory')
    one.add_argument('address', help='where the factory is, like https://factory.example.com')
    one.add_argument('--key', help="the machine's key; left out, it is read from the input")
    one.add_argument(
        '--repo', action='append', default=[], help='a repository it may work on: github.com/me/*'
    )
    one.add_argument('--header', action='append', default=[], help='sent with every call: Name=value')
    one.add_argument('--again', action='store_true', help='replace what was there')
    one.set_defaults(do=join)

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
