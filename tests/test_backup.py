import tarfile
from pathlib import Path

import pytest
from conftest import AGENT

from kairos import bring, tickets, tickets_write
from kairos.backup import copy_to
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER


def test_a_copy_made_while_the_hub_runs_holds_everything(store: Store, project: str, tmp_path: Path) -> None:
    tickets_write.add(store, OWNER, project, 'Keep me', key='T-1')
    id = bring.picture(store, AGENT, project, 'a.png', 'image/png', b'picture')
    copy = copy_to(store.folder, tmp_path / 'copies', 3)
    assert copy.stat().st_mode & 0o77 == 0
    back = tmp_path / 'back'
    with tarfile.open(copy) as pack:
        pack.extractall(back, filter='data')
    again = Store(back)
    assert tickets.get(again, project, 'T-1')['title'] == 'Keep me'
    assert (again.files / id).read_bytes() == b'picture'
    again.close()


def test_only_the_newest_copies_stay(store: Store, tmp_path: Path) -> None:
    folder = tmp_path / 'copies'
    folder.mkdir()
    for day in ('2020-01-01', '2020-01-02', '2020-01-03'):
        (folder / f'kairos-{day}T000000.tar.gz').touch()
    (folder / 'something else').touch()
    newest = copy_to(store.folder, folder, 2)
    assert sorted(p.name for p in folder.iterdir()) == [
        'kairos-2020-01-03T000000.tar.gz',
        newest.name,
        'something else',
    ]


def test_no_hub_no_copy(tmp_path: Path) -> None:
    with pytest.raises(Refused, match='nothing to copy'):
        copy_to(tmp_path, tmp_path / 'copies', 2)
    assert not (tmp_path / 'copies').exists()
