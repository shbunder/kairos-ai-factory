"""How fast a project's work goes, from its board's own activity: the stories finished per week, the time
from ready to done, and the time tickets sit in each state, so the slowest step shows. Nothing else is
counted, and nothing is guessed: what the activity does not show is counted as a hole, and said so.

The record is the activity. A ticket's `new` line says the state it was added in (where Kairos keeps that;
an older line does not). Each `move` line says the state it went to, by its title, so a state taken out
since still has its time. A ticket's time in a state runs from the line that brought it there to the next
move, and a ticket that went back and forth counts all of it in each state.

Not timed: a stretch that begins or ends at a move Kairos made itself (speaker `kairos`). When a version
starts, Kairos closes many finished tickets at one moment; that is not when their work was done, so such a
move counts apart. Before the board's first line nothing is known, and a project's speed before Kairos is
not in the board.
"""

import statistics
from collections.abc import Iterable
from typing import Any

from kairos import clock, projects, tickets
from kairos.store import Row, Store
from kairos.who import KAIROS

HUB = KAIROS.kind  # the speaker of a move Kairos made itself
WEEKS = 8  # as many weeks as the time per week shows


def flow(store: Store, project: str, weeks: int = WEEKS) -> Row:
    settings = projects.get(store, project)['settings']
    states = settings['states']
    backlog = [s['title'] for s in states if s['column'] == 'backlog']
    ready = backlog[-1] if backlog else ''  # the state `ready` picks from: the last of the backlog
    done = next(s['title'] for s in states if s['id'] == tickets.passed_state(settings))
    kinds = {
        row['key']: row['type']
        for row in store.all('SELECT key, type FROM tickets WHERE project = ?', project)
    }
    lines: dict[str, list[Row]] = {}
    for line in store.all(
        "SELECT ticket, kind, speaker, names, at FROM activity WHERE project = ? AND kind IN ('new', 'move')"
        ' AND ticket IS NOT NULL ORDER BY id',
        project,
    ):  # fmt: skip
        lines.setdefault(line['ticket'], []).append(line)

    visits: list[Row] = []  # a stretch in a state: its state, start and end (None while it lasts)
    finished: list[Row] = []  # a move into the done state: when, by whom, and when it last came to ready
    holes = {'start': 0, 'unrecorded': 0}
    for key, kind in kinds.items():
        mine = lines.get(key, [])
        if not mine:
            holes['unrecorded'] += 1
            continue
        if mine[0]['kind'] != 'new' or not (mine[0]['names'] or {}).get('state'):
            holes['start'] += 1  # the state it began in is not in the activity: nothing before its first move
        walked_visits, walked_done = _walk(mine, kind == 'story', ready, done)
        visits += walked_visits
        finished += walked_done

    now = clock.now()
    first = store.one('SELECT MIN(at) AS first FROM activity WHERE project = ?', project)
    return {
        'since': first['first'] if first else None,
        'ready': ready,
        'done': done,
        'weeks': _weeks(finished, now, weeks),
        'finished': _finished(finished),
        'states': _states(settings, visits),
        'holes': {
            **holes,
            'visits_by_kairos': sum(1 for v in visits if v['end_by_kairos']),
            'closed_by_kairos': sum(1 for f in finished if f['story'] and f['by_kairos']),
            'no_ready': sum(1 for f in finished if f['story'] and not f['by_kairos'] and f['ready'] is None),
        },
    }


def _walk(lines: list[Row], story: bool, ready: str, done: str) -> tuple[list[Row], list[Row]]:
    """One ticket's lines, in order: the stretches it was in, and each move into done."""
    visits: list[Row] = []
    finished: list[Row] = []
    open_: Row | None = None  # the stretch it is in now
    ready_at: float | None = None  # when it last came to ready
    for line in lines:
        state = (line['names'] or {}).get('state')
        if not state:
            continue  # a line from before states were kept says nothing about one
        at, by_kairos = line['at'], line['speaker'] == HUB
        if open_ is not None:
            open_ |= {'end': at, 'end_by_kairos': by_kairos}
            visits.append(open_)
        open_ = {
            'state': state,
            'start': at,
            'end': None,
            'start_by_kairos': by_kairos,
            'end_by_kairos': False,
        }
        if state == ready:
            ready_at = at
        if line['kind'] == 'move' and state == done:
            finished.append({'at': at, 'by_kairos': by_kairos, 'story': story, 'ready': ready_at})
            ready_at = None
    if open_ is not None:
        visits.append(open_)
    return visits, finished


def _timed(visit: Row) -> bool:
    """A stretch that begins and ends at moves of people or agents: the time it lasted is known."""
    return visit['end'] is not None and not visit['end_by_kairos'] and not visit['start_by_kairos']


def _median(values: Iterable[float]) -> int | None:
    found = list(values)
    return round(statistics.median(found)) if found else None


def _weeks(finished: list[Row], now: float, count: int) -> list[Row]:
    """Stories finished per week, the newest first. Those a move of Kairos closed are counted apart."""
    out = []
    for day, lo, hi in clock.week_windows(now, count):
        here = [f for f in finished if f['story'] and lo <= f['at'] < hi]
        out.append({
            'week': day,
            'stories': sum(1 for f in here if not f['by_kairos']),
            'closed_by_kairos': sum(1 for f in here if f['by_kairos']),
        })  # fmt: skip
    return out


def _finished(finished: list[Row]) -> dict[str, Any]:
    """Stories finished by people or agents, and how long they took from ready to done. A story Kairos closed
    is not timed: its moment is not when its work was done."""
    by_others = [f for f in finished if f['story'] and not f['by_kairos']]
    timed = [f['at'] - f['ready'] for f in by_others if f['ready'] is not None]
    return {'stories': len(by_others), 'timed': len(timed), 'median': _median(timed)}


def _states(settings: Row, visits: list[Row]) -> list[Row]:
    """Each state of the project and each title the activity names: the ones taken out since are kept, after
    the others. `column`: None for a state that is no longer in the project."""
    known = {s['title']: s['column'] for s in settings['states']}
    titles = list(known) + list(dict.fromkeys(v['state'] for v in visits if v['state'] not in known))
    out = []
    for title in titles:
        here = [v for v in visits if v['state'] == title]
        timed = [round(v['end'] - v['start']) for v in here if _timed(v)]
        out.append({
            'state': title,
            'column': known.get(title),
            'visits': len(timed),
            'median': _median(timed),
            'total': sum(timed),
            'standing': sum(1 for v in here if v['end'] is None),
            'not_timed': sum(1 for v in here if v['end'] is not None and not _timed(v)),
        })  # fmt: skip
    return out


DAYS = 7  # the window of the first page's row, in days
WEEK = DAYS * 86400.0


def glance(store: Store, project: str) -> Row:
    """What the first page's row of a project shows: the tickets done and dropped (counted from the states,
    not by name), how many tickets people or agents moved to done this week and on each of its days (24 hours
    each, the last one ends now), every state with its count, and how the backlog changed over the last seven
    days.

    The backlog's change counts each move that enters or leaves the backlog: a new ticket in it, a ticket
    taken out of it, dropped out of it, or sent back to it. A move from a state the activity does not name is
    not counted, as its earlier state is not known. A move Kairos made counts too: it did change the backlog.
    A project younger than the window says from when (`since`); nothing before its creation is compared."""
    now = clock.now()
    row = projects.get(store, project)
    states = row['settings']['states']
    column = {s['id']: s['column'] for s in states}
    column_of_title = {s['title']: s['column'] for s in states}
    done = tickets.passed_state(row['settings'])
    done_title = next(s['title'] for s in states if s['id'] == done)
    counts = {
        line['state']: line['n']
        for line in store.all(
            'SELECT state, COUNT(*) AS n FROM tickets WHERE project = ? GROUP BY state', project
        )
    }
    closed = sum(n for state, n in counts.items() if column.get(state) == 'closed')
    lo = now - WEEK
    # The lines of the window, each with the state its ticket had before it: only these are looked at.
    lines = store.all(
        "SELECT a.ticket, a.kind, a.speaker, a.at, json_extract(a.names, '$.state') AS state,"
        " (SELECT json_extract(b.names, '$.state') FROM activity b WHERE b.project = a.project"
        "  AND b.ticket = a.ticket AND b.id < a.id AND b.kind IN ('new', 'move')"
        "  AND json_extract(b.names, '$.state') IS NOT NULL ORDER BY b.id DESC LIMIT 1) AS before"
        " FROM activity a WHERE a.project = ? AND a.kind IN ('new', 'move') AND a.ticket IS NOT NULL"
        " AND a.at >= ? AND json_extract(a.names, '$.state') IS NOT NULL ORDER BY a.id",
        project,
        lo,
    )  # fmt: skip
    days = [0] * DAYS
    entered = left = 0
    for line in lines:
        if line['kind'] == 'move' and line['before'] is None:
            continue  # its earlier state is not in the activity
        if line['kind'] == 'move' and line['state'] == done_title and line['speaker'] != HUB:
            days[min(DAYS - 1, int((line['at'] - lo) / (WEEK / DAYS)))] += 1
        before = column_of_title.get(line['before']) if line['before'] is not None else ''
        after = column_of_title.get(line['state'])
        if before is None or after is None:
            continue  # a state taken out since: its column is not known
        if after == 'backlog' and before != 'backlog':
            entered += 1
        if before == 'backlog' and after != 'backlog':
            left += 1
    created = row['created']
    return {
        'done': counts.get(done, 0),
        'dropped': closed - counts.get(done, 0),
        'finished_week': sum(days),
        'finished_days': days,
        'backlog_change': entered - left,
        'since': created if created > lo else None,
        'states': [
            {'id': s['id'], 'title': s['title'], 'column': s['column'], 'n': counts.get(s['id'], 0)}
            for s in states
        ],
    }
