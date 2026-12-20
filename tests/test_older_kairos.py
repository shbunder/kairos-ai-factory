"""A Kairos from before the time of a ticket was kept still reads and writes a database this one wrote.

0.2.288 is commit 8acae4b of this repository. Its source is taken from the history into a folder of the test's
own, and run as a program of its own, with its own `kairos` on the path. It adds, changes and ends sessions in
a database that this one wrote, and this one then reads what it wrote. Skipped, with the reason, where git or
that commit is not there.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

import kairos
from kairos import clock
from kairos.store import Store

OLDER = '8acae4b'  # 0.2.288: the build before the time of a ticket was kept

# What the older Kairos does, in its own words: it reads the sessions, then changes them and adds one.
PROGRAM = """
import json
import sys
from pathlib import Path

import kairos
from kairos.store import Store

assert kairos.__file__.startswith(sys.argv[2]), kairos.__file__  # the older one, not this one
store = Store(Path(sys.argv[1]))
seen = [dict(row) for row in store.all('SELECT id, state FROM sessions ORDER BY id')]
store.set('sessions', {'id': 's1'}, state='waiting', waiting='a question', updated=20.0)
store.add(
    'sessions', id='s3', project='thing', ticket='T-1', machine='box', role='builder',
    state='starting', started=21.0, updated=21.0, ours=1,
)
store.set('sessions', {'id': 's3'}, state='ended', updated=22.0)
store.put(
    'sessions', ('id',), id='s2', project='thing', ticket='T-1', machine='box', role='builder',
    state='ended', started=5.0, updated=23.0, ours=1,
)
store.close()
print(json.dumps(seen))
"""


def older_source(folder: Path) -> Path:
    """The source of 0.2.288 in `folder`, from this repository's history; skips where that is not there."""
    if shutil.which('git') is None:
        pytest.skip('git is not here, so the older Kairos cannot be taken from the history')
    repo = Path(kairos.__file__).parents[2]
    known = subprocess.run(
        ['git', '-C', str(repo), 'cat-file', '-e', f'{OLDER}^{{commit}}'], capture_output=True, check=False
    )
    if known.returncode != 0:
        pytest.skip(f'this clone has no commit {OLDER}, the build before the time was kept')
    archive = subprocess.run(
        ['git', '-C', str(repo), 'archive', OLDER, 'src/kairos'], capture_output=True, check=True
    )
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        tar.extractall(folder, filter='data')
    return folder / 'src'


def test_an_older_kairos_reads_and_writes_what_this_one_wrote(tmp_path: Path) -> None:
    src = older_source(tmp_path / 'older')
    data = tmp_path / 'data'
    store = Store(data)
    store.add('sessions', id='s1', project='thing', ticket='T-1', machine='box', role='builder',
              state='working', started=1.0, updated=1.0, ours=1)  # fmt: skip
    store.add('sessions', id='s2', project='thing', ticket='T-1', machine='box', role='builder',
              state='queued', started=2.0, updated=2.0, ours=1)  # fmt: skip
    store.close()

    env = {**os.environ, 'PYTHONPATH': str(src)}
    run = subprocess.run(
        [sys.executable, '-c', PROGRAM, str(data), str(src)],
        capture_output=True, text=True, timeout=120, env=env, check=False,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout.strip().splitlines()[-1]) == [
        {'id': 's1', 'state': 'working'},
        {'id': 's2', 'state': 'queued'},
    ]

    store = Store(data)
    try:
        states = {row['id']: row['state'] for row in store.all('SELECT id, state FROM sessions')}
        assert states == {'s1': 'waiting', 's2': 'ended', 's3': 'ended'}
        assert (
            clock.of_ticket(store, 'thing', 'T-1')['running'] is True
        )  # s1 waits, and its time still counts
    finally:
        store.close()
