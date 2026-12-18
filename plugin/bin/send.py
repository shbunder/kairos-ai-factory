"""Sends files to the address that the tool upload_address gives. Needs nothing but Python.

    send.py ADDRESS docs FOLDER [--to design] [--only '*.md'] [--dry]
    send.py ADDRESS tickets FILE.json
    send.py ADDRESS picture FILE...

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
from typing import Any


def post(address: str, body: bytes, kind: str) -> Any:
    ask = urllib.request.Request(address, body, {'Content-Type': kind, 'User-Agent': 'kairos-send'})  # noqa: S310 - the owner's own address
    try:
        with urllib.request.urlopen(ask, timeout=120) as answer:  # noqa: S310
            return json.load(answer)
    except urllib.error.HTTPError as no:
        sys.exit(f'Not taken in: {no.read().decode(errors="replace")[:500]}')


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


def main() -> None:
    top = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    top.add_argument('address')
    top.add_argument('what', choices=['docs', 'tickets', 'picture'])
    top.add_argument('files', nargs='+', type=Path)
    top.add_argument('--to', default='')
    top.add_argument('--only', default='*.md')
    top.add_argument('--dry', action='store_true', help='only show what would be sent')
    args = top.parse_args()
    if args.what == 'picture':
        for file in args.files:
            send_picture(args.address, file)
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
        print(post(args.address, json.dumps(told).encode(), 'application/json'))


if __name__ == '__main__':
    main()
