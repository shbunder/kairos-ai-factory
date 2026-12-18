"""The page's own files, under an address that changes when one of them does.

A browser, or a door in front of the hub, may keep a script for hours. It keeps it under its address, so a
new version has new addresses. The scripts and styles name each other by relative addresses and follow along.
"""

from hashlib import sha256
from pathlib import Path


def version(folder: Path) -> str:
    """Another one as soon as any file of the page has another name or content."""
    seen = sha256()
    for file in sorted(one for one in folder.rglob('*') if one.is_file()):
        seen.update(
            f'{file.relative_to(folder).as_posix()} {sha256(file.read_bytes()).hexdigest()}\n'.encode()
        )
    return seen.hexdigest()[:12]


def first(folder: Path, version: str) -> str:
    """The HTML everything starts from, pointing at the files of this version."""
    return (folder / 'index.html').read_text('utf-8').replace('"/web/', f'"/web/at/{version}/')
