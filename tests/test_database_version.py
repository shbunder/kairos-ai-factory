"""A database is opened by this version only when the version before it, or this one, last opened it. What an
earlier version had and this one does not is taken out when it opens, with its rows kept. A database of an
older version is refused at the start, in one sentence, and nothing is written to it."""

import hashlib
from pathlib import Path

import pytest

from kairos import address
from kairos.errors import Refused
from kairos.store import FROM, NOW, OLDER, Store, now


def _digest(folder: Path) -> dict[str, str]:
    return {
        one.name: hashlib.sha256(one.read_bytes()).hexdigest() for one in folder.iterdir() if one.is_file()
    }


def _columns(store: Store, table: str) -> set[str]:
    return {row['name'] for row in store.all(f'PRAGMA table_info("{table}")')}


def test_a_database_of_the_version_before_opens_with_everything_on_it(tmp_path: Path) -> None:
    store = Store(tmp_path / 'data')
    store.add('projects', id='mine', name='Mine', repo='github.com/me/mine', created=now(), settings='{}')
    store.add(
        'tickets',
        project='mine',
        key='T-1',
        title='One',
        state='ready',
        position=1,
        created=now(),
        updated=now(),
    )
    store.add(
        'lead_questions', id='q1', project='mine', asker='Bob', question='Which?', read_hash='x', at=now()
    )
    store.run(f'PRAGMA user_version = {address.DONE}')
    # What the version before left behind, and this one does not know: a column with no default, and an index.
    store.run("ALTER TABLE lead_questions ADD COLUMN retired TEXT NOT NULL DEFAULT ''")
    store.run('CREATE INDEX retired_by_project ON lead_questions (project, retired)')
    store.close()

    store = Store(tmp_path / 'data')
    assert store.one('PRAGMA user_version') == {'user_version': NOW}
    assert 'retired' not in _columns(store, 'lead_questions')
    assert store.one("SELECT name FROM sqlite_master WHERE name = 'retired_by_project'") is None
    assert store.one('SELECT question FROM lead_questions WHERE id = ?', 'q1') == {'question': 'Which?'}
    assert store.one('SELECT title FROM tickets WHERE key = ?', 'T-1') == {'title': 'One'}
    store.add(
        'lead_questions', id='q2', project='mine', asker='Ann', question='Why?', read_hash='y', at=now()
    )
    store.close()

    store = Store(tmp_path / 'data')  # a start of this version again keeps what it wrote
    assert store.all('SELECT id FROM lead_questions ORDER BY id') == [{'id': 'q1'}, {'id': 'q2'}]
    store.close()


def test_a_database_of_this_version_is_not_looked_at_again(tmp_path: Path) -> None:
    Store(tmp_path / 'data').close()
    store = Store(tmp_path / 'data')
    store.run("ALTER TABLE lead_questions ADD COLUMN kept TEXT NOT NULL DEFAULT ''")
    store.close()

    store = Store(tmp_path / 'data')
    assert 'kept' in _columns(store, 'lead_questions')
    store.close()


def test_an_older_database_is_refused_in_one_sentence_and_nothing_is_written_to_it(tmp_path: Path) -> None:
    folder = tmp_path / 'data'
    store = Store(folder)
    store.add('projects', id='mine', name='Mine', repo='github.com/me/mine', created=now(), settings='{}')
    store.run('PRAGMA user_version = 0')
    store.close()
    before = _digest(folder)

    with pytest.raises(Refused) as refused:
        Store(folder)
    assert refused.value.said == OLDER
    assert OLDER.endswith('.') and '. ' not in OLDER  # one sentence
    assert FROM in OLDER
    assert _digest(folder) == before  # no table, no index and no version is written


def test_install_md_says_from_which_version_an_update_can_start() -> None:
    install = (Path(__file__).parent.parent / 'docs' / 'install.md').read_text()
    assert FROM in install
