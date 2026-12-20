"""Where the time of a ticket went: per session, how long it worked, ran the project's checks, landed, waited
for a person, or was held for a place or its machine away.

The hub writes the spans itself. Triggers on `sessions` open and close a span whenever a session's state, its
`away` flag, its ticket or its project changes, so no code path that changes a session can forget it. A span
is one of `work` (starting or working), `person` (waits for you), `held` (queued or held for a free place, or
waiting while its machine is away) and `over` (ended or failed: counted nowhere). A session that Kairos never
recorded (one from before this was kept) has no spans at all, and is counted as unmeasured, never guessed.

A session may also mark its checks with one call, `mark_phase`. A `checks` span lies over the `work` spans of
its session: its time is checks, not working. A lander's remaining work time is landing. A session that never
marks its checks counts its time as working.

Time is seconds, kept as whole numbers per part, so the parts of a ticket add up to what it shows.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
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


def now() -> float:
    """The clock of the hub. The triggers call it too, so a test may set the time for both."""
    return time.time()


def _kind(row: str) -> str:
    """The span a session in this row is in, as SQL: see the module."""
    return (
        f"CASE WHEN {row}.state IN ('starting', 'working') THEN 'work'"
        f" WHEN {row}.state IN ('queued', 'held')"
        f" OR ({row}.state = 'waiting' AND {row}.away = 1) THEN 'held'"
        f" WHEN {row}.state = 'waiting' THEN 'person' ELSE 'over' END"
    )


_NEW, _OLD = _kind('NEW'), _kind('OLD')
_MOVED = 'OLD.ticket IS NOT NEW.ticket OR OLD.project IS NOT NEW.project'  # the span is of another ticket

# Made after the sessions table is grown, since the triggers name its newest columns.
SCHEMA = """
CREATE TABLE IF NOT EXISTS clock (
  id INTEGER PRIMARY KEY, session TEXT NOT NULL, project TEXT, ticket TEXT, kind TEXT NOT NULL,
  start REAL NOT NULL, end REAL);  -- end is NULL while the span lasts
CREATE INDEX IF NOT EXISTS clock_by_session ON clock (session, id);
CREATE INDEX IF NOT EXISTS clock_by_ticket ON clock (project, ticket);
"""

TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS clock_session_new AFTER INSERT ON sessions BEGIN
  INSERT INTO clock (session, project, ticket, kind, start)
  VALUES (NEW.id, NEW.project, NEW.ticket, {_NEW}, NEW.started);
END;
CREATE TRIGGER IF NOT EXISTS clock_session_moved AFTER UPDATE ON sessions
WHEN (({_OLD}) IS NOT ({_NEW}) OR {_MOVED})
  AND EXISTS (SELECT 1 FROM clock WHERE session = NEW.id)
BEGIN
  UPDATE clock SET end = kairos_now() WHERE session = NEW.id AND end IS NULL
    AND (kind <> 'checks' OR {_NEW} = 'over' OR {_MOVED});
  INSERT INTO clock (session, project, ticket, kind, start)
  VALUES (NEW.id, NEW.project, NEW.ticket, {_NEW}, kairos_now());
END;
"""  # noqa: S608 - our own words


def install(db: Any) -> None:
    """Gives a connection what the triggers call, and makes them, once the sessions have their columns."""
    db.create_function('kairos_now', 0, lambda: now())
    db.executescript(TRIGGERS)


def mark(store: Store, session: str, phase: str) -> None:
    """A session says what it does now: `checks` while the project's check runs, `working` when it ends. Only
    the checks span is closed by `working`; the spans of the state are the hub's own."""
    if phase not in PHASES:
        raise Refused("Say `checks` before the project's check runs, and `working` when it is over.")
    with store.change():
        one = store.one('SELECT project, ticket FROM sessions WHERE id = ?', session)
        if one is None:
            raise Refused('Kairos does not know this session.', 404)
        at = now()
        store.run(
            "UPDATE clock SET end = ? WHERE session = ? AND kind = 'checks' AND end IS NULL", at, session
        )
        if phase == 'checks' and one['ticket'] and kept(store, session):
            store.add(
                'clock',
                session=session,
                project=one['project'],
                ticket=one['ticket'],
                kind='checks',
                start=at,
            )
    store.tell(one['project'] or '', 'tickets')


def kept(store: Store, session: str) -> bool:
    """Whether the hub kept the spans of this session: a session from before that has none."""
    return store.one('SELECT 1 FROM clock WHERE session = ? LIMIT 1', session) is not None


def _tally(rows: Iterable[Row], lo: float, hi: float, at: float) -> dict[str, int]:
    """The parts of the time in the window `lo` to `hi`, of spans grouped by session."""
    by_session: dict[str, list[Row]] = {}
    for row in rows:
        by_session.setdefault(row['session'], []).append(row)
    total = dict.fromkeys(PARTS, 0.0)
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
    return {part: round(total[part]) for part in PARTS}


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
    """The parts of a ticket's time, and how many of its sessions the hub did not keep the time of."""
    rows = store.all(
        "SELECT c.session, c.kind, c.start, c.end, COALESCE(s.role, '') AS role FROM clock c"
        ' LEFT JOIN sessions s ON s.id = c.session WHERE c.project = ? AND c.ticket = ?',
        project,
        key,
    )
    unmeasured = store.one(
        'SELECT COUNT(*) AS n FROM sessions s WHERE s.project = ? AND (s.ticket = ? OR EXISTS'
        ' (SELECT 1 FROM json_each(s.earlier) WHERE value = ?))'
        ' AND NOT EXISTS (SELECT 1 FROM clock c WHERE c.session = s.id)',
        project,
        key,
        f'{project}/{key}',
    )
    return {**_tally(rows, 0, float('inf'), now()), 'unmeasured': unmeasured['n'] if unmeasured else 0}


def weeks(store: Store, project: str, count: int = 8) -> list[Row]:
    """The parts of the time of all the project's sessions, per week, the newest first.
    A week runs from Monday 0:00 to the next Monday 0:00 by the clock of the hub. Time that ran over a Monday
    counts in both weeks."""
    at = now()
    this = datetime.fromtimestamp(at).replace(hour=0, minute=0, second=0, microsecond=0)
    monday = this - timedelta(days=this.weekday())
    starts = [monday - timedelta(weeks=n) for n in range(count)]
    first = starts[-1].timestamp()
    rows = store.all(
        "SELECT c.session, c.kind, c.start, c.end, COALESCE(s.role, '') AS role FROM clock c"
        ' LEFT JOIN sessions s ON s.id = c.session WHERE c.project = ? AND (c.end IS NULL OR c.end > ?)',
        project,
        first,
    )
    out = []
    for begins in starts:
        lo = begins.timestamp()
        hi = (begins + timedelta(weeks=1)).timestamp()
        out.append({'week': begins.date().isoformat(), **_tally(rows, lo, hi, at)})
    return out
