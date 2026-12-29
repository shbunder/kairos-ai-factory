"""History: what happened in a project and what was decided, day by day, for the page.

It joins three records of the hub: the lines of what happened, the decisions, and what failed. Each day has
one sentence and its most important rows; the rest of the day is one press away (`one_day`). It is read anew
each time, and no model writes a word of it. A day runs from midnight to midnight by the clock of the hub, as
in summary.py, and each row says its time by that clock too, so it never seems to stand on another day.

Nothing stands twice. A decision has its own row, with everything about it, so the lines of what happened that
only say the same are left out. So is a failure that a line says already.
"""

import re
from datetime import date, datetime, timedelta

from kairos import clock, decisions, projects, schedule, summary, tickets
from kairos.errors import Refused
from kairos.floor import board, phases
from kairos.store import Row, Store
from kairos.who import Who

# What a row is.
YOURS = 'yours'  # decided by the owner
WITHOUT = 'without'  # decided by an agent or a rule of Kairos
WAITS = 'waits'  # brought to the owner, who did not decide yet
FINISHED = 'finished'
WRONG = 'wrong'
OTHER = 'other'  # everything else that happened

# The four choices of the page, each with the rows it shows.
ALL = 'all'
SHOW = {
    ALL: {YOURS, WITHOUT, WAITS, FINISHED, WRONG, OTHER},
    'decisions': {YOURS, WITHOUT, WAITS},
    'finished': {FINISHED},
    'wrong': {WRONG},
}
# The first rows of a day take one of each of these in turn, so that many of one kind never hide another. The
# rest of a day is not worth a first row.
FIRST = (YOURS, WRONG, FINISHED, WITHOUT, WAITS)
MOST = 5  # rows of a day that show at first
DAYS = 7  # days with something on them, given at once
LOOKS = 60  # days looked at for them: with a choice that few days have, the rest comes with the next press

# The lines of what happened that say that something went wrong. A move is one too when a failed step made it.
TROUBLE = {'trouble', 'run_trouble', 'refused', 'silent', 'gone', 'silenced', 'unproven'}


def days(store: Store, who: Who, project: str, show: str = ALL, before: str = '') -> Row:
    """The newest days first. `before`: only days before this date. `older`: the date to ask on with, empty
    when there is nothing older. Days in a row on which nothing happened are one entry, from `since` to
    `day`."""
    who.may_use(project)
    settings = projects.get(store, project)['settings']
    _check(show)
    today = datetime.fromtimestamp(clock.now()).date()
    end = _date(before) if before else today + timedelta(days=1)  # what is before this day is still to come
    out: list[Row] = []
    found = 0
    newest = _newest(store, project, end)
    if newest and not before and show == ALL and newest < today:
        out.append(_quiet(today, today, 'nothing happened yet'))
        end = today
    for _ in range(LOOKS):
        if newest is None or found == DAYS:
            break
        if show == ALL and newest < end - timedelta(days=1):
            out.append(_quiet(newest + timedelta(days=1), end - timedelta(days=1), 'nothing happened'))
        rows = _rows(store, project, settings, newest)
        shown = [row for row in rows if row['kind'] in SHOW[show]]
        if shown:
            found += 1
            out.append(
                {
                    'day': newest.isoformat(),
                    'since': newest.isoformat(),
                    'said': sentence(rows, show, who.owner),
                    'n': len(shown),
                    'rows': _first(shown),
                }
            )
        end = newest
        newest = _newest(store, project, end)
    _finish(store, who, project, [row for one in out for row in one['rows']])
    return {'today': today.isoformat(), 'days': out, 'older': end.isoformat() if newest else ''}


WALL = 14  # days of the wall of what was finished: History has fourteen, the board asks for seven
WALL_MOST = 60


def wall(store: Store, who: Who, project: str, days: int = WALL) -> Row:
    """What was finished on each of the last days, today last: the same tickets that History counts as
    finished on that day, each with its title, the last finished first."""
    who.may_use(project)
    if not 1 <= days <= WALL_MOST:
        raise Refused(f'The wall has from 1 to {WALL_MOST} days, not {days}.')
    settings = projects.get(store, project)['settings']
    today = datetime.fromtimestamp(clock.now()).date()
    titles = {
        row['key']: row['title']
        for row in store.all('SELECT key, title FROM tickets WHERE project = ?', project)
    }
    out = []
    for back in range(days - 1, -1, -1):
        day = today - timedelta(days=back)
        keys = list(tickets.finished(store, project, settings, _start(day), _start(day + timedelta(days=1))))
        out.append(
            {
                'day': day.isoformat(),
                'n': len(keys),
                'tickets': [{'key': key, 'title': titles.get(key, key)} for key in reversed(keys)],
            }
        )
    return {'today': today.isoformat(), 'days': out}


def one_day(store: Store, who: Who, project: str, day: str, show: str = ALL) -> Row:
    """Everything of one day, for who asks for more than its first rows."""
    who.may_use(project)
    settings = projects.get(store, project)['settings']
    _check(show)
    rows = [row for row in _rows(store, project, settings, _date(day)) if row['kind'] in SHOW[show]]
    _finish(store, who, project, rows)
    return {'n': len(rows), 'rows': rows}


def sentence(rows: list[Row], show: str, owner: bool) -> str:
    """What a day came to, in one sentence. `owner`: whether the owner reads it."""
    count = {kind: sum(row['kind'] == kind for row in rows) for kind in SHOW[ALL]}
    finished = [f'{count[FINISHED]} finished' if count[FINISHED] else 'nothing finished']
    decided = [
        f'{count[YOURS]} decided by {"you" if owner else "the owner"}' if count[YOURS] else '',
        f'{count[WITHOUT]} {"" if count[YOURS] else "decided "}without {"you" if owner else "the owner"}'
        if count[WITHOUT]
        else '',
    ]
    wrong = [f'{count[WRONG]} went wrong']
    if show == 'finished':
        parts = finished
    elif show == 'wrong':
        parts = wrong
    elif show == 'decisions':
        parts = decided if any(decided) else [f'{count[WAITS]} not decided yet']
    else:  # what went wrong is said when there is nothing better to say: its rows are red as it is
        parts = finished + (decided if count[FINISHED] or any(decided) or not count[WRONG] else wrong)
    return ', '.join(part for part in parts if part)


def _check(show: str) -> None:
    if show not in SHOW:
        raise Refused(f'{show} is not a choice here. Choose from: {", ".join(SHOW)}.')


def _date(said: str) -> date:
    try:
        return date.fromisoformat(said)
    except ValueError:
        raise Refused(f'{said} is not a day, such as 2026-12-28.') from None


def _start(day: date) -> float:
    return datetime(day.year, day.month, day.day).timestamp()


def _quiet(since: date, day: date, said: str) -> Row:
    return {'day': day.isoformat(), 'since': since.isoformat(), 'said': said, 'n': 0, 'rows': []}


def _newest(store: Store, project: str, end: date) -> date | None:
    """The last day before `end` that has a record."""
    hi = _start(end)
    row = store.one(
        'SELECT MAX(at) AS at FROM ('
        ' SELECT MAX(at) AS at FROM activity WHERE project = ? AND at < ?'
        ' UNION ALL SELECT MAX(at) FROM decisions WHERE project = ? AND at < ?'
        " UNION ALL SELECT MAX(at) FROM results WHERE project = ? AND at < ? AND outcome != 'success'"
        " UNION ALL SELECT MAX(finished) FROM jobs WHERE kind = 'command' AND state = 'failed'"
        "  AND json_extract(payload, '$.project') = ? AND finished < ?)",
        *(project, hi) * 4,
    )
    return datetime.fromtimestamp(row['at']).date() if row and row['at'] else None


def _rows(store: Store, project: str, settings: Row, day: date) -> list[Row]:
    """Everything of one day, the newest first."""
    lo, hi = _start(day), _start(day + timedelta(days=1))
    # A minute more on both sides: a decision and the line that says it are not of quite the same moment.
    near = decisions.between(store, project, lo - 60, hi + 60)
    rows = [_decision(one) for one in near if lo <= one['at'] < hi]
    # What a decision's own row says already: that it was written down, and what the owner answered.
    told = {('decided', one['ticket'], f'Decided: {one["what"]}') for one in near}
    told |= {('decision', one['ask']) for one in near if one['ask']}
    done = set(tickets.finished(store, project, settings, lo, hi).values())
    lines = store.all(
        'SELECT a.*, t.title FROM activity a'
        ' LEFT JOIN tickets t ON t.project = a.project AND t.key = a.ticket'
        ' WHERE a.project = ? AND a.at >= ? AND a.at < ?'
        ' ORDER BY a.id',
        project,
        lo,
        hi,
    )
    happened = [
        _line(one, done)
        for one in lines
        if (one['kind'], one['ticket'], one['text']) not in told and (one['kind'], one['ask']) not in told
    ]
    rows += happened
    rows += _failed(store, project, lo, hi, [row for row in happened if row['kind'] == WRONG])
    # Of two at the same moment the later one written is the newer one: the sort keeps their order.
    return sorted(rows[::-1], key=lambda row: row['at'], reverse=True)


def _row(id: str, at: float, kind: str, text: str, **more: str | None) -> Row:
    """`text` is the whole of it. `more`: its ticket, by whom it is, and what `_finish` else makes itself."""
    return {'id': id, 'at': at, 'kind': kind, 'text': text, 'next': '', 'decision': None, **more}


def _decision(one: Row) -> Row:
    """Whose it was when it was made: one that the owner overturned later was made without the owner."""
    if one['state'] == 'waiting':
        kind = WAITS
    else:
        kind = YOURS if one['ask'] or one['by']['kind'] == 'person' else WITHOUT
    row = _row(f'd{one["id"]}', one['at'], kind, one['what'], ticket=one['ticket'], by=one['by']['name'])
    return {**row, 'decision': one}


def _line(one: Row, done: set[int]) -> Row:
    """`done`: the lines that say that a ticket is finished."""
    names = one['names']
    proof = names.get('proof', '') if one['speaker'] == 'kairos' else ''
    row = _row(f'a{one["id"]}', one['at'], OTHER, one['text'], ticket=one['ticket'], by=one['by'])
    if one['id'] in done:
        return {**row, 'kind': FINISHED, 'line': one['title'] or one['ticket']}
    if one['kind'] == 'overturned':
        return {**row, 'kind': YOURS}
    if phases.STEP_FAILED.match(proof):
        went = f'It went back to {names.get("state", "")}.'
        return {**row, 'kind': WRONG, 'line': proof, 'next': went}
    if one['kind'] in TROUBLE:
        return {**row, 'kind': WRONG, 'about': one['kind']}
    return row


def _failed(store: Store, project: str, lo: float, hi: float, said: list[Row]) -> list[Row]:
    """What failed and stands on no line of what happened. A line that says it already hears here which line
    of the schedule it was."""
    out = []
    for one in summary.failed_results(store, project, lo, hi):
        # What Kairos writes itself of a session that failed has the words of its line behind this one.
        why = ' '.join(one['summary'].split()).rpartition('Reason: ')[2]
        if not any(row['ticket'] == one['ticket'] and why in ' '.join(row['text'].split()) for row in said):
            text = '\n\n'.join(part for part in (one['summary'], one['report']) if part)
            row = _row(f'r{one["session"]}', one['at'], WRONG, text, ticket=one['ticket'], by=one['role'])
            out.append({**row, 'line': one['summary']})
    for one in summary.failed_commands(store, project, lo, hi):
        same = [row for row in said if row['ticket'] == one['ticket'] and one['why'] in row['text']]
        for row in same:
            row['schedule'] = one['line']
        if not same:
            text = f'{one["name"]}: {one["why"]}'
            row = _row(f'c{one["id"]}', one['at'], WRONG, text, ticket=one['ticket'], by='Kairos')
            out.append({**row, 'schedule': one['line']})
    return out


def _first(rows: list[Row]) -> list[Row]:
    """The most important rows of a day, in the order they stand."""
    piles = [[n for n, row in enumerate(rows) if row['kind'] == kind] for kind in FIRST]
    picked: list[int] = []
    while len(picked) < MOST and any(piles):
        picked += [pile.pop(0) for pile in piles if pile]
    return [rows[n] for n in sorted(picked[:MOST])]


def _finish(store: Store, who: Who, project: str, rows: list[Row]) -> None:
    """Writes what only a row that is shown needs. Its time by the hub's clock. `line`: what it says while it
    is closed, without the marks of Markdown. And with each thing that went wrong what happens next: with its
    ticket now, or with its line of the schedule."""
    for row in rows:
        row['time'] = f'{datetime.fromtimestamp(row["at"]):%H:%M}'
        plain = re.sub(r'[*`]+|^#+ ', '', row.get('line') or row['text'], flags=re.MULTILINE)
        row['line'] = summary.line_of(plain)
    wrong = [row for row in rows if row['kind'] == WRONG]
    now = board.stands_now(store, who, project, {row['ticket'] for row in wrong if row['ticket']})
    names = {
        one['name']: one['id']
        for one in store.all('SELECT id, name FROM schedule WHERE project = ? ORDER BY LENGTH(name)', project)
    }
    for row in wrong:
        if row['ticket']:
            after = now.get(row['ticket'], 'Its ticket is gone.')
        elif row.get('about') == 'refused':
            after = 'Nothing starts until that setting is right.'
        else:  # an older line names its line of the schedule only in its words
            named = [id for name, id in names.items() if row['text'].startswith(f'{name} ')]
            after = schedule.next_words(store, project, row.get('schedule') or (named or [''])[-1])
            after = after or 'It is not on the schedule, so it does not run again by itself.'
        row['next'] = f'{row["next"]} {after}'.strip()
