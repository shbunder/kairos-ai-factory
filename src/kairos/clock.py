"""Where the time of a ticket went: per session, how long it worked, ran the project's checks, waited for a
person, or was held for a place or its machine away. Also what was not measured: the stretches when
the hub was not running, or the time of a session was changed by an older Kairos that does not keep spans.

Every write that changes a session goes through `around`: the write is made first, and then, in a
savepoint of its own, the sessions are read before and after it and their spans are closed and opened. A
failure in keeping the time never undoes the write; the stretch is then marked not measured and the
failure is logged once. On a full disk SQLite rolls the whole transaction back, the write with it: see
`around`. No trigger does this, so an older Kairos can still read and write the same database.

A span is one of `work` (starting or working), `person` (waits for you), `held` (queued or held for a free
place, or waiting while its machine is away), `checks` (lies over a `work` span: the project's check
runs), `gap` (not measured) and `over` (ended or failed: kept nowhere, so it is not written). A session
that Kairos never recorded (one from before this was kept) has no spans, and is counted as unmeasured,
never guessed. A session that marks its checks with `mark_phase` (one call) has them counted apart; any
change of its state brings the phase back to working.

The hub's time is the clock's, but never less than the highest moment the hub has kept
(`clock_beat.high`): a clock that goes back stands still until it passes that moment, so no stretch is
counted twice and no span is written before a moment already kept. The hub writes its last moment at work
(`clock_beat.at`, "sure") about every `BEAT_EVERY` seconds, from its tick, which also checks each
session's spans against its state. Where the hub cannot tell what happened (it starts again, the clock
jumped forward by more than `GAP`, a session changed by an older Kairos, a failure in keeping time), the
time since the last moment that is sure is a gap, and the session's spans open again in the state it has
now.

Time is seconds, kept as whole numbers per part, so the parts of a ticket add up to what it shows."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from kairos.errors import Refused

if TYPE_CHECKING:
    from kairos.store import Row, Store

logger = logging.getLogger(__name__)

PHASES = ('checks', 'working')  # what `mark_phase` may say: `working` closes the checks span
PARTS = ('working', 'checks', 'waiting', 'held')  # the parts of a ticket's time, in the order shown
TIME = (*PARTS, 'gap')  # and what was not measured
BEAT_EVERY = 10.0  # the hub writes its last moment at work at most this often
GAP = 60.0  # more seconds than this since the last moment: the hub was not seen, the time is not measured
ACTIVE = ('queued', 'starting', 'working', 'waiting', 'held')  # the states of a session that is not over

# Made after the sessions table is grown, since the spans name its columns in the code, not in the table.
SCHEMA = """
CREATE TABLE IF NOT EXISTS clock (
  id INTEGER PRIMARY KEY, session TEXT NOT NULL, project TEXT, ticket TEXT, kind TEXT NOT NULL,
  start REAL NOT NULL, end REAL);  -- end is NULL while the span lasts
CREATE INDEX IF NOT EXISTS clock_by_session ON clock (session, id);
CREATE INDEX IF NOT EXISTS clock_by_ticket ON clock (project, ticket);
CREATE INDEX IF NOT EXISTS clock_by_project_end ON clock (project, end);
CREATE TABLE IF NOT EXISTS clock_beat (
  id INTEGER PRIMARY KEY CHECK (id = 1), at REAL NOT NULL, high REAL NOT NULL);
-- Triggers of an earlier build of this, which called a function only that build registers: dropped here.
DROP TRIGGER IF EXISTS clock_session_new;
DROP TRIGGER IF EXISTS clock_session_moved;
"""

SPANS = 'SELECT c.session, c.kind, c.start, c.end FROM clock c'


def now() -> float:
    """The clock of the machine. A test may set it."""
    return time.time()


def _kind(state: str, away: int) -> str:
    """The kind of span a session in this state is in."""
    if state in ('starting', 'working'):
        return 'work'
    if state in ('queued', 'held') or (state == 'waiting' and away):
        return 'held'
    if state == 'waiting':
        return 'person'
    return 'over'


def _running(one: Row | None) -> bool:
    return one is not None and _kind(one['state'], one['away']) != 'over'


def _states(store: Store, ids: Iterable[str]) -> dict[str, Row]:
    found = list(ids)
    if not found:
        return {}
    marks = ', '.join('?' * len(found))
    rows = store.all(
        f'SELECT id, project, ticket, state, away FROM sessions WHERE id IN ({marks})',  # noqa: S608 - marks are ours
        *found,
    )
    return {row['id']: row for row in rows}


def _matching(store: Store, where: str, values: tuple[Any, ...]) -> list[str]:
    rows = store.all(f'SELECT id FROM sessions WHERE {where}', *values)  # noqa: S608 - the condition is the code's own
    return [row['id'] for row in rows]


def _candidates(store: Store) -> set[str]:
    """The sessions the hub keeps time of that are running, or have a span open."""
    rows = store.all(
        f'SELECT id FROM sessions WHERE state IN ({", ".join("?" * len(ACTIVE))})'  # noqa: S608 - our own words
        ' AND id IN (SELECT session FROM clock)',
        *ACTIVE,
    )
    open_ = store.all('SELECT DISTINCT session FROM clock WHERE end IS NULL')
    return {row['id'] for row in rows} | {row['session'] for row in open_}


def _at(store: Store) -> float:
    """The hub's time: the clock's, but never less than the highest moment kept. It keeps the highest one it
    has seen, so a clock that goes back stands still until it passes that moment."""
    at = now()
    row = store.one('SELECT high FROM clock_beat WHERE id = 1')
    if row is None:
        store.run('INSERT OR IGNORE INTO clock_beat (id, at, high) VALUES (1, ?, ?)', at, at)
        return at
    if at > row['high']:
        store.run('UPDATE clock_beat SET high = ? WHERE id = 1', at)
        return at
    return row['high']


def _sure(store: Store) -> float:
    """The last moment the hub is sure of: it checked every session's spans against its state then."""
    row = store.one('SELECT at FROM clock_beat WHERE id = 1')
    return row['at'] if row is not None else _at(store)


def up_for(store: Store) -> float:
    """For how long the hub has been at work without a gap: since it started, or since its machine woke up.
    0 when it woke up just now and no beat said so yet. What was heard before that says nothing of now. With
    no beat kept at all, nothing says it was ever away."""
    row = store.one('SELECT at, back FROM clock_beat WHERE id = 1')
    if row is None:
        return now()
    return 0.0 if now() - row['at'] > GAP else now() - row['back']


class _Lost(Exception):
    """The database rolled the whole change back under a failing statement (a full disk does that), so nothing
    of the change stands. `error` is the error of that statement: the true one."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(str(error))
        self.error = error


def _keeping[R](store: Store, fn: Callable[[], R]) -> tuple[bool, R | None, BaseException | None]:
    """Runs `fn` in a savepoint of its own. When it fails, what it did is undone, the failure is logged, and
    the result says so: the time is then marked as not measured, and the write it belongs to still stands
    (unless the database rolled that back too, see `_standing`)."""
    try:
        with store.change():
            return True, fn(), None
    except Exception as error:
        logger.warning(
            'Kairos could not keep the time of a session; that stretch is not measured', exc_info=True
        )
        return False, None, error


def _standing(store: Store, error: BaseException | None) -> None:
    """Once a statement failed, the transaction may be gone: nothing more may run in what is left of it. Then
    the change is lost, and `_Lost` says so with the error that lost it."""
    if not store.standing():
        raise _Lost(error or sqlite3.OperationalError('the database rolled the change back'))


def around[R](store: Store, where: str, values: tuple[Any, ...], write: Callable[[], R]) -> R:
    """The one way a session is written: `Store` does it for the `sessions` table, and the few raw writes name
    their own sessions. `where` is the condition that finds the sessions the write may change, with its
    values, and `write` makes the change. The write is made first and stands whatever happens to the time.

    On a full disk SQLite may roll the whole transaction back under the span's insert, the write with it. A
    write made alone (no change around it) is then made once more, without keeping its time; the time is then
    not measured, as any change nobody kept. Inside a larger change the true error is raised, and that change
    fails whole: nothing of it stands, and nothing is left half done."""
    alone = not store.changing()
    try:
        with store.change():
            read_ok, read, error = _keeping(store, lambda: _read(store, where, values))
            _standing(store, error)
            done = write()
            kept = False
            if read_ok:
                kept, _, error = _keeping(store, lambda: _keep(store, where, values, *read))  # type: ignore[misc]
                _standing(store, error)
            if not kept:
                seen, before = read if read_ok and read else (None, None)  # type: ignore[misc]
                _, _, error = _keeping(store, lambda: _fault(store, seen, before))
                _standing(store, error)
            return done
    except _Lost as lost:
        if not alone:
            raise lost.error from None
    with store.change():
        return write()


def _read(store: Store, where: str, values: tuple[Any, ...]) -> tuple[set[str], dict[str, Row]]:
    seen = set(_matching(store, where, values))
    return seen, _states(store, seen)


def _keep(store: Store, where: str, values: tuple[Any, ...], seen: set[str], before: dict[str, Row]) -> None:
    at = _at(store)
    ids = seen | set(_matching(store, where, values))
    after = _states(store, ids)
    for id in sorted(ids):
        _changed(store, id, before.get(id), after.get(id), at)


def _changed(store: Store, id: str, was: Row | None, now_: Row | None, at: float) -> None:
    if was is not None and not kept(store, id):
        return  # from before the hub kept times: unmeasured, not guessed
    if now_ is None:
        _lose(store, id, _sure(store), at, None, alive=_running(was))  # the session is gone
        return
    kind = _kind(now_['state'], now_['away'])
    if was is not None:
        expected = set() if _kind(was['state'], was['away']) == 'over' else {_kind(was['state'], was['away'])}
        if _has_gap(store, id) or _open_kinds(store, id) != expected:
            # The spans do not fit the state read before this write: an older Kairos changed it, at a time
            # after the last moment that is sure. That stretch is not measured.
            _lose(store, id, _sure(store), at, now_, alive=_running(was))
            return
        if (
            kind == _kind(was['state'], was['away'])
            and was['project'] == now_['project']
            and (was['ticket'] == now_['ticket'])
        ):
            if was['state'] != now_['state']:
                _close(store, at, session=id, kind='checks')  # the phase goes back to working
            return
    _close(store, at, session=id)
    if kind != 'over':
        _open(store, id, kind, now_['project'], now_['ticket'], at)


def _open_kinds(store: Store, id: str) -> set[str]:
    """The kinds of the measured spans that are open for a session: work, person and held."""
    rows = store.all(
        'SELECT DISTINCT kind FROM clock WHERE session = ? AND end IS NULL'
        " AND kind NOT IN ('checks', 'gap', 'over')",
        id,
    )
    return {row['kind'] for row in rows}


def _has_gap(store: Store, id: str) -> bool:
    return store.one("SELECT 1 FROM clock WHERE session = ? AND end IS NULL AND kind = 'gap'", id) is not None


def _open(store: Store, session: str, kind: str, project: str | None, ticket: str | None, at: float) -> None:
    store.add('clock', session=session, project=project, ticket=ticket, kind=kind, start=at)


def _close(store: Store, at: float, session: str | None = None, kind: str | None = None) -> None:
    """Ends the open spans (of the session, of the kind) at `at`, and never before they began."""
    where, values = 'end IS NULL', [at]
    if session is not None:
        where += ' AND session = ?'
        values.append(session)
    if kind is not None:
        where += ' AND kind = ?'
        values.append(kind)
    store.run(f'UPDATE clock SET end = max(start, ?) WHERE {where}', *values)  # noqa: S608 - our own words


Stretch = tuple[float, str | None, str | None]  # where a measured span was cut, with its project and ticket


def _cut(store: Store, id: str, lo: float) -> tuple[float, list[Stretch]]:
    """Ends the open spans of a session at the moment each is sure of: `lo`, or later where it began later,
    and never before what was ended before. Returns that `lo` and, for each measured span, the moment it
    was cut at."""
    last = store.one('SELECT MAX(end) AS last FROM clock WHERE session = ?', id)
    if last is not None and last['last'] is not None:
        lo = max(lo, last['last'])
    rows = store.all(
        'SELECT id, kind, start, project, ticket FROM clock WHERE session = ? AND end IS NULL', id
    )
    cut: list[Stretch] = []
    for row in rows:
        at = max(row['start'], lo)
        store.run('UPDATE clock SET end = ? WHERE id = ?', at, row['id'])
        if row['kind'] not in ('checks', 'over'):
            cut.append((at, row['project'], row['ticket']))
    return lo, cut


def _lose(store: Store, id: str, lo: float, at: float, one: Row | None, alive: bool) -> None:
    """Not measured from `lo` to `at` for the session: its open spans end at `lo`. The stretch is a gap when
    the session was running before the change nobody kept (`alive`): then it was running all along,
    whatever it is now. The session opens again at `at` in the state it has now (`one`), when it runs.
    Where it was not running before, a change may have happened at any time since `lo`, so no gap is
    shown: that time is not counted."""
    _, stretches = _cut(store, id, lo)
    if alive:
        for start, project, ticket in stretches:
            if at > start:
                store.add(
                    'clock', session=id, project=project, ticket=ticket, kind='gap', start=start, end=at
                )
    if _running(one):
        _open(store, id, _kind(one['state'], one['away']), one['project'], one['ticket'], at)


def _look(store: Store, ids: Iterable[str]) -> None:
    """A look at sessions, as a tick does: each one's spans are checked against its state now. A read looks
    too, so the time shown does not run on past a change that nobody kept."""
    found = list(ids)
    states = _states(store, found)
    lo, at = _sure(store), _at(store)
    for id in found:
        one = states.get(id)
        expected = {_kind(one['state'], one['away'])} - {'over'} if _running(one) else set()
        if _has_gap(store, id) or _open_kinds(store, id) != expected:
            _lose(store, id, lo, at, one, alive=_running(one))


def _fault(store: Store, seen: set[str] | None, before: dict[str, Row] | None) -> None:
    """A failure in keeping time. The open spans of the sessions end at the last moment that is sure. Where a
    session was running before the write (`before`, read in time), the time since is not measured: an open gap
    while it runs, which ends at its next change or the hub's next tick, or a gap to now when the write ended
    it. Writes only raw SQL, so it does not depend on the function that failed."""
    if seen is None:
        seen = {row['session'] for row in store.all('SELECT DISTINCT session FROM clock WHERE end IS NULL')}
    states = _states(store, seen)
    sure = _sure(store)
    at = _at(store)
    for id in sorted(seen):
        one = states.get(id)
        alive = before is not None and _running(before.get(id))
        _, stretches = _cut(store, id, sure)
        if not alive:
            continue
        for start, project, ticket in stretches:
            if _running(one):
                store.run(
                    'INSERT INTO clock (session, project, ticket, kind, start, end)'
                    ' VALUES (?, ?, ?, ?, ?, NULL)',
                    id, project, ticket, 'gap', start,
                )  # fmt: skip
            elif at > start:
                store.run(
                    'INSERT INTO clock (session, project, ticket, kind, start, end)'
                    ' VALUES (?, ?, ?, ?, ?, ?)',
                    id, project, ticket, 'gap', start, at,
                )  # fmt: skip


def mark(store: Store, session: str, phase: str) -> None:
    """A session says what it does now: `checks` while the project's check runs, `working` when it ends. Only
    the checks span is closed by `working`; the spans of the state are the hub's own."""
    if phase not in PHASES:
        raise Refused("Say `checks` before the project's check runs, and `working` when it is over.")
    with store.change():
        one = store.one('SELECT project, ticket, state, away FROM sessions WHERE id = ?', session)
        if one is None:
            raise Refused('Kairos does not know this session.', 404)
        at = _at(store)
        _close(store, at, session=session, kind='checks')
        if (
            phase == 'checks'
            and one['ticket']
            and _kind(one['state'], one['away']) == 'work'
            and kept(store, session)
        ):
            _open(store, session, 'checks', one['project'], one['ticket'], at)
    store.tell(one['project'] or '', 'tickets')


def beat(store: Store, first: bool = False) -> None:
    """Called by the hub's tick, and once when it starts (`first`). When it starts, or more than `GAP` seconds
    passed since the last moment that is sure, the stretch since then is not measured, and the sessions open
    again now in the state they have now. Otherwise each session's spans are checked against its state, and a
    session that does not fit is not measured since that moment. The last moment that is sure is written about
    every `BEAT_EVERY` seconds."""
    with store.change():
        at = _at(store)
        last = _sure(store)
        if first or at - last > GAP:
            ids = _candidates(store)
            states = _states(store, ids)
            for id in sorted(ids):
                one = states.get(id)
                _lose(store, id, last, at, one, alive=_running(one))
            store.run('UPDATE clock_beat SET at = ?, back = ? WHERE id = 1', at, at)
            return
        ids = _candidates(store)
        states = _states(store, ids)
        for id in sorted(ids):
            one = states.get(id)
            expected = {_kind(one['state'], one['away'])} - {'over'} if _running(one) else set()
            if _has_gap(store, id) or _open_kinds(store, id) != expected:
                _lose(store, id, last, at, one, alive=_running(one))
        if at - last >= BEAT_EVERY:
            store.run('UPDATE clock_beat SET at = ? WHERE id = 1', at)


def _tally(rows: Iterable[Row], lo: float, hi: float, at: float) -> dict[str, int]:
    """The parts of the time in the window `lo` to `hi`, of spans grouped by session."""
    by_session: dict[str, list[Row]] = {}
    for row in rows:
        by_session.setdefault(row['session'], []).append(row)
    total = dict.fromkeys(TIME, 0.0)
    for spans in by_session.values():
        work = _clipped(spans, 'work', lo, hi, at)
        checks = _clipped(spans, 'checks', lo, hi, at)
        inside = sum(
            max(0.0, min(b, d) - max(a, c)) for a, b in checks for c, d in work
        )  # the spans of one kind do not overlap, so this is the time of the checks within the work
        rest = sum(b - a for a, b in work) - inside
        total['checks'] += inside
        total['working'] += rest
        total['waiting'] += sum(b - a for a, b in _clipped(spans, 'person', lo, hi, at))
        total['held'] += sum(b - a for a, b in _clipped(spans, 'held', lo, hi, at))
        total['gap'] += sum(b - a for a, b in _clipped(spans, 'gap', lo, hi, at))
    return {part: round(total[part]) for part in TIME}


def _clipped(spans: list[Row], kind: str, lo: float, hi: float, at: float) -> list[tuple[float, float]]:
    out = []
    for span in spans:
        if span['kind'] != kind:
            continue
        a, b = max(span['start'], lo), min(span['end'] if span['end'] is not None else at, hi)
        if b > a:
            out.append((a, b))
    return out


def kept(store: Store, session: str) -> bool:
    """Whether the hub kept the spans of this session: a session from before that has none."""
    return store.one('SELECT 1 FROM clock WHERE session = ? LIMIT 1', session) is not None


def of_ticket(store: Store, project: str, key: str) -> Row:
    """The parts of a ticket's time, how many of its sessions the hub did not keep the time of, and whether a
    session on it is running now (its time still counts up)."""
    with store.change():
        _look(store, [row['session'] for row in store.all(
            'SELECT DISTINCT session FROM clock WHERE project = ? AND ticket = ?',
            project,
            key,
        )])  # fmt: skip
    rows = store.all(f'{SPANS} WHERE c.project = ? AND c.ticket = ?', project, key)
    unmeasured = store.one(
        'SELECT COUNT(*) AS n FROM sessions s WHERE s.project = ? AND (s.ticket = ? OR EXISTS'
        ' (SELECT 1 FROM json_each(s.earlier) WHERE value = ?))'
        ' AND NOT EXISTS (SELECT 1 FROM clock c WHERE c.session = s.id)',
        project,
        key,
        f'{project}/{key}',
    )
    running = any(row['end'] is None and row['kind'] not in ('over', 'gap') for row in rows)
    return {
        **_tally(rows, 0, float('inf'), _at(store)),
        'unmeasured': unmeasured['n'] if unmeasured else 0,
        'running': running,
    }


def week_windows(at: float, count: int) -> list[tuple[str, float, float]]:
    """The last `count` weeks, the newest first, as (the day it begins on, from, to). A week runs from Monday
    0:00 to the next Monday 0:00 by the clock of the hub. The one place that says where a week is: time per
    week and the work finished per week both count by it."""
    this = datetime.fromtimestamp(at).replace(hour=0, minute=0, second=0, microsecond=0)
    monday = this - timedelta(days=this.weekday())
    out = []
    for n in range(count):
        begins = monday - timedelta(weeks=n)
        out.append((begins.date().isoformat(), begins.timestamp(), (begins + timedelta(weeks=1)).timestamp()))
    return out


def yesterday(at: float) -> tuple[str, float, float]:
    """The day before this one, as (its date, from, to): from midnight to midnight by the clock of the hub."""
    today = datetime.fromtimestamp(at).replace(hour=0, minute=0, second=0, microsecond=0)
    begins = today - timedelta(days=1)
    return begins.date().isoformat(), begins.timestamp(), today.timestamp()


def weeks(store: Store, project: str, count: int = 8) -> list[Row]:
    """The parts of the time of all the project's sessions, per week, the newest first.
    A week is as `week_windows` says. Time that ran over a Monday counts in both weeks."""
    with store.change():
        _look(store, [row['session'] for row in store.all(
            'SELECT DISTINCT session FROM clock WHERE project = ?', project)])  # fmt: skip
    at = _at(store)
    windows = week_windows(at, count)
    first = windows[-1][1]
    rows = store.all(
        f'{SPANS} WHERE c.project = ? AND (c.end IS NULL OR c.end > ?)',
        project,
        first,
    )
    return [{'week': day, **_tally(rows, lo, hi, at)} for day, lo, hi in windows]
