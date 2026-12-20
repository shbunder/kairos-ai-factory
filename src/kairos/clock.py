"""Where the time of a ticket went: per session, how long it worked, ran the project's checks, landed, waited
for a person, or was held for a place or its machine away. Also what was not measured: the stretches when the
hub was not running, or its clock went back.

Every write that changes a session goes through `around`, which reads the session before and after the
write, in the same transaction, and closes or opens its spans. A span is one of `work` (starting or
working), `person` (waits for you), `held` (queued or held for a free place, or waiting while its machine
is away), `over` (ended or failed: counted nowhere), `checks` (lies over the `work` span: the project's
check runs) and `gap` (not measured). No trigger does this, so an older Kairos can still read and write
the same database.

A session that Kairos never recorded (one from before this was kept) has no spans at all, and is counted
as unmeasured, never guessed. A session that marks its checks with `mark_phase` (one call) has them
counted apart; any change of its state brings the phase back to working. A lander's remaining work time
is landing.

The hub writes its last moment at work (`beat`), at most every `BEAT_EVERY` seconds. When it starts, or a tick
finds more than `GAP` seconds since that moment, the open spans close there, the stretch in between is a gap,
and each session opens again now in the state it has now. A clock that goes back is a gap too, once, and the
hub's time does not go back: a span is never written before the last moment kept, so no span is negative.

Time is seconds, kept as whole numbers per part, so the parts of a ticket add up to what it shows.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from kairos.errors import Refused

if TYPE_CHECKING:
    from kairos.store import Row, Store

LANDER = 'lander'  # the role that lands: all its work, but the checks, is landing
PHASES = ('checks', 'working')  # what `mark_phase` may say: `working` closes the checks span
PARTS = (
    'working',
    'checks',
    'landing',
    'waiting',
    'held',
)  # the parts of a ticket's time, in the order shown
TIME = (*PARTS, 'gap')  # and what was not measured
BEAT_EVERY = 10.0  # the hub writes its last moment at most this often
GAP = 60.0  # more seconds than this since the last moment: the hub was not seen, the time is not measured

# Made after the sessions table is grown, since the spans name its columns in the code, not in the table.
SCHEMA = """
CREATE TABLE IF NOT EXISTS clock (
  id INTEGER PRIMARY KEY, session TEXT NOT NULL, project TEXT, ticket TEXT, kind TEXT NOT NULL,
  start REAL NOT NULL, end REAL);  -- end is NULL while the span lasts
CREATE INDEX IF NOT EXISTS clock_by_session ON clock (session, id);
CREATE INDEX IF NOT EXISTS clock_by_ticket ON clock (project, ticket);
CREATE INDEX IF NOT EXISTS clock_by_project_end ON clock (project, end);
CREATE TABLE IF NOT EXISTS clock_beat (
  id INTEGER PRIMARY KEY CHECK (id = 1), at REAL NOT NULL, behind INTEGER NOT NULL DEFAULT 0);
-- Triggers of an earlier build of this, which called a function only that build registers: dropped here.
DROP TRIGGER IF EXISTS clock_session_new;
DROP TRIGGER IF EXISTS clock_session_moved;
"""

SPANS = (
    "SELECT c.session, c.kind, c.start, c.end, COALESCE(s.role, '') AS role FROM clock c"
    ' LEFT JOIN sessions s ON s.id = c.session'
)


def now() -> float:
    """The clock of the hub. A test may set it."""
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


def around[T](store: Store, where: str, values: tuple[Any, ...], write: Callable[[], T]) -> T:
    """The one way a session is written: `Store` does it for the `sessions` table, and the few raw writes name
    their own sessions. `where` is the condition that finds the sessions the write may change, with its
    values, and `write` makes the change. The rows are read before and after it, in the same transaction,
    and the spans of each that changed are closed and opened."""
    with store.change():
        seen = set(_matching(store, where, values))
        before = _states(store, seen)
        done = write()
        ids = seen | set(_matching(store, where, values))
        after = _states(store, ids)
        at = _at(store)
        for id in sorted(ids):
            _changed(store, id, before.get(id), after.get(id), at)
    return done


def _changed(store: Store, id: str, was: Row | None, now_: Row | None, at: float) -> None:
    if was is not None and not kept(store, id):
        return  # from before the hub kept times: unmeasured, not guessed
    if now_ is None:
        _close(store, at, session=id)
        return
    kind = _kind(now_['state'], now_['away'])
    if (
        was is not None
        and _kind(was['state'], was['away']) == kind
        and was['project'] == now_['project']
        and (was['ticket'] == now_['ticket'])
    ):
        if was['state'] != now_['state']:
            _close(store, at, session=id, kind='checks')  # the phase goes back to working
        return
    _close(store, at, session=id)
    _open(store, id, kind, now_['project'], now_['ticket'], at)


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


def _at(store: Store) -> float:
    """The time a span is written at: the clock's, but not before the last moment the hub was seen at work."""
    row = store.one('SELECT at FROM clock_beat WHERE id = 1')
    at = now()
    return max(at, row['at']) if row else at


def kept(store: Store, session: str) -> bool:
    """Whether the hub kept the spans of this session: a session from before that has none."""
    return store.one('SELECT 1 FROM clock WHERE session = ? LIMIT 1', session) is not None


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


def _gap(store: Store, lo: float, hi: float) -> None:
    """The stretch from `lo` to `hi` is not measured, for each session that has a span open."""
    if hi <= lo:
        return
    rows = store.all(
        'SELECT DISTINCT session, project, ticket FROM clock'
        " WHERE end IS NULL AND kind IN ('work', 'person', 'held')"
    )
    for row in rows:
        store.add(
            'clock',
            session=row['session'],
            project=row['project'],
            ticket=row['ticket'],
            kind='gap',
            start=lo,
            end=hi,
        )


def beat(store: Store, first: bool = False) -> None:
    """Called by the hub's tick, and once when it starts (`first`). Keeps the last moment it was seen at work.
    The hub was not seen between that moment and now when it starts, or when more than `GAP` seconds passed;
    the
    open spans close at that moment, the stretch is a gap, and each session with a span opens again now in the
    state it has now. When the clock goes back, the stretch it stood still is a gap, once."""
    with store.change():
        row = store.one('SELECT at, behind FROM clock_beat WHERE id = 1')
        at = now()
        if row is None:
            store.run('INSERT INTO clock_beat (id, at, behind) VALUES (1, ?, 0)', at)
            return
        last, behind = row['at'], row['behind']
        if at < last:
            if not behind:
                _gap(store, at, last)
                store.run('UPDATE clock_beat SET behind = 1 WHERE id = 1')
            return
        if first or at - last > GAP:
            _resume(store, last, at)
        elif at - last < BEAT_EVERY and not behind:
            return
        store.run('UPDATE clock_beat SET at = ?, behind = 0 WHERE id = 1', at)


def _resume(store: Store, last: float, at: float) -> None:
    ids = [row['session'] for row in store.all('SELECT DISTINCT session FROM clock WHERE end IS NULL')]
    _gap(store, last, at)
    _close(store, last)
    for id, one in _states(store, ids).items():
        _open(store, id, _kind(one['state'], one['away']), one['project'], one['ticket'], at)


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
        total['landing' if spans[0]['role'] == LANDER else 'working'] += rest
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


def of_ticket(store: Store, project: str, key: str) -> Row:
    """The parts of a ticket's time, how many of its sessions the hub did not keep the time of, and whether a
    session on it is running now (its time still counts up)."""
    rows = store.all(f'{SPANS} WHERE c.project = ? AND c.ticket = ?', project, key)
    unmeasured = store.one(
        'SELECT COUNT(*) AS n FROM sessions s WHERE s.project = ? AND (s.ticket = ? OR EXISTS'
        ' (SELECT 1 FROM json_each(s.earlier) WHERE value = ?))'
        ' AND NOT EXISTS (SELECT 1 FROM clock c WHERE c.session = s.id)',
        project,
        key,
        f'{project}/{key}',
    )
    running = any(row['end'] is None and row['kind'] != 'over' for row in rows)
    return {
        **_tally(rows, 0, float('inf'), _at(store)),
        'unmeasured': unmeasured['n'] if unmeasured else 0,
        'running': running,
    }


def weeks(store: Store, project: str, count: int = 8) -> list[Row]:
    """The parts of the time of all the project's sessions, per week, the newest first.
    A week runs from Monday 0:00 to the next Monday 0:00 by the clock of the hub. Time that ran over a Monday
    counts in both weeks."""
    at = _at(store)
    this = datetime.fromtimestamp(at).replace(hour=0, minute=0, second=0, microsecond=0)
    monday = this - timedelta(days=this.weekday())
    starts = [monday - timedelta(weeks=n) for n in range(count)]
    first = starts[-1].timestamp()
    rows = store.all(
        f'{SPANS} WHERE c.project = ? AND (c.end IS NULL OR c.end > ?)',
        project,
        first,
    )
    out = []
    for begins in starts:
        lo = begins.timestamp()
        hi = (begins + timedelta(weeks=1)).timestamp()
        out.append({'week': begins.date().isoformat(), **_tally(rows, lo, hi, at)})
    return out
