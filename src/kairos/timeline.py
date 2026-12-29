"""At work: the last twelve hours of a project on one time line (design/the-page, "At work"). The hub makes
the numbers and the times from what it keeps; the page only draws them.

- **Bars** are the spans of the clock (clock.py) of each session of a ticket, and the commands of its flow
  (jobs of kind `command`) from the moment a machine took one until its outcome came in. A command counts as
  at work. A span that still runs ends now; one that began before the twelve hours is cut at their start.
- **Bronze** is the time a session waited for a person (`person` spans). It is not at work, and takes no
  place: a session that waits for its owner takes none (scene.py).
- **A machine that was off** worked on nothing then: what its sessions seemed to do meanwhile is cut out of
  their bars, and its places are not among all the places there are (`machine_off`, kept by
  machines.seen_again; a machine that is off now is off since it was last seen).
- **Places in use** at a moment: the sessions at work then, of every project, that take a place on their
  machine (not the orchestrator, not one outside its machine), and the commands that run.
- **Came back**: a move of the ticket to an earlier state that is at work.

Times are seconds since the epoch, as everywhere in the hub. Bars of one kind that touch are one bar."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise

from kairos import clock, crew, hearing, projects, schedule, tickets
from kairos.errors import Refused
from kairos.floor import standstill
from kairos.floor.machines import machines
from kairos.floor.scene import _outside_agents
from kairos.floor.shared import AT_WORK, ON
from kairos.store import Row, Store
from kairos.who import Who

HOURS = 12
HOUR = 3600.0
LIVE = ('queued', 'starting', 'working', 'waiting', 'held')  # a session that still holds its ticket
ROOM = 3  # the places of a machine that says none, as scene.py counts them

Span = tuple[float, float]


@dataclass
class _Seen:
    """What the parts of the time line are made of."""

    store: Store
    who: Who
    settings: Row
    project: str
    every: list[Row]  # the machines
    sessions: list[Row]
    spans: dict[str, dict[str, list[Span]]]
    commands: list[Row]
    off: dict[str, list[Span]]
    lo: float
    hi: float


def at_work(store: Store, who: Who, project: str, hours: int = HOURS) -> Row:
    """The time line of `project`, for the page At work."""
    who.may_use(project)
    settings = projects.get(store, project)['settings']
    hi = clock.now()
    lo = hi - hours * HOUR
    # On or off by the hub's clock, as the rest of the time line, so that the parts say the same.
    every = [{**m, 'on': hi - m['seen'] < ON} for m in machines(store)]
    off = _off(store, every, lo, hi)
    sessions = store.all(
        'SELECT * FROM sessions WHERE ours = 1 AND lead_of IS NULL'
        ' AND (state IN (?, ?, ?, ?, ?) OR updated > ?)',
        *LIVE,
        lo,
    )
    spans = _spans(store, [s['id'] for s in sessions], lo, hi)
    commands = _commands(store, lo, hi)
    outside = {m['id']: _outside_agents(m) for m in every}

    # What took a place, of every project: the work of a session on its machine, and each command.
    used: list[tuple[str, Span]] = []
    for s in sessions:
        if s['agent'] in outside.get(s['machine'], set()):
            continue
        for span in _without(spans.get(s['id'], {}).get('work', []), off.get(s['machine'], [])):
            used.append((s['project'] or '', span))
    for job in commands:
        for span in _without([(job['start'], job['end'])], off.get(job['machine'], [])):
            used.append((job['project'], span))

    seen = _Seen(store, who, settings, project, every, sessions, spans, commands, off, lo, hi)
    rows = _rows(seen)
    groups = _machines(seen, rows)
    waits = [row for row in rows.values() if row['waits']]
    ours = sum(g['ours'] for g in groups)
    others = sum(g['others'] for g in groups)
    total = sum(_room(m) for m in every if m['on'])
    return {
        'now': hi,
        'since': lo,
        'hours': hours,
        'places': {
            'all': total,
            'ours': ours,
            'others': others,
            'line': _line(seen, used),
        },
        'waits': sorted(waits, key=_first),
        'machines': [g for g in groups if g['rows'] or g['others_row']],
        'finished': _finished(store, settings, project, lo, hi),
        'tonight': _tonight(store, project, hi),
        'log': _orchestrator(store, project),
        'quiet': ''
        if rows or any(g['others_row'] for g in groups)
        else _quiet(store, settings, project, every),
    }


# The parts of time


def _clip(spans: Iterable[Span], lo: float, hi: float) -> list[Span]:
    """Within the window, sorted, and those that touch or lie over each other as one."""
    out: list[Span] = []
    for start, end in sorted((max(s, lo), min(e, hi)) for s, e in spans):
        if end <= start:
            continue
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def _without(spans: Iterable[Span], holes: list[Span]) -> list[Span]:
    """The spans with the holes cut out of them."""
    out: list[Span] = []
    for start, end in spans:
        pieces = [(start, end)]
        for h0, h1 in holes:
            pieces = [p for a, b in pieces for p in ((a, min(b, h0)), (max(a, h1), b)) if p[1] > p[0]]
        out.extend(pieces)
    return out


def _off(store: Store, every: list[Row], lo: float, hi: float) -> dict[str, list[Span]]:
    """When each machine was off within the window: the stretches the hub kept, and since it was last seen for
    one that is off now. One that was never seen was off all along."""
    off: dict[str, list[Span]] = {m['id']: [] for m in every}
    for row in store.all('SELECT machine, start, end FROM machine_off WHERE end > ? AND start < ?', lo, hi):
        off.setdefault(row['machine'], []).append((row['start'], row['end']))
    for m in every:
        if not m['on']:
            off[m['id']].append((m['seen'] or lo, hi))
    return {name: _clip(spans, lo, hi) for name, spans in off.items()}


def _spans(store: Store, ids: list[str], lo: float, hi: float) -> dict[str, dict[str, list[Span]]]:
    """Per session, its spans at work and waiting for a person within the window. The checks lie over work."""
    found: dict[str, dict[str, list[Span]]] = {}
    for chunk in range(0, len(ids), 500):
        part = ids[chunk : chunk + 500]
        marks = ', '.join('?' * len(part))
        asked = (
            "SELECT session, kind, start, end FROM clock WHERE kind IN ('work', 'person')"  # noqa: S608
            f' AND session IN ({marks}) AND start < ? AND (end IS NULL OR end > ?)'
        )
        for row in store.all(
            asked,
            *part,
            hi,
            lo,
        ):
            found.setdefault(row['session'], {}).setdefault(row['kind'], []).append(
                (row['start'], row['end'] if row['end'] is not None else hi)
            )
    return {id: {kind: _clip(spans, lo, hi) for kind, spans in kinds.items()} for id, kinds in found.items()}


def _commands(store: Store, lo: float, hi: float) -> list[Row]:
    """The commands of the flows that ran within the window, of every project: from the moment their machine
    took them until their outcome came in, or until now while they run. Each with the tickets it is for."""
    marks = ', '.join('?' * len(hearing.IN_HAND))
    out = []
    asked = (
        "SELECT id, machine, state, payload, taken, finished FROM jobs WHERE kind = 'command'"  # noqa: S608
        ' AND taken IS NOT NULL AND taken < ? AND (finished IS NULL OR finished > ?)'
        f' AND (finished IS NOT NULL OR state IN ({marks}))'
    )
    for row in store.all(
        asked,
        hi,
        lo,
        *hearing.IN_HAND,
    ):
        given = row['payload'] if isinstance(row['payload'], dict) else json.loads(row['payload'] or '{}')
        keys = (
            [given.get('ticket')]
            if given.get('ticket')
            else [g.get('ticket') for g in given.get('group') or []]
        )
        running = row['finished'] is None
        out.append(
            {
                'id': row['id'],
                'machine': row['machine'],
                'project': given.get('project', ''),
                'tickets': [k for k in keys if k],
                'name': _command_name(given),
                'start': row['taken'],
                'end': hi if running else row['finished'],
                'running': running,
            }
        )
    return out


def _command_name(given: Row) -> str:
    """What a command is called on the page: the name of its line of the schedule, or its first line."""
    if given.get('name'):
        return str(given['name'])
    first = next((line.strip() for line in str(given.get('command') or '').splitlines() if line.strip()), '')
    return first[:40] or 'A command'


def _line(seen: _Seen, used: list[tuple[str, Span]]) -> list[Row]:
    """How many places were in use, for this project and for the others, and how many there were, from each
    moment one of them changed until the next: the first starts at the window's start."""
    project, every, off, lo, hi = seen.project, seen.every, seen.off, seen.lo, seen.hi
    moments = {lo, hi}
    for _, (start, end) in used:
        moments |= {start, end}
    for spans in off.values():
        for start, end in spans:
            moments |= {start, end}
    times = sorted(t for t in moments if lo <= t <= hi)
    line: list[Row] = []
    for a, b in pairwise(times):
        mid = (a + b) / 2
        ours = sum(1 for p, (s, e) in used if p == project and s <= mid < e)
        others = sum(1 for p, (s, e) in used if p != project and s <= mid < e)
        all_ = sum(_room(m) for m in every if not any(s <= mid < e for s, e in off.get(m['id'], [])))
        point = {'at': a, 'ours': ours, 'others': others, 'all': all_}
        if line and all(line[-1][k] == point[k] for k in ('ours', 'others', 'all')):
            continue
        line.append(point)
    return line


def _room(machine: Row) -> int:
    return int(machine['report'].get('room') or ROOM)


# The rows


def _role_name(settings: Row, role: str) -> str:
    return crew.agent(settings, role)['name']


def _rows(seen: _Seen) -> dict[str, Row]:
    """A row for each ticket of the project at work now: a session holds it, or a command of its flow runs."""
    store, settings, project = seen.store, seen.settings, seen.project
    spans, off, lo, hi = seen.spans, seen.off, seen.lo, seen.hi
    mine = [s for s in seen.sessions if s['project'] == project and s['ticket']]
    jobs = [j for j in seen.commands if j['project'] == project]
    live = {s['ticket'] for s in mine if s['state'] in LIVE} | {
        k for j in jobs if j['running'] for k in j['tickets']
    }
    builders = tickets.builder_roles(settings)
    rows: dict[str, Row] = {}
    for key in sorted(live):
        ticket = store.one('SELECT title, state FROM tickets WHERE project = ? AND key = ?', project, key)
        if ticket is None:
            continue
        own = sorted((s for s in mine if s['ticket'] == key), key=lambda s: s['started'])
        runs = sorted((j for j in jobs if key in j['tickets']), key=lambda j: j['start'])
        bars: list[Row] = []
        for s in own:
            kind = 'full' if s['role'] in builders else 'edge'
            had = spans.get(s['id'], {})
            bars += [_bar(a, b, kind) for a, b in _without(had.get('work', []), off.get(s['machine'], []))]
            bars += [_bar(a, b, 'you') for a, b in had.get('person', [])]
        for j in runs:
            bars += [
                _bar(a, b, 'full')
                for a, b in _clip(_without([(j['start'], j['end'])], off.get(j['machine'], [])), lo, hi)
            ]
        holder = _holder(settings, own, runs)
        waits = any(s['state'] == 'waiting' for s in own if s['state'] in LIVE) and not any(
            j['running'] for j in runs
        )
        rows[key] = {
            'ticket': key,
            'title': ticket['title'],
            'machine': holder['machine'],
            'session': next((s['id'] for s in reversed(own)), ''),
            'who': holder['who'],
            'since': holder['since'],
            'bars': _merged(bars),
            'back': _back(seen, key),
            'now': any(b['end'] >= hi and b['kind'] != 'you' for b in bars),
            'waits': waits,
        }
    return rows


def _first(row: Row) -> float:
    """Rows stand in the order their first bar begins, so that they form a staircase down the time line."""
    return row['bars'][0]['start'] if row['bars'] else row['since']


def _bar(start: float, end: float, kind: str) -> Row:
    return {'start': start, 'end': end, 'kind': kind}


def _merged(bars: list[Row]) -> list[Row]:
    """Sorted, and bars of one kind that touch as one."""
    out: list[Row] = []
    for bar in sorted(bars, key=lambda b: (b['start'], b['end'])):
        if out and out[-1]['kind'] == bar['kind'] and bar['start'] <= out[-1]['end']:
            out[-1] = {**out[-1], 'end': max(out[-1]['end'], bar['end'])}
        else:
            out.append(dict(bar))
    return out


def _holder(settings: Row, own: list[Row], runs: list[Row]) -> Row:
    """Who has the ticket now, since when, and on which machine: a command that runs, else its last session
    that is live."""
    running = [j for j in runs if j['running']]
    if running:
        j = running[-1]
        return {'who': j['name'], 'since': j['start'], 'machine': j['machine']}
    s = [s for s in own if s['state'] in LIVE][-1]
    return {'who': _role_name(settings, s['role']), 'since': s['started'], 'machine': s['machine']}


def _back(seen: _Seen, key: str) -> list[float]:
    """When the ticket came back to an earlier state that is at work, within the window."""
    store, settings, project, lo, hi = seen.store, seen.settings, seen.project, seen.lo, seen.hi
    order = {s['title']: i for i, s in enumerate(settings['states'])}
    active = {s['title'] for s in settings['states'] if s['column'] == 'active'}
    came: list[float] = []
    before = None
    for line in store.all(
        "SELECT at, json_extract(names, '$.state') AS state FROM activity WHERE project = ? AND ticket = ?"
        " AND kind = 'move' AND at <= ? ORDER BY id",
        project,
        key,
        hi,
    ):
        state = line['state']
        if state not in order:
            continue
        if before is not None and line['at'] >= lo and order[state] < order[before] and state in active:
            came.append(line['at'])
        before = state
    return came


# The machines


def _machines(seen: _Seen, rows: dict[str, Row]) -> list[Row]:
    """Each machine as a temple: a column for each place, ours, another project's, or free; the rows of the
    tickets at work on it, except those that wait for you; and one row for the work of other projects."""
    project, sessions, commands = seen.project, seen.sessions, seen.commands
    out = []
    for m in seen.every:
        outside = _outside_agents(m)
        here = [
            s
            for s in sessions
            if s['machine'] == m['id'] and s['state'] in AT_WORK and s['agent'] not in outside
        ]
        jobs = [j for j in commands if j['machine'] == m['id'] and j['running']]
        ours = sum(1 for s in here if s['project'] == project) + sum(
            1 for j in jobs if j['project'] == project
        )
        others = len(here) + len(jobs) - ours
        room = _room(m)
        columns = ['ours'] * ours + ['other'] * others + ['free'] * max(0, room - ours - others)
        out.append(
            {
                'id': m['id'],
                'name': m['name'],
                'kind': m['kind'],
                'on': m['on'],
                'room': room,
                'ours': ours,
                'others': others,
                'columns': columns,
                'rows': sorted(
                    (r for r in rows.values() if r['machine'] == m['id'] and not r['waits']),
                    key=_first,
                ),
                'others_row': _others(seen, m),
            }
        )
    return out


def _others(seen: _Seen, machine: Row) -> Row | None:
    """The work of the other projects on this machine now, as one grey row: what they work on, who, since
    when, and the bars of all of it together. A project this person may not see is named as another."""
    store, who, project, spans, off = seen.store, seen.who, seen.project, seen.spans, seen.off
    sessions, commands = seen.sessions, seen.commands
    live = [
        s
        for s in sessions
        if s['machine'] == machine['id'] and s['project'] != project and s['state'] in LIVE
    ]
    jobs = [j for j in commands if j['machine'] == machine['id'] and j['project'] != project and j['running']]
    if not live and not jobs:
        return None
    names: list[str] = []
    for s in live:
        names.append(_ticket_name(store, who, s['project'], s['ticket']))
    for j in jobs:
        names.append(_ticket_name(store, who, j['project'], (j['tickets'] or [''])[0], j['name']))
    names = list(dict.fromkeys(names))
    roles = {_role_name(_settings_of(store, s['project']), s['role']) for s in live} | {
        j['name'] for j in jobs
    }
    spans_all = [span for s in live for span in spans.get(s['id'], {}).get('work', [])]
    spans_all += [(j['start'], j['end']) for j in jobs]
    bars = [
        _bar(a, b, 'full')
        for a, b in _clip(_without(spans_all, off.get(machine['id'], [])), seen.lo, seen.hi)
    ]
    title = names[0] + (f', and {len(names) - 1} more' if len(names) > 1 else '')
    who_word = roles.pop() if len(roles) == 1 else 'Agents'
    if len(live) + len(jobs) > 1 and who_word != 'Agents':
        who_word += 's'  # "Builders": a name of an agent is a word for one of them
    starts = [s['started'] for s in live] + [j['start'] for j in jobs]
    return {
        'title': title,
        'who': who_word,
        'since': min(starts),
        'bars': bars,
        'count': len(live) + len(jobs),
    }


def _settings_of(store: Store, project: str | None) -> Row:
    try:
        return projects.get(store, project or '')['settings']
    except Refused:
        return {'agents': []}


def _ticket_name(store: Store, who: Who, project: str | None, key: str | None, fallback: str = '') -> str:
    if not project or not who.sees(project):
        return 'Another project'
    row = store.one('SELECT name FROM projects WHERE id = ?', project)
    ticket = (
        store.one('SELECT title FROM tickets WHERE project = ? AND key = ?', project, key) if key else None
    )
    what = (ticket['title'] if ticket else '') or fallback or 'work without a ticket'
    return f'{row["name"] if row else project}: {what}'


# Around it


def _finished(store: Store, settings: Row, project: str, lo: float, hi: float) -> list[Row]:
    """The tickets finished within the window, each at the moment it was."""
    done = tickets.finished(store, project, settings, lo, hi)
    out = []
    for key, id in done.items():
        line = store.one('SELECT at FROM activity WHERE id = ?', id)
        ticket = store.one('SELECT title FROM tickets WHERE project = ? AND key = ?', project, key)
        out.append(
            {'key': key, 'title': ticket['title'] if ticket else key, 'at': line['at'] if line else hi}
        )
    return sorted(out, key=lambda r: r['at'])


def _tonight(store: Store, project: str, hi: float) -> list[Row]:
    """The lines of the schedule that come within as many hours ahead as the time line shows behind."""
    out = []
    for line in store.all('SELECT * FROM schedule WHERE project = ?', project):
        if line['starts'] == 'new':
            continue
        try:
            due = schedule.next_time(line, hi)
        except Refused:
            continue
        if due <= hi + HOURS * HOUR:
            out.append({'id': line['id'], 'name': line['name'], 'at': due})
    return sorted(out, key=lambda r: r['at'])


def _orchestrator(store: Store, project: str) -> str:
    """The session of the orchestrator, whose log the page links to: its last one."""
    row = store.one(
        'SELECT id FROM sessions WHERE project = ? AND lead_of IS NOT NULL ORDER BY started DESC LIMIT 1',
        project,
    )
    return row['id'] if row else ''


def _quiet(store: Store, settings: Row, project: str, every: list[Row]) -> str:
    """Why nothing is at work, in one sentence: the standstill the hub told, when there is one."""
    still = standstill.current(store, project)
    if still:
        return still['text']
    if not any(m['on'] for m in every):
        return 'Nothing is at work: no machine is on.'
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    first = settings['states'][0]['id']
    open_ = store.one(
        'SELECT COUNT(*) AS n FROM tickets WHERE project = ? AND state != ? AND state NOT IN ({})'.format(  # noqa: S608
            ', '.join('?' * len(closed))
        ),
        project,
        first,
        *closed,
    )['n']
    if not open_:
        return 'Nothing is at work: no ticket waits to be built.'
    waits = 'waits' if open_ == 1 else 'wait'
    return f'Nothing is at work now, though {projects.counted(open_, "ticket")} {waits}.'
