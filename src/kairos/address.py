"""The address of a repository, as Kairos keeps it: without a password or token.

Only an address that is written plainly is taken (`is_plain`). What an earlier version kept is cleaned once,
when its database opens (`clean`).
"""

import json
import re
import sqlite3
import time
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


def had_sign_in(given: str) -> bool:
    return bare(given) != given.strip()


# What a database already holds

TOLD = 'You work in the repository '  # as floor.py tells a session, with a name and the address after it
TOOK = 'sign-in taken out of '  # a mark, with the name of the repository: asks.py tells the owner, once
# How far a database is, in its `user_version`: not looked at, its file still to be written anew, or done.
NEW, TO_WRITE, DONE = 0, 1, 2
SAID = (  # what sessions said, and the project a line of it belongs to
    ('activity', 'text', 'project = ?'),
    ('activity', 'words', 'project = ?'),
    ('activity', 'names', 'project = ?'),
    ('sessions', 'said', 'project = ?'),
    ('session_log', 'text', 'session IN (SELECT id FROM sessions WHERE project = ?)'),
    ('jobs', 'payload', 'session IN (SELECT id FROM sessions WHERE project = ?)'),
)


def clean(db: sqlite3.Connection) -> None:
    """What an earlier version kept as it was given: with each project, in what its sessions were told, and
    in what they said, and under the key that checks of main kept for it. All of it, or nothing. A database
    that was cleaned is not searched again, unless an older version put such an address back."""
    db.execute('BEGIN IMMEDIATE')
    try:
        stands = db.execute('PRAGMA user_version').fetchone()[0]
        taken = [one for row in db.execute('SELECT id, repo, repos FROM projects') for one in _given(row)]
        changed = False
        if taken or stands == NEW:
            before = db.total_changes
            _clean_told(db)
            # The longest first: one address can be the beginning of another.
            for project, name, given in sorted(taken, key=lambda one: -len(one[2])):
                _clean_said(db, project, given)
                _clean_key(db, project, given)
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


def _given(row: sqlite3.Row) -> list[tuple[str, str, str]]:
    """The project, the name of the repository and the address, for each address that held a sign-in."""
    id, repo, repos = row
    each = [('', repo)] + [(one['name'], one['address']) for one in json.loads(repos)]
    return [(id, name, address.strip()) for name, address in each if had_sign_in(address)]


def _clean_project(db: sqlite3.Connection, id: str) -> None:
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


def _clean_said(db: sqlite3.Connection, project: str, given: str) -> None:
    """Only this very address: any other text stays as it is."""
    for table, column, its in SAID:
        old, new = given, bare(given)
        if column in ('names', 'payload'):  # kept as JSON, which writes a quote or backslash another way
            old, new = (json.dumps(one, ensure_ascii=False)[1:-1] for one in (old, new))
        db.execute(
            f'UPDATE {table} SET {column} = replace({column}, ?, ?)'  # noqa: S608 - names from SAID
            f' WHERE {its} AND instr({column}, ?)',
            (old, new, project, old),
        )


def earlier_key(address: str) -> str:
    """The key that main made of an address until KAI-116, and kept in the tables of checks. Its sign-in
    stays in it when it has a / in it, in small letters."""
    short = re.sub(r'^(https?://|ssh://|git://)?([^@/]+@)?', '', address.strip()).replace(':', '/', 1)
    return re.sub(r'(\.git)?/*$', '', short).lower()


def _clean_key(db: sqlite3.Connection, project: str, given: str) -> None:
    """The checks and looks of the repository move from the key of the old address to the key it has now.
    Where the new key is there already, both are kept as one: see `_joined`."""
    from kairos.projects import repo_key  # projects is made on this module

    old, new = earlier_key(given), repo_key(bare(given))
    if old == new:
        return
    checks = db.execute('SELECT name, data FROM main_checks WHERE project = ? AND repo = ?', (project, old))
    for name, data in checks.fetchall():
        there = db.execute(
            'SELECT data FROM main_checks WHERE project = ? AND repo = ? AND name = ?', (project, new, name)
        ).fetchone()
        if there is not None:
            data = json.dumps(_joined(json.loads(data), json.loads(there[0])), ensure_ascii=False)
        db.execute(
            'DELETE FROM main_checks WHERE project = ? AND repo = ? AND name = ?', (project, old, name)
        )
        db.execute(
            'INSERT OR REPLACE INTO main_checks (project, repo, name, data) VALUES (?, ?, ?, ?)',
            (project, new, name, data),
        )
    looks = db.execute(
        'SELECT machine, why, at FROM main_looks WHERE project = ? AND repo = ?', (project, old)
    )
    for machine, why, at in looks.fetchall():
        there = db.execute(
            'SELECT at FROM main_looks WHERE project = ? AND repo = ? AND machine = ?',
            (project, new, machine),
        ).fetchone()
        if there is None or there[0] < at:  # the later look of the machine stays
            db.execute(
                'INSERT OR REPLACE INTO main_looks (project, repo, machine, why, at) VALUES (?, ?, ?, ?, ?)',
                (project, new, machine, why, at),
            )
        db.execute(
            'DELETE FROM main_looks WHERE project = ? AND repo = ? AND machine = ?', (project, old, machine)
        )


def _joined(earlier: dict[str, Any], later: dict[str, Any]) -> dict[str, Any]:
    """One check of a repository from two records, the one under the old key and the one under the new: the
    finding made first stays, the later look of each job stays, and what each knew is kept, within the caps
    of checks.py."""
    from kairos.checks import MOST_JOBS, SEEN

    jobs = dict(earlier['jobs'])
    for name, job in later['jobs'].items():
        if name not in jobs or jobs[name]['order'] < job['order']:
            jobs[name] = job
    waiting = [*earlier['unnamed'], *later['unnamed']]
    froms = [one for one in (earlier['from'], later['from']) if one]
    return {
        **later,
        'jobs': jobs,
        'ticket': earlier['ticket'] or later['ticket'],
        'fails': any(job['failed'] for job in jobs.values()),
        'told': _once([*earlier['told'], *later['told']])[-MOST_JOBS:],
        'unnamed': list({(one['run'], one['name']): one for one in waiting}.values()),
        'seen': _once([*earlier['seen'], *later['seen']])[-SEEN:],
        'from': min(froms, default=0),
    }


def _once(items: list[Any]) -> list[Any]:
    """Each of these once, the first place kept."""
    return [json.loads(one) for one in dict.fromkeys(json.dumps(item) for item in items)]


def _written_anew(db: sqlite3.Connection) -> bool:
    """The file still holds what was there before, until it is written anew. Another program that has it open
    can be in the way of that: the hub starts all the same, and tries again at its next start."""
    try:
        db.execute('VACUUM')
        return db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0] == 0
    except sqlite3.OperationalError:
        return False
