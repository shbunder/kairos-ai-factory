"""Everything Kairos keeps, in one SQLite file.

One connection, one lock: writes are small and rare. Whatever changes announces its topic, so an
open screen knows what to fetch again.
"""

import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from kairos import address, clock

type Row = dict[str, Any]

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, about TEXT NOT NULL DEFAULT '', repo TEXT NOT NULL DEFAULT '',
  settings TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tickets (
  project TEXT NOT NULL, key TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
  done_when TEXT NOT NULL DEFAULT '', type TEXT NOT NULL DEFAULT 'story', state TEXT NOT NULL,
  milestone TEXT NOT NULL DEFAULT '', area TEXT NOT NULL DEFAULT '', priority INTEGER NOT NULL DEFAULT 3,
  blocked_by TEXT NOT NULL DEFAULT '[]', session TEXT, branch TEXT NOT NULL DEFAULT '',
  position REAL NOT NULL, version INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL, updated REAL NOT NULL,
  PRIMARY KEY (project, key));
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY, project TEXT NOT NULL, ticket TEXT, kind TEXT NOT NULL, text TEXT NOT NULL,
  by TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS activity_by_project ON activity (project, id);
CREATE INDEX IF NOT EXISTS activity_by_ticket ON activity (project, ticket, id);
CREATE TABLE IF NOT EXISTS docs (
  project TEXT NOT NULL, path TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
  version INTEGER NOT NULL, by TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY (project, path));
CREATE TABLE IF NOT EXISTS doc_versions (
  project TEXT NOT NULL, path TEXT NOT NULL, version INTEGER NOT NULL, title TEXT NOT NULL,
  body TEXT NOT NULL, by TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (project, path, version));
CREATE TABLE IF NOT EXISTS screens (
  project TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL,
  settings TEXT NOT NULL DEFAULT '{}', content TEXT NOT NULL DEFAULT '', position REAL NOT NULL,
  updated REAL NOT NULL, PRIMARY KEY (project, id));
CREATE TABLE IF NOT EXISTS screen_entries (
  project TEXT NOT NULL, screen TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY (project, screen, id));
CREATE TABLE IF NOT EXISTS files (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, name TEXT NOT NULL, type TEXT NOT NULL, size INTEGER NOT NULL,
  by TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS asks (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, ticket TEXT, session TEXT, kind TEXT NOT NULL,
  question TEXT NOT NULL, advice TEXT NOT NULL DEFAULT '', options TEXT NOT NULL DEFAULT '[]',
  answer TEXT, by TEXT NOT NULL, at REAL NOT NULL, answered REAL);
CREATE TABLE IF NOT EXISTS machines (
  id TEXT PRIMARY KEY, seen REAL NOT NULL DEFAULT 0, report TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, project TEXT, ticket TEXT, machine TEXT NOT NULL, role TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, waiting TEXT NOT NULL DEFAULT '',
  folder TEXT NOT NULL DEFAULT '', branch TEXT NOT NULL DEFAULT '', ours INTEGER NOT NULL DEFAULT 0,
  said TEXT NOT NULL DEFAULT '', cost REAL NOT NULL DEFAULT 0, started REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX IF NOT EXISTS sessions_by_ticket ON sessions (project, ticket);
CREATE TABLE IF NOT EXISTS session_log (
  id INTEGER PRIMARY KEY, session TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS log_by_session ON session_log (session, id);
-- The turns of a session whose cost the hub has counted, by mark: a report told again adds nothing.
CREATE TABLE IF NOT EXISTS session_costs (
  session TEXT NOT NULL, mark TEXT NOT NULL, PRIMARY KEY (session, mark));
CREATE TABLE IF NOT EXISTS branches (
  project TEXT NOT NULL, machine TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL, seen REAL NOT NULL,
  PRIMARY KEY (project, machine, name));
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, machine TEXT NOT NULL, kind TEXT NOT NULL, session TEXT, payload TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'waiting', error TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
  taken REAL, finished REAL);
CREATE INDEX IF NOT EXISTS jobs_by_session ON jobs (session);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, project TEXT NOT NULL, who TEXT NOT NULL, text TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS keys (
  id TEXT PRIMARY KEY, hash TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, name TEXT NOT NULL, project TEXT,
  session TEXT, created REAL NOT NULL, used REAL, revoked INTEGER NOT NULL DEFAULT 0, expires REAL);
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY, address TEXT NOT NULL UNIQUE, name TEXT NOT NULL, invited REAL NOT NULL, seen REAL,
  ended REAL);
CREATE TABLE IF NOT EXISTS members (
  project TEXT NOT NULL, person TEXT NOT NULL, role TEXT NOT NULL, added REAL NOT NULL,
  PRIMARY KEY (project, person));
CREATE TABLE IF NOT EXISTS marks (
  project TEXT NOT NULL, name TEXT NOT NULL, value REAL NOT NULL, PRIMARY KEY (project, name));
CREATE TABLE IF NOT EXISTS decisions (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, ticket TEXT, session TEXT, kind TEXT NOT NULL DEFAULT '',
  what TEXT NOT NULL, why TEXT NOT NULL, options TEXT NOT NULL DEFAULT '[]', by_kind TEXT NOT NULL,
  by_id TEXT NOT NULL, by_name TEXT NOT NULL, sent TEXT NOT NULL DEFAULT '', ask TEXT, at REAL NOT NULL,
  overturned REAL, instead TEXT NOT NULL DEFAULT '', told INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS decisions_by_project ON decisions (project, at);
CREATE TABLE IF NOT EXISTS schedule (
  project TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, every TEXT NOT NULL,
  day INTEGER NOT NULL, at TEXT NOT NULL, zone TEXT NOT NULL, machine TEXT NOT NULL, minutes INTEGER NOT NULL,
  cost REAL NOT NULL, due REAL NOT NULL, made REAL NOT NULL, PRIMARY KEY (project, id));
CREATE TABLE IF NOT EXISTS lead_questions (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, lead TEXT NOT NULL, person TEXT NOT NULL,
  asker TEXT NOT NULL, asker_lead TEXT NOT NULL, question TEXT NOT NULL,
  read_hash TEXT NOT NULL, woke INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL,
  told REAL, answer TEXT, answered REAL);  -- told: when it was put to the orchestrator; NULL while it waits
CREATE INDEX IF NOT EXISTS lead_questions_by_person ON lead_questions (project, person, at);
CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, challenger TEXT NOT NULL, kind TEXT NOT NULL,
  words TEXT NOT NULL, at REAL NOT NULL, woke INTEGER NOT NULL DEFAULT 0,
  told REAL);  -- what a challenger said, for the orchestrator; told: when put to it, NULL while it waits
CREATE INDEX IF NOT EXISTS findings_by_project ON findings (project, told);
CREATE VIRTUAL TABLE IF NOT EXISTS search
  USING fts5 (project UNINDEXED, kind UNINDEXED, ref UNINDEXED, title, body);
"""

# What a newer version added to tables that an older one already made.
GROWN = (
    # What a gate covered, in an earlier version. Only `tickets_gate.end_gates` reads it, and empties it.
    ('tickets', 'covers', "TEXT NOT NULL DEFAULT '[]'"),
    ('tickets', 'assignee', "TEXT NOT NULL DEFAULT ''"),
    # Builder starts the owner allowed on this ticket on top of the project's most: each Go on adds the most.
    ('tickets', 'room', 'INTEGER NOT NULL DEFAULT 0'),
    # The owner said Stop at the most: nothing starts on it until the owner or the orchestrator takes it up.
    ('tickets', 'stopped', 'INTEGER NOT NULL DEFAULT 0'),
    # Wake-ups of this builder by a message after its end: each one is a builder start on its ticket.
    ('sessions', 'wakes', 'INTEGER NOT NULL DEFAULT 0'),
    # Why it did not close when a session last tried, and as which state: see proven.py.
    ('tickets', 'unproven', "TEXT NOT NULL DEFAULT '{}'"),
    # What a review sent the ticket back with: the commits its machines saw, and what it asked. Empty: none.
    ('tickets', 'sent_back', "TEXT NOT NULL DEFAULT '{}'"),
    # When it was removed; 0: it is there. It can be brought back.
    ('screens', 'removed', 'REAL NOT NULL DEFAULT 0'),
    # The share of the pie the owner gave this project, in percent: all of them together make 100. NULL: none
    # was given yet (a project from before shares), and it shares what the others do not have
    # (kairos/shares.py).
    ('projects', 'share', 'REAL'),
    # Where the agent's own app shows a session, and the name it has there.
    ('sessions', 'address', "TEXT NOT NULL DEFAULT ''"),
    ('sessions', 'seen_as', "TEXT NOT NULL DEFAULT ''"),
    # The tickets a session opened by hand had before, as project/key.
    ('sessions', 'earlier', "TEXT NOT NULL DEFAULT '[]'"),
    # Its work goes on, or may go on, outside its machine. Only its runner says when that is over.
    ('sessions', 'away', 'INTEGER NOT NULL DEFAULT 0'),
    # When one opened by hand last told its own state, by the clock of its machine.
    ('sessions', 'told_at', 'REAL NOT NULL DEFAULT 0'),
    # The kind of key behind it: a name alone does not say who speaks.
    ('asks', 'speaker', "TEXT NOT NULL DEFAULT ''"),
    ('activity', 'speaker', "TEXT NOT NULL DEFAULT ''"),
    # What whoever did it typed, apart from the text around it; and the question that was answered.
    ('activity', 'words', "TEXT NOT NULL DEFAULT ''"),
    ('activity', 'ask', 'TEXT'),
    # The names `text` was put together from, by label. Somebody chose each of them: see spoken.py.
    ('activity', 'names', "TEXT NOT NULL DEFAULT '{}'"),
    # Which sentence of spoken.SAYS a question of Kairos itself is.
    ('asks', 'says', "TEXT NOT NULL DEFAULT 'ask'"),
    # The option of a question that is advised, and why the last answer was taken back: see asks.py.
    ('asks', 'advised', "TEXT NOT NULL DEFAULT ''"),
    ('asks', 'refused', "TEXT NOT NULL DEFAULT ''"),
    # 1: a member of the project may answer it too. What is the owner's to decide stays 0.
    ('asks', 'members', 'INTEGER NOT NULL DEFAULT 0'),
    # What each option means, in the order of `options`: one sentence under its label on the card.
    ('asks', 'explains', "TEXT NOT NULL DEFAULT '[]'"),
    # On its way: the job that brings the answer: see on_its_way in floor/orchestrator.py.
    # `waits` is no longer read or written.
    ('asks', 'job', "TEXT NOT NULL DEFAULT ''"),
    # The number the owner names a question by, counted in its project; 0: from before questions had one.
    ('asks', 'number', 'INTEGER NOT NULL DEFAULT 0'),
    # What the owner does by hand when they pick an option, in the order of `options`; '' where nothing.
    ('asks', 'steps', "TEXT NOT NULL DEFAULT '[]'"),
    ('asks', 'waits', "TEXT NOT NULL DEFAULT ''"),
    # Who said what in it: see spoken.py.
    ('messages', 'entries', "TEXT NOT NULL DEFAULT '[]'"),
    # What somebody said in it: see hearing.py.
    ('jobs', 'entries', "TEXT NOT NULL DEFAULT 'null'"),
    # The job that brings it to the orchestrator.
    ('messages', 'job', "TEXT NOT NULL DEFAULT ''"),
    # Whether an answer went on its way to a session. What is older than this counts as told.
    ('asks', 'told', 'INTEGER NOT NULL DEFAULT 1'),
    # Who answered, and who said a line to a session. Empty on what is older than that.
    ('asks', 'answered_by', "TEXT NOT NULL DEFAULT ''"),
    ('session_log', 'by', "TEXT NOT NULL DEFAULT ''"),
    # What the agent's own record of the conversation knows this line by. The last one says how far Kairos
    # was told. Empty on what is older than that, and on what is in no such record.
    ('session_log', 'mark', "TEXT NOT NULL DEFAULT ''"),
    # `member` or `guest` when somebody the owner invited did this; empty otherwise.
    ('asks', 'invited', "TEXT NOT NULL DEFAULT ''"),
    ('activity', 'invited', "TEXT NOT NULL DEFAULT ''"),
    # The key an upload address was made with. It ends with that one.
    ('keys', 'made_with', 'TEXT'),
    # Whose key it is: somebody the owner invited. Empty, as on every key from before this: the owner's.
    ('keys', 'person', "TEXT NOT NULL DEFAULT ''"),
    # Whoever was behind its start, beside the owner. Its machine's owner is behind it too: see who.py.
    ('sessions', 'people', "TEXT NOT NULL DEFAULT '[]'"),
    # Of one opened by hand: whose key it took its ticket with. Empty: the owner's. NULL: not known.
    ('sessions', 'person', 'TEXT'),
    # Empty: a session of the orchestrator. NULL: a worker, or opened by hand.
    ('sessions', 'lead_of', 'TEXT'),
    # Of one on a schedule: which line of that list it is, and what it may use: `minutes`, `cost`, and
    # `reached` once it used all of one. NULL: it is not on a schedule.
    ('sessions', 'schedule', 'TEXT'),
    ('sessions', 'most', "TEXT NOT NULL DEFAULT '{}'"),
    # Of a failed session: why, as one word the hub acts on (see FAILED_FOR in floor/sessions.py).
    # Empty: it did not fail.
    ('sessions', 'failed_for', "TEXT NOT NULL DEFAULT ''"),
    # The session on a schedule that added it.
    ('tickets', 'found_by', "TEXT NOT NULL DEFAULT ''"),
    # Of a line of the schedule. `look`: what its session looks for, beside its role. `findings`: the most
    # one session of it adds. `days`: after so many a finding of it that nobody took up is given up; 0 is
    # never. `by`: who put it there. `again`: sessions that failed before this moment no longer count.
    ('schedule', 'look', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'findings', 'INTEGER NOT NULL DEFAULT 1'),
    ('schedule', 'days', 'INTEGER NOT NULL DEFAULT 7'),
    ('schedule', 'by', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'again', 'REAL NOT NULL DEFAULT 0'),
    # Always the orchestrator today. An earlier version had more agents to talk to.
    ('messages', 'lead', "TEXT NOT NULL DEFAULT 'orchestrator'"),
    # And of whom: somebody the owner invited. Empty, as all from before this: the owner.
    ('messages', 'person', "TEXT NOT NULL DEFAULT ''"),
    # What a ticket needs of a machine, as plain words: its own, in place of its area's. Empty: none.
    ('tickets', 'needs', "TEXT NOT NULL DEFAULT '[]'"),
)

JSON_FIELDS = {
    'blocked_by',
    'needs',
    'covers',
    'data',
    'earlier',
    'entries',
    'explains',
    'most',
    'names',
    'options',
    'payload',
    'people',
    'report',
    'sent_back',
    'settings',
    'steps',
    'unproven',
}


def now() -> float:
    return time.time()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _read(row: sqlite3.Row) -> Row:
    return {name: json.loads(row[name]) if name in JSON_FIELDS else row[name] for name in row.keys()}  # noqa: SIM118 - a sqlite3.Row iterates over its values


def _write(name: str, value: Any) -> Any:
    return json.dumps(value, ensure_ascii=False) if name in JSON_FIELDS else value


class Store:
    """The database, and who to tell when something in it changes."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder = folder
        self.files = folder / 'files'
        self.files.mkdir(exist_ok=True)
        self._lock = threading.RLock()
        self._depth = 0
        self._db = sqlite3.connect(folder / 'kairos.sqlite', check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.execute('PRAGMA synchronous=NORMAL')
        self._db.executescript(SCHEMA + clock.SCHEMA)
        for table, column, kind in GROWN:
            if column not in {row['name'] for row in self._db.execute(f'PRAGMA table_info({table})')}:
                self._db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {kind}')
        address.clean(self._db)
        self._changed = threading.Condition()
        self._news: list[tuple[int, str, str]] = []
        self._count = 0
        self.over = False  # the hub stops: nobody waits for a change any more

    @contextmanager
    def change(self) -> Generator[None]:
        """Everything inside happens, or nothing does. May be nested: then what is inside is undone on its own
        when it fails, and the change around it goes on, unless the failure goes on too."""
        with self._lock:
            outer = self._depth == 0
            point = f'change{self._depth}'
            if outer:
                self._db.execute('BEGIN IMMEDIATE')
            else:
                self._db.execute(f'SAVEPOINT {point}')
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                # A full disk makes SQLite roll the whole transaction back by itself: nothing is left to undo.
                if self._db.in_transaction:
                    if outer:
                        self._db.execute('ROLLBACK')
                    else:
                        self._db.execute(f'ROLLBACK TO {point}')
                        self._db.execute(f'RELEASE {point}')
                raise
            self._depth -= 1
            if outer:
                self._db.execute('COMMIT')
            else:
                self._db.execute(f'RELEASE {point}')

    def changing(self) -> bool:
        """Whether a change is open, so that a write made now is not alone in its transaction."""
        return self._depth > 0

    def standing(self) -> bool:
        """Whether the transaction still stands: a full disk may roll it back under a failing statement."""
        return self._db.in_transaction

    def run(self, sql: str, *values: Any) -> int:
        """How many rows it changed."""
        with self._lock:
            return self._db.execute(sql, values).rowcount

    def all(self, sql: str, *values: Any) -> list[Row]:
        with self._lock:
            return [_read(row) for row in self._db.execute(sql, values).fetchall()]

    def one(self, sql: str, *values: Any) -> Row | None:
        with self._lock:
            row = self._db.execute(sql, values).fetchone()
        return _read(row) if row else None

    def _watched[T](self, table: str, where: str, values: tuple[Any, ...], write: Callable[[], T]) -> T:
        """A write to a table. A session's goes through `clock.around`, which keeps its times."""
        return clock.around(self, where, values, write) if table == 'sessions' else write()

    def add(self, table: str, **fields: Any) -> int:
        names = ', '.join(fields)
        marks = ', '.join('?' * len(fields))

        def write() -> int:
            with self._lock:
                done = self._db.execute(
                    f'INSERT INTO {table} ({names}) VALUES ({marks})',  # noqa: S608 - names come from the code
                    [_write(name, value) for name, value in fields.items()],
                )
                return done.lastrowid or 0

        return self._watched(table, 'id = ?', (fields.get('id'),), write)

    def put(self, table: str, keys: Iterable[str], **fields: Any) -> None:
        """Adds the row, or changes the one with these keys."""
        keys = tuple(keys)
        names = ', '.join(fields)
        marks = ', '.join('?' * len(fields))
        changes = ', '.join(f'{name} = excluded.{name}' for name in fields if name not in keys)

        def write() -> None:
            with self._lock:
                self._db.execute(
                    f'INSERT INTO {table} ({names}) VALUES ({marks}) '  # noqa: S608 - names come from the code
                    f'ON CONFLICT ({", ".join(keys)}) DO UPDATE SET {changes}',
                    [_write(name, value) for name, value in fields.items()],
                )

        self._watched(
            table, ' AND '.join(f'{key} = ?' for key in keys), tuple(fields.get(k) for k in keys), write
        )

    def set(self, table: str, where: Row, **fields: Any) -> int:
        changes = ', '.join(f'{name} = ?' for name in fields)
        which = ' AND '.join(f'{name} = ?' for name in where)

        def write() -> int:
            return self.run(
                f'UPDATE {table} SET {changes} WHERE {which}',  # noqa: S608 - names come from the code
                *[_write(name, value) for name, value in fields.items()],
                *where.values(),
            )

        return self._watched(table, which, tuple(where.values()), write)

    def index(self, project: str, kind: str, ref: str, title: str, body: str) -> None:
        self.run('DELETE FROM search WHERE project = ? AND kind = ? AND ref = ?', project, kind, ref)
        self.add('search', project=project, kind=kind, ref=ref, title=title, body=body)

    def tell(self, project: str, topic: str) -> None:
        """Something about this topic changed in this project ('' for the whole factory)."""
        with self._changed:
            self._count += 1
            self._news = [*self._news[-199:], (self._count, project, topic)]
            self._changed.notify_all()

    @property
    def count(self) -> int:
        with self._changed:
            return self._count

    def news(self, after: int, wait: float) -> tuple[int, list[tuple[str, str]]]:
        """What changed since `after`; waits for the first change. More than the list holds: ('*', '*')."""
        with self._changed:
            self._changed.wait_for(lambda: self.over or self._count > after, timeout=wait)
            fresh = [item for item in self._news if item[0] > after]
            if fresh and fresh[0][0] > after + 1:
                return self._count, [('*', '*')]
            return self._count, list(dict.fromkeys((project, topic) for _, project, topic in fresh))

    def wait(self, after: int, wait: float) -> int:
        with self._changed:
            self._changed.wait_for(lambda: self.over or self._count > after, timeout=wait)
            return self._count

    def stop_waiting(self) -> None:
        """The hub stops: whoever waits for a change goes home now."""
        with self._changed:
            self.over = True
            self._changed.notify_all()

    def close(self) -> None:
        with self._lock:
            self._db.close()
