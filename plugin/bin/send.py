"""Sends files to the address that the tool upload_address gives. Needs nothing but Python.

    send.py docs FOLDER [--to design] [--only '*.md'] < ADDRESS-FILE
    send.py tickets FILE.json < ADDRESS-FILE
    send.py picture FILE... < ADDRESS-FILE

The address holds a key, so it comes in as the input and never on the command line, which every user of
the machine can read. With --dry it only shows what would be sent, and needs no address.
docs: every Markdown file in the folder becomes a document, under the same path without its ending.
"""

import argparse
import fnmatch
import json
import mimetypes
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, NoReturn

ADDRESS = re.compile(r'https?://[\w.:\[\]-]+(/[\w./~-]*)?/api/agent/bring/[\w-]+', re.ASCII)
NEVER = 'The address goes in as the input, from a file, and never on the command line: it holds a key.'
LARGEST = (
    13 * 1024 * 1024
)  # the most a request body may be: the hub's LARGEST_BODY; a test keeps the two equal
CLOSED = (ConnectionResetError, BrokenPipeError)


class Words(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """Without `message`: it repeats what was typed, and that may be the address."""
        self.print_usage(sys.stderr)
        self.exit(2, f'That does not fit the line above. {NEVER}\n')


def the_address() -> str:
    given = '' if sys.stdin.isatty() else sys.stdin.buffer.read().decode('ascii', 'replace').strip()
    if not ADDRESS.fullmatch(given):
        sys.exit(f'The input is not an address from the tool upload_address. {NEVER}')
    return given


def post(address: str, body: bytes, kind: str) -> Any:
    ask = urllib.request.Request(address, body, {'Content-Type': kind, 'User-Agent': 'kairos-send'})  # noqa: S310 - the owner's own address
    try:
        with urllib.request.urlopen(ask, timeout=120) as answer:  # noqa: S310
            return json.load(answer)
    except urllib.error.HTTPError as no:
        if no.code == 413:
            too_large()
        said = no.read().decode(errors='replace').replace(address.split('/bring/')[1].split('/')[0], '...')
        sys.exit(f'Not taken in: {said[:500]}')
    except urllib.error.URLError as no:
        if isinstance(no.reason, CLOSED):
            closed(body, no.reason)
        sys.exit(f'The factory cannot be reached: {no.reason}')
    except CLOSED as no:  # the same, when urllib does not wrap it
        closed(body, no)


def closed(body: bytes, reason: object) -> NoReturn:
    """The factory closes a body over its size before all of it is sent, and the answer is lost on the way."""
    if len(body) > LARGEST:
        too_large()
    sys.exit(f'The factory closed the connection during the upload: {reason}')


def too_large() -> NoReturn:
    sys.exit(f'That is too large: the factory takes at most {LARGEST // (1024 * 1024)} MiB in one upload.')


def name(path: Path) -> str:
    """How a file is called in the factory: letters, digits, dots and dashes only."""
    parts = [re.sub(r'[^\w.-]+', '-', part).strip('-._') for part in path.with_suffix('').parts]
    return '/'.join(part for part in parts if part)


def documents(folder: Path, to: str, only: str) -> list[dict[str, str]]:
    files = [folder] if folder.is_file() else sorted(folder.rglob('*'))
    root = folder.parent if folder.is_file() else folder
    out = []
    for file in files:
        short = file.relative_to(root)
        if (
            file.is_file()
            and fnmatch.fnmatch(file.name, only)
            and not any(p.startswith('.') for p in short.parts)
        ):
            path = '/'.join(part for part in (to.strip('/'), name(short)) if part)
            out.append({'path': path, 'body': file.read_text(encoding='utf-8')})
    return out


def send_picture(address: str, file: Path) -> None:
    mark = uuid.uuid4().hex
    kind = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
    head = (
        f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{name(file)}"\r\n'
        f'Content-Type: {kind}\r\n\r\n'
    )
    body = head.encode() + file.read_bytes() + f'\r\n--{mark}--\r\n'.encode()
    answer = post(f'{address}/picture', body, f'multipart/form-data; boundary={mark}')
    print(f'{file}: {answer["id"]}')


def there(files: list[Path], folders: bool) -> None:
    """Before anything is sent, so that a wrong name does not leave half of it there."""
    for file in files:
        if not (file.is_file() or (folders and file.is_dir())):
            shown = 'What was given' if 'kairos_' in str(file) else file  # it may be a key
            kind = 'file or folder' if folders else 'file'
            sys.exit(f'{shown} is not a {kind} that is there: look at the name, and run this again.')


def main() -> None:
    top = Words(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    top.add_argument('what', choices=['docs', 'tickets', 'picture'])
    top.add_argument('files', nargs='+', type=Path)
    top.add_argument('--to', default='')
    top.add_argument('--only', default='*.md')
    top.add_argument('--dry', action='store_true', help='only show what would be sent')
    if any('/api/agent/bring/' in word or 'kairos_upload_' in word for word in sys.argv[1:]):
        top.error('')
    args = top.parse_args()
    there(args.files, folders=args.what == 'docs')
    if args.what == 'picture':
        address = '' if args.dry else the_address()
        for file in args.files:
            print(file) if args.dry else send_picture(address, file)
        return
    if args.what == 'docs':
        told = {'docs': [doc for folder in args.files for doc in documents(folder, args.to, args.only)]}
        for doc in told['docs']:
            print(f'{doc["path"]}  ({len(doc["body"])} characters)')
    else:
        told = {
            'tickets': [one for file in args.files for one in json.loads(file.read_text(encoding='utf-8'))]
        }
        print(f'{len(told["tickets"])} tickets')
    if not args.dry:
        print(post(the_address(), json.dumps(told).encode(), 'application/json'))


if __name__ == '__main__':
    main()
