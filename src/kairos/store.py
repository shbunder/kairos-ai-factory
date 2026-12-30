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
from kairos.errors import Refused

type Row = dict[str, Any]

# The version of a database, kept in its `user_version`: 0 when no version that keeps it has opened it,
# 1 and 2 when an earlier version did (see address.clean), and NOW once this one has taken out what that
# version left. A database at 0 that holds tables is one this version does not read: refused at the start.
NOW = 3
FROM = '0.2.588'  # the last version before this one: an update to this one starts from it
OLDER = (
    f'This database was last opened by a Kairos older than {FROM}, which this version does not read, so it is'
    f' refused unchanged: update Kairos to {FROM} first, start its hub once, then start this one'
    ' (docs/install.md, A newer version).'
)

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
CREATE INDEX IF NOT EXISTS activity_by_time ON activity (project, at);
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
-- When a machine was off: from the last time it was seen to the time it was seen again (machines.seen_again).
CREATE TABLE IF NOT EXISTS machine_off (
  id INTEGER PRIMARY KEY, machine TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL);
CREATE INDEX IF NOT EXISTS machine_off_by_end ON machine_off (end);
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
-- What a machine takes: its jobs that wait, or were taken and not said of (hearing.offered).
CREATE INDEX IF NOT EXISTS jobs_by_machine ON jobs (machine, state);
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
  id TEXT PRIMARY KEY, project TEXT NOT NULL, asker TEXT NOT NULL, question TEXT NOT NULL,
  read_hash TEXT NOT NULL, woke INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL,
  told REAL, answer TEXT, answered REAL);  -- told: when it was put to the orchestrator; NULL while it waits
-- What a session on a ticket ends with: handed in with `finish`, or written by Kairos as could not run. One a
-- session, kept with its ticket. `commit_sha`: the commit it counts for: that of the session's folder at the
-- end of its last turn, or, where its machine told none, that of its branch as last reported.
CREATE TABLE IF NOT EXISTS results (
  session TEXT PRIMARY KEY, project TEXT NOT NULL, ticket TEXT NOT NULL, role TEXT NOT NULL DEFAULT '',
  machine TEXT NOT NULL DEFAULT '', outcome TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
  report TEXT NOT NULL DEFAULT '', commit_sha TEXT NOT NULL DEFAULT '', at REAL NOT NULL,
  seconds REAL NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS results_by_ticket ON results (project, ticket, at);
-- The change-over of a project from its old rules to phases of steps (see changeover.py). One a switch or an
-- undo: `shown_table` is the table the owner was shown, as the switch was made on it; `phases_before`
-- holds the phases it replaced.
-- `state`: live while it stands, undone once it was taken back.
CREATE TABLE IF NOT EXISTS changeovers (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, state TEXT NOT NULL, at REAL NOT NULL,
  by TEXT NOT NULL DEFAULT '',
  shown_table TEXT NOT NULL DEFAULT '{}', phases_before TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS changeovers_by_project ON changeovers (project, at);
CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, challenger TEXT NOT NULL, kind TEXT NOT NULL,
  words TEXT NOT NULL, at REAL NOT NULL, woke INTEGER NOT NULL DEFAULT 0,
  told REAL);  -- what a challenger said, for the orchestrator; told: when put to it, NULL while it waits
CREATE INDEX IF NOT EXISTS findings_by_project ON findings (project, told);
-- Web push (push.py): the devices the owner turned notices on at, the questions sent to each, and the key
-- that signs what is sent. One row of push_key, made once.
CREATE TABLE IF NOT EXISTS push_devices (
  id TEXT PRIMARY KEY, endpoint TEXT NOT NULL UNIQUE, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
  made REAL NOT NULL);
CREATE TABLE IF NOT EXISTS push_sent (
  ask TEXT NOT NULL, device TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (ask, device));
CREATE TABLE IF NOT EXISTS push_tried (  -- the last try of one that its push service has not taken yet
  ask TEXT NOT NULL, device TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (ask, device));
-- A project that stood still, from when it was told until work went on again (floor/standstill.py).
CREATE TABLE IF NOT EXISTS standstills (
  id TEXT PRIMARY KEY, project TEXT NOT NULL, since REAL NOT NULL, text TEXT NOT NULL, at REAL NOT NULL,
  over REAL);
-- The commits the flow put a branch at, or first saw it at, of a project that lists its branches: a branch
-- that a step moves and that is at another commit moved outside the flow (floor/branches.py, KAI-320).
CREATE TABLE IF NOT EXISTS flow_tips (
  project TEXT NOT NULL, branch TEXT NOT NULL, commit_sha TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY (project, branch, commit_sha));
-- The finished branches that are gone, each with its last commit, from which it can be made again
-- (floor/finished.py, KAI-208). `made`: when that commit was made; `at`: when it was seen to be gone.
CREATE TABLE IF NOT EXISTS removed_branches (
  project TEXT NOT NULL, name TEXT NOT NULL, commit_sha TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',
  made REAL NOT NULL, at REAL NOT NULL, PRIMARY KEY (project, name, commit_sha));
CREATE TABLE IF NOT EXISTS push_key (
  id INTEGER PRIMARY KEY CHECK (id = 1), private TEXT NOT NULL, public TEXT NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS search
  USING fts5 (project UNINDEXED, kind UNINDEXED, ref UNINDEXED, title, body);
"""

# What a newer version added to tables that an older one already made.
GROWN = (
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
    # Where the ticket is in its phase of steps (KAI-316): the step, the commit it passed on, the failures of
    # each phase, the hold after a send-back, and the state it waits for the orchestrator in. Empty: none.
    ('tickets', 'phase_steps', "TEXT NOT NULL DEFAULT '{}'"),
    # The state of the ticket the result was handed in on: the round of a phase that the page shows,
    # see floor/flow.py.
    # Empty: a result from before this column.
    ('results', 'state', "TEXT NOT NULL DEFAULT ''"),
    # 1 once its session ended with it: it was judged then, and is not judged again when that session is woken
    # up and ends once more (floor/phases.py, `step_ended`). A result writes its own 0; the default is for
    # those from before this column, which were dealt with then. A session at work during that upgrade: when
    # it has not handed in yet, its result counts as any. When it has, and had not ended, that result is kept
    # and moves nothing; it may hand in once more, or else somebody moves the ticket or starts the next one.
    ('results', 'counted', 'INTEGER NOT NULL DEFAULT 1'),
    # When it was removed; 0: it is there. It can be brought back.
    ('screens', 'removed', 'REAL NOT NULL DEFAULT 0'),
    # The share of the pie the owner gave this project, in percent: all of them together make 100. NULL: none
    # was given yet (a project from before shares), and it shares what the others do not have
    # (kairos/shares.py).
    ('projects', 'share', 'REAL'),
    # The needs a machine was last asked about, in the answer to its report, and those its last report answers
    # for: the words it was asked before that report (floor/machines.py, `ask_words`).
    ('machines', 'words_asked', "TEXT NOT NULL DEFAULT '[]'"),
    ('machines', 'words_answered', "TEXT NOT NULL DEFAULT '[]'"),
    # The coding agent a session runs on: its machine's own, or a place outside it (see floor/place.py). ''
    # for a session from before this column, which runs on its machine's own agent.
    ('sessions', 'agent', "TEXT NOT NULL DEFAULT ''"),
    # 0 when the place outside the machine gives no cost: it shows as not known, and counts with the
    # project's usual cost (floor/handout.py).
    ('sessions', 'costed', 'INTEGER NOT NULL DEFAULT 1'),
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
    # 1: it asks how something looks, so it has pictures (pictures.py). `worded`: the option that is only an
    # answer with words behind it, such as a no; '' where there is none.
    ('asks', 'look', 'INTEGER NOT NULL DEFAULT 0'),
    ('asks', 'worded', "TEXT NOT NULL DEFAULT ''"),
    # Each picture: `file`, `name` and `words`. `pictures_of`: the commit they show; `pictures_seen`: the one
    # the machines named for the branch when it was asked (floor/cards.py, `are_old`).
    ('asks', 'pictures', "TEXT NOT NULL DEFAULT '[]'"),
    ('asks', 'pictures_of', "TEXT NOT NULL DEFAULT ''"),
    ('asks', 'pictures_seen', "TEXT NOT NULL DEFAULT ''"),
    # A yes that a step of a ticket's phase waits for (floor/yes.py): that step, as its state and its place,
    # and whom the step names: '' is the owner. `pictures_of` is the commit it is about.
    ('asks', 'of_step', "TEXT NOT NULL DEFAULT ''"),
    ('asks', 'asked', "TEXT NOT NULL DEFAULT ''"),
    # When its no sent the ticket back; 0 while it did not. A no is used once.
    ('asks', 'acted', 'REAL NOT NULL DEFAULT 0'),
    # What an agent handed in with its result for a person to look at: as those of a question.
    ('results', 'pictures', "TEXT NOT NULL DEFAULT '[]'"),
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
    # The kind of step of a line of kind `tool`, as its runner names it (read, change, test, failed, ...): the
    # page counts them in one line between two sentences. Empty from a runner that names none.
    ('session_log', 'step', "TEXT NOT NULL DEFAULT ''"),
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
    # What the last turn of a session holds as its result, as its machine told it (see floor/results.py): kept
    # until the session ends, which writes it as the result. Empty: nothing was told.
    ('sessions', 'handed', "TEXT NOT NULL DEFAULT ''"),
    # The commit of the session's folder at the end of its last turn, as its machine told it then: the commit
    # its result counts for (see floor/results.py, `at_end`). Empty: not told, as of one that works elsewhere.
    ('sessions', 'last_commit', "TEXT NOT NULL DEFAULT ''"),
    # The commits the machines named for the session's branch at that moment that the folder's commit builds
    # on, with a space between: these machines had not seen the push yet. Empty: none, or the machine did not
    # say what it builds on.
    ('sessions', 'builds_on', "TEXT NOT NULL DEFAULT ''"),
    # 1 once Kairos asked it for the result it stopped without, or let it end without asking: it is asked no
    # more (see floor/handin.py).
    ('sessions', 'asked_result', 'INTEGER NOT NULL DEFAULT 0'),
    # Of a failed session: why, as one word the hub acts on (see FAILED_FOR in floor/sessions.py).
    # Empty: it did not fail.
    ('sessions', 'failed_for', "TEXT NOT NULL DEFAULT ''"),
    # Of a failed session: 1 when it failed before its program was seen to work and said nothing, so its start
    # was refused, not its ticket. Such a start does not count as the ticket's last session (see rules.py).
    ('sessions', 'refused', 'INTEGER NOT NULL DEFAULT 0'),
    # Of an ended session on a ticket: the state the ticket was in when it ended. A session that could not run
    # is tried again only in the phase it ended in (see rules.py). Empty: it has not ended on a ticket.
    ('sessions', 'phase', "TEXT NOT NULL DEFAULT ''"),
    # 'old' until the project's change-over to phases of steps is made; 'steps' after it, and for a project
    # that is added then (see changeover.py). Every project that was there before this column is 'old'.
    ('projects', 'flow', "TEXT NOT NULL DEFAULT 'old'"),
    # 1 when the project's change-over was made while this session was open: it keeps the old rules until it
    # ends, so ending without a result is no 'could not run' (see changeover.py, results.py).
    ('sessions', 'crossed', 'INTEGER NOT NULL DEFAULT 0'),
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
    # Of a line of the schedule: why it last waited for a place, as the page says it. Empty: nothing did.
    ('schedule', 'waited', "TEXT NOT NULL DEFAULT ''"),
    # Of one on a schedule: when its line was due, and why it waited, when it started. NULL: not due.
    ('sessions', 'was_due', 'REAL'),
    ('sessions', 'waited', "TEXT NOT NULL DEFAULT ''"),
    # When it last came to work, or back to it, as after a wait, a restart or a time its machine was off:
    # silence counts from here at the earliest (`stuck` in floor/sessions.py). 0: not since this is kept.
    ('sessions', 'at_work', 'REAL NOT NULL DEFAULT 0'),
    # Since when the hub is at work without a gap (`clock.up_for`). 0: not since this is kept.
    ('clock_beat', 'back', 'REAL NOT NULL DEFAULT 0'),
    # Of a line of the schedule that is a command (KAI-282), not a role. `commands`: one a line, run from top
    # to
    # bottom on one commit. `branch`: the branch they run in; '' is the project's. `starts`: 'time' (at its
    # time) or 'new' (when `branch` has something new since the last run that passed). `moves`: the branch the
    # owner lets it move, or ''. `ran`: the commit of its last run that passed. `finding`: the open finding of
    # its failures, or ''.
    ('schedule', 'commands', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'branch', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'starts', "TEXT NOT NULL DEFAULT 'time'"),
    ('schedule', 'moves', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'ran', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'finding', "TEXT NOT NULL DEFAULT ''"),
    # Of a line of the schedule made from a job of the catalogue. `job`: its id (see catalogue.py); its `look`
    # is empty while nobody changed the job's text by hand. `own_words`: what only holds for this project.
    # `own_by`: who wrote those.
    ('schedule', 'job', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'own_words', "TEXT NOT NULL DEFAULT ''"),
    ('schedule', 'own_by', "TEXT NOT NULL DEFAULT ''"),
    # Of a line that looks only at new code: that it did not start at its last time, as the page says it.
    # Empty once a session of it starts.
    ('schedule', 'skipped', "TEXT NOT NULL DEFAULT ''"),
    # Of a session of such a line: the commit of the main branch at its start, as the machines saw it. Empty:
    # none was known, or its line looks at more than what is new.
    ('sessions', 'looked_at', "TEXT NOT NULL DEFAULT ''"),
    # What a ticket needs of a machine, as plain words: its own, in place of its area's. Empty: none.
    ('tickets', 'needs', "TEXT NOT NULL DEFAULT '[]'"),
    # 1: the owner will have to look at it, so its sessions run where they can ask (floor/place.py).
    ('tickets', 'look', 'INTEGER NOT NULL DEFAULT 0'),
    # The first ticket of the group this one is built in, its own key for that first one (tickets_group.py).
    # Empty: no group.
    ('tickets', 'group_of', "TEXT NOT NULL DEFAULT ''"),
    # Of a page a project made: the key of the ticket it was made for, so it steps back when that ticket is
    # done or dropped (screens.py). Empty: it is there to stay, as every page from before this column.
    # `stays`: 1 when the owner put such a page back in the bar; it stays there whatever its ticket does.
    ('screens', 'ticket', "TEXT NOT NULL DEFAULT ''"),
    ('screens', 'stays', 'INTEGER NOT NULL DEFAULT 0'),
)

JSON_FIELDS = {
    'blocked_by',
    'needs',
    'data',
    'earlier',
    'entries',
    'explains',
    'most',
    'names',
    'options',
    'payload',
    'people',
    'phase_steps',
    'report',
    'sent_back',
    'settings',
    'phases_before',
    'pictures',
    'shown_table',
    'steps',
    'unproven',
    'words_answered',
    'words_asked',
}


def now() -> float:
    return time.time()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _read(row: sqlite3.Row) -> Row:
    return {name: json.loads(row[name]) if name in JSON_FIELDS else row[name] for name in row.keys()}  # noqa: SIM118 - a sqlite3.Row iterates over its values


def _write(name: str, value: Any) -> Any:
    return json.dumps(value, ensure_ascii=False) if name in JSON_FIELDS else value


def _grow(db: sqlite3.Connection) -> None:
    for table, column, kind in GROWN:
        if column not in _columns(db, table):
            db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {kind}')


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in db.execute(f'PRAGMA table_info("{table}")')}


def _leave_out(db: sqlite3.Connection) -> None:
    """Takes out what an earlier version of the database had and this one does not: indexes and columns that
    the schema does not name, with their rows kept. The schema is read from a copy of it, so no name is
    written here. Tables that are left over stay as they are."""
    copy = sqlite3.connect(':memory:')
    try:
        copy.executescript(SCHEMA + clock.SCHEMA)
        _grow(copy)
        wanted = {
            name: _columns(copy, name)
            for (name,) in copy.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        named = {name for (name,) in copy.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    finally:
        copy.close()
    db.execute('BEGIN IMMEDIATE')
    try:
        for name, table in db.execute(
            "SELECT name, tbl_name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
        ).fetchall():
            if table in wanted and name not in named:
                db.execute(f'DROP INDEX "{name}"')
        for table, columns in wanted.items():
            for column in sorted(_columns(db, table) - columns):
                db.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
        db.execute('COMMIT')
    except BaseException:
        db.execute('ROLLBACK')
        raise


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
        kept = self._db.execute('PRAGMA user_version').fetchone()[0]
        if (
            kept == 0
            and self._db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
        ):
            self._db.close()  # refused before anything is written to it
            raise Refused(OLDER)
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.execute('PRAGMA synchronous=NORMAL')
        self._db.executescript(SCHEMA + clock.SCHEMA)
        _grow(self._db)
        if kept < NOW:
            _leave_out(self._db)
        address.clean(self._db)
        # Not while the file is still to be written anew: the next start does that first, see address.clean.
        if kept < NOW and self._db.execute('PRAGMA user_version').fetchone()[0] == address.DONE:
            self._db.execute(f'PRAGMA user_version = {NOW}')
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
