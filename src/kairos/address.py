"""The address of a repository, as Kairos keeps it: without a name, password or token."""

import contextlib
import json
import re
import sqlite3

TOLD = 'You work in the repository '  # as floor.py tells a session, with a name and the address after it


def bare(address: str) -> str:
    """The same rule as plugin/bin/origin.py, which stands alone on a machine; a test holds them together."""
    plain = re.split(r'[?#]', address.strip())[0]
    return re.sub(r'^([a-z][a-z0-9+.-]*://)?[^/]*@', r'\1', plain, flags=re.IGNORECASE)


def clean(db: sqlite3.Connection) -> None:
    """What an earlier version kept as it was given: with each project, and in what a session was told."""
    found = []
    for id, repo, kept in db.execute('SELECT id, repo, repos FROM projects').fetchall():
        repos = json.loads(kept)
        more = [{**one, 'address': bare(one['address'])} for one in repos]
        if (bare(repo), more) != (repo, repos):
            values = bare(repo), json.dumps(more, ensure_ascii=False), id
            found.append(('UPDATE projects SET repo = ?, repos = ? WHERE id = ?', values))
    told = db.execute('SELECT id, payload FROM jobs WHERE instr(payload, ?)', (TOLD,)).fetchall()
    for id, payload in told:
        new = re.sub(rf'({TOLD}[a-z0-9-]+: )([^\s"\\]+)', lambda m: m[1] + bare(m[2]), payload)
        if new != payload:
            found.append(('UPDATE jobs SET payload = ? WHERE id = ?', (new, id)))
    if not found:
        return
    db.execute('BEGIN IMMEDIATE')
    for sql, values in found:
        db.execute(sql, values)
    db.execute('COMMIT')
    # The file still holds what was there before, until it is written anew. Another program that has it open
    # can be in the way of that; the hub starts all the same.
    with contextlib.suppress(sqlite3.OperationalError):
        db.execute('VACUUM')
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
