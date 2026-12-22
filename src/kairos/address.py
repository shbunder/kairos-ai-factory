"""The address of a repository, as Kairos keeps it: without a password or token.

Only an address that is written plainly is taken (`is_plain`). What an earlier version kept is cleaned once,
when its database opens (`clean`).
"""

import json
import re
import sqlite3
import time
from collections import Counter
from typing import Any

# From here to the end of `nameless` is the same as in plugin/bin/origin.py, which stands alone on a machine.
# A test holds them together.
FOLDER = r'(?:file://)?/(?!/)'  # on the machine itself; an @ in it is only a sign
HOST = r'(?:\w[\w.-]*|\[[0-9a-f:.]+\])'
# The user `git` is no secret, and some servers have an @ in the name of a repository.
GIT = rf'(?:ssh://git@{HOST}(?::\d+)?/|git@{HOST}:(?:[^@/:][^@/]*)?/)'
WAYS = r'(https?|ssh|git|git\+ssh|ssh\+git|ftps?)'


def nameless(address: str) -> str:
    """Without all that can stand for a person or a secret: what is before the last @, and after a ? or #.
    Empty when nobody can tell which part that is."""
    whole = address.strip()
    plain = re.split(r'[?#]', whole)[0]
    if re.match(FOLDER, plain, re.IGNORECASE):
        return plain
    if re.match(GIT, plain, re.IGNORECASE):
        return re.sub('git@', '', plain, count=1, flags=re.IGNORECASE)
    if '@' in whole[len(plain) :]:
        return ''
    before, at, rest = plain.rpartition('@')
    way = re.match(rf'{WAYS}:(?=[/:])', before, re.IGNORECASE)
    return f'{way[1]}://{rest}' if way else rest if at else plain


PLAIN = rf"""
    (?: {FOLDER}.* | {GIT}.*
      | (?:https?|git|ssh|git\+ssh|ssh\+git)://(?:[^/]*@)?{HOST}(?::\d+)?(?:/[^@]*)?
      | (?!(?:https?|ssh|file|ftps?):)(?:[^/:@]+@)?{HOST}:[^@:][^@]*
      | (?:[^/:@]+@)?{HOST}(?:/[^@]*)?
    )?"""


def is_plain(repo: str) -> bool:
    """Whether git and `nameless` read it in the same way: no other address hides in it, and what can be a
    password stands only where it is taken off."""
    if re.search(r'\.\.|[?#%\\\s\x00-\x1f]', repo):
        return False
    return re.fullmatch(PLAIN, repo, re.IGNORECASE | re.VERBOSE) is not None


def bare(address: str) -> str:
    """As Kairos keeps it. Beside `nameless`, the name in an address for ssh stays, as in git@host:path: it is
    no secret, and a machine needs it to get there."""
    short = nameless(address)
    name = re.match(r'(?:(?:ssh|git\+ssh|ssh\+git)://)?+([^/:@]+)[:@]', address.strip(), re.IGNORECASE)
    if '@' not in address or not name or re.match(FOLDER, short, re.IGNORECASE):
        return short
    way, rest = re.fullmatch(r'([a-z+]+://)?(.*)', short, re.IGNORECASE | re.DOTALL).groups('')
    over_ssh = 'ssh' in way.lower() if way else ':' in rest.split('/')[0]
    return f'{way}{name[1]}@{rest}' if over_ssh else short


def repo_key(url: str) -> str:
    """One spelling for a repository's address: git@github.com:a/b.git and https://github.com/a/b are one."""
    # With an @ in its path the plugin sends it like this: its `git@` is off already.
    sent = re.match(rf'(ssh://{HOST}(:\d+)?/|{HOST}:[^@/:]+/).*@', url.strip(), re.IGNORECASE)
    short = url.strip() if sent else nameless(url)
    short = re.sub(r'^(https?|ssh|git|git\+ssh|ssh\+git)://', '', short, flags=re.IGNORECASE)
    short = short.replace(':', '/', 1)
    return re.sub(r'(\.git)?/*$', '', short).lower()


def had_sign_in(given: str) -> bool:
    """True when the address as given holds a sign-in that `bare` takes out."""
    return bare(given) != given.strip()


# What a database already holds

TOLD = 'You work in the repository '  # as floor/words.py tells a session: with a name and the address after
TOOK = 'sign-in taken out of '  # a mark, with the name of the repository: asks.py tells the owner, once
# How far a database is, in its `user_version`: not looked at, its file still to be written anew, or done.
NEW, TO_WRITE, DONE = 0, 1, 2
# Where what sessions said or were given is kept, and whether that is JSON. Cleaned wherever it stands.
SAID = (
    ('activity', 'text', False),
    ('activity', 'words', False),
    ('activity', 'names', True),
    ('sessions', 'said', False),
    ('session_log', 'text', False),
    ('jobs', 'payload', True),
)
WAY_NAMES = r'(?:https?|ssh|git|git\+ssh|ssh\+git|ftps?)'
# A sign-in in running text, found by its form: what stands between :// and the @ before a host. Its name may
# hold a / when it holds a : too, and %-encoded characters as RFC 3986 allows them there. Not found by the
# addresses a project has now.
SIGN_IN = re.compile(
    rf'(?<![\w.+-]){WAY_NAMES}://(?P<name>[^\s<>\\@?#]+)@{HOST}(?::\d+)?'
    rf'(?:/[^\s"\'<>\\@?#%]*)?',
    re.IGNORECASE,
)


def clean(db: sqlite3.Connection) -> None:
    """What an earlier version kept as it was given: in the addresses of each project, in what its sessions
    were told and said, and in the checks of main kept under a key with a sign-in. All of it, or nothing. A
    database that was cleaned is not searched again, unless an older version put such an address back."""
    db.execute('BEGIN IMMEDIATE')
    try:
        stands = db.execute('PRAGMA user_version').fetchone()[0]
        projects = _projects(db)
        taken = [one for project in projects for one in _given(project)]
        changed = False
        if taken or stands == NEW:
            before = db.total_changes
            _clean_told(db)
            _clean_said(db)
            _clean_checks(db)
            for project, name, _ in taken:
                mark = (project, TOOK + name, time.time())
                db.execute('INSERT OR REPLACE INTO marks (project, name, value) VALUES (?, ?, ?)', mark)
            for project in {one[0] for one in taken}:
                _clean_project(db, project)
            changed = db.total_changes > before
        if changed or stands == NEW:
            stands = TO_WRITE if changed else DONE
            db.execute(f'PRAGMA user_version = {stands}')
        db.execute('COMMIT')
    except BaseException:
        db.execute('ROLLBACK')
        raise
    if stands == TO_WRITE and _written_anew(db):
        db.execute(f'PRAGMA user_version = {DONE}')


def _projects(db: sqlite3.Connection) -> list[tuple[str, str, list[dict[str, str]]]]:
    """Each project with its address and its further ones. A database of today's version has no further ones:
    the column is an older version's, and it is kept only where it stands."""
    if not _has_columns(db, 'projects', 'repo', 'repos'):
        return [(id, repo, []) for id, repo in db.execute('SELECT id, repo FROM projects').fetchall()]
    rows = db.execute('SELECT id, repo, repos FROM projects').fetchall()
    return [(id, repo, json.loads(repos)) for id, repo, repos in rows]


def _given(project: tuple[str, str, list[dict[str, str]]]) -> list[tuple[str, str, str]]:
    """The project, the name of the repository and the address, for each address that held a sign-in."""
    id, repo, further = project
    each = [('', repo)] + [(one['name'], one['address']) for one in further]
    return [(id, name, address.strip()) for name, address in each if had_sign_in(address)]


def _clean_project(db: sqlite3.Connection, id: str) -> None:
    if not _has_columns(db, 'projects', 'repos'):
        repo = db.execute('SELECT repo FROM projects WHERE id = ?', (id,)).fetchone()[0]
        db.execute('UPDATE projects SET repo = ? WHERE id = ?', (bare(repo), id))
        return
    repo, kept = db.execute('SELECT repo, repos FROM projects WHERE id = ?', (id,)).fetchone()
    repos = [{**one, 'address': bare(one['address'])} for one in json.loads(kept)]
    values = bare(repo), json.dumps(repos, ensure_ascii=False), id
    db.execute('UPDATE projects SET repo = ?, repos = ? WHERE id = ?', values)


def _clean_told(db: sqlite3.Connection) -> None:
    """Also an address the project does not have any more."""
    told = db.execute('SELECT id, payload FROM jobs WHERE instr(payload, ?)', (TOLD,)).fetchall()
    for id, payload in told:
        new = re.sub(rf'({TOLD}[a-z0-9-]+: )([^\s"\\]+)', lambda m: m[1] + bare(m[2]), payload)
        if new != payload:
            db.execute('UPDATE jobs SET payload = ? WHERE id = ?', (new, id))


def _clean_said(db: sqlite3.Connection) -> None:
    """Each sign-in in what sessions said or were given, in any project, found by its form. A row is written
    only when its text changes."""
    for table, column, as_json in SAID:
        found = db.execute(f'SELECT rowid, {column} FROM {table} WHERE instr({column}, ?)', ('://',))  # noqa: S608
        for rowid, value in found.fetchall():
            new = _taken_out(value, as_json)
            if new is not None:
                db.execute(f'UPDATE {table} SET {column} = ? WHERE rowid = ?', (new, rowid))  # noqa: S608


def _taken_out(value: str, as_json: bool) -> str | None:
    """The value with its sign-ins taken out, or None when none stands in it. A JSON value is read first, so
    that a quote in it, written as \\", does not stand in the way."""
    if as_json:
        try:
            data = json.loads(value)
        except ValueError:
            return _taken_out(value, False)
        new = _in_json(data)
        return json.dumps(new, ensure_ascii=False) if new != data else None
    new = _without_sign_in(value)
    return new if new != value else None


def _in_json(value: Any) -> Any:
    if isinstance(value, str):
        return _without_sign_in(value)
    if isinstance(value, list):
        return [_in_json(one) for one in value]
    if isinstance(value, dict):
        return {key: _in_json(one) for key, one in value.items()}
    return value


def _without_sign_in(text: str) -> str:
    """The text with each sign-in taken out. Where it is not certain that something is one, it stays: an @
    after a / is a path (https://host/@scope), and what is left must be an address written plainly."""

    def out(one: re.Match[str]) -> str:
        name = one['name']
        if name.endswith('/') or ('/' in name and ':' not in name):
            return one[0]
        new = bare(one[0])
        return new if new != one[0] and is_plain(new) else one[0]

    return SIGN_IN.sub(out, text)


def _clean_checks(db: sqlite3.Connection) -> None:
    """The checks and looks of main kept under a key with a sign-in in it. No address a project has now has
    that key, so the next look cannot find them: they go. The finding a check made stays known under the clean
    key, when that key is the one listing of the repository and no row is there yet. Where another listing has
    that key, the checks of both would join, so nothing is kept there."""
    tables = [t for t in ('main_checks', 'main_looks') if _has_columns(db, t, 'project', 'repo')]
    if not tables:  # a database of a newer version, or one that never had them: nothing to clean
        return
    for id, repo, further in _projects(db):
        addresses = [repo, *(one['address'] for one in further)]
        listed = Counter(repo_key(bare(address)) for address in addresses)
        for table in tables:
            query = f'SELECT DISTINCT repo FROM {table} WHERE project = ? AND instr(repo, ?)'  # noqa: S608
            for (key,) in db.execute(query, (id, '@')).fetchall():
                if key in listed:
                    continue
                if table == 'main_checks':
                    _ticket_under_clean_key(db, id, key, listed)
                db.execute(f'DELETE FROM {table} WHERE project = ? AND repo = ?', (id, key))  # noqa: S608


def _has_columns(db: sqlite3.Connection, table: str, *columns: str) -> bool:
    """Whether the table has each of the columns: an older or newer version may lack either."""
    have = {row[1] for row in db.execute(f'PRAGMA table_info({table})').fetchall()}
    return bool(have) and all(column in have for column in columns)


def _ticket_under_clean_key(db: sqlite3.Connection, id: str, key: str, listed: Counter[str]) -> None:
    clean = key.rpartition('@')[2]
    if listed[clean] != 1 or not _has_columns(db, 'main_checks', 'name', 'data'):
        return
    rows = db.execute('SELECT name, data FROM main_checks WHERE project = ? AND repo = ?', (id, key))
    for name, data in rows.fetchall():
        ticket = json.loads(data)['ticket']
        there = db.execute(
            'SELECT 1 FROM main_checks WHERE project = ? AND repo = ? AND name = ?', (id, clean, name)
        ).fetchone()
        if ticket and there is None:
            kept = {'jobs': {}, 'ticket': ticket, 'fails': False, 'told': [], 'unnamed': [], 'seen': []}
            kept['from'] = 0
            db.execute(
                'INSERT INTO main_checks (project, repo, name, data) VALUES (?, ?, ?, ?)',
                (id, clean, name, json.dumps(kept)),
            )


def _written_anew(db: sqlite3.Connection) -> bool:
    """The file still holds what was there before, until it is written anew. Another program that has it open
    can be in the way of that: the hub starts all the same, and tries again at its next start."""
    try:
        db.execute('VACUUM')
        return db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0] == 0
    except sqlite3.OperationalError:
        return False
