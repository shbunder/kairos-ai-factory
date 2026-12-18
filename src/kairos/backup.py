"""A copy of everything the hub keeps, in one file, made while it runs."""

import os
import sqlite3
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from kairos.errors import Refused


def copy_to(data: Path, folder: Path, keep: int) -> Path:
    """The newest `keep` copies stay. A copy is checked before an old one goes."""
    source = data / 'kairos.sqlite'
    if not source.is_file():
        raise Refused(f'There is nothing to copy in {data}.')
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / f'kairos-{datetime.now(UTC):%Y-%m-%dT%H%M%S}.tar.gz'
    with tempfile.TemporaryDirectory(dir=folder) as work:
        database = Path(work) / 'kairos.sqlite'
        old, new = sqlite3.connect(source), sqlite3.connect(database)
        try:
            old.backup(new)
            if (said := new.execute('PRAGMA integrity_check').fetchone()[0]) != 'ok':
                raise Refused(f'The copy is not sound: {said}')
        finally:
            new.close()
            old.close()
        half = Path(work) / 'half.tar.gz'
        with tarfile.open(half, 'w:gz') as pack:
            pack.add(database, 'kairos.sqlite')
            pack.add(data / 'files', 'files')
        half.chmod(0o600)
        os.replace(half, target)
    for extra in sorted(folder.glob('kairos-*.tar.gz'))[:-keep]:
        extra.unlink()
    return target
