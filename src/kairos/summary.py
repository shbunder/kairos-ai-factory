"""Yesterday in one project, for the owner: what landed, what was decided without the owner and by whom, what
failed and why, and what waits for the owner. The home page says how many of each; History shows
the day whole.

It is read from the hub's own records each time, and no model writes a word of it. Yesterday is the day before
this one, from midnight to midnight by the clock of the hub. What waits is what waits now: something answered
since would only mislead.
"""

from kairos import clock, crew, projects, tickets
from kairos.floor.cards import SEEN
from kairos.store import Row, Store

LONG = 240  # signs of one line


def yesterday(store: Store, project: str) -> Row:
    """Each kind of news, all of it."""
    settings = projects.get(store, project)['settings']
    return {**_day(store, project, settings), 'waits': _waits(store, project, settings)}


def counted(store: Store, project: str) -> Row:
    """How many there were of each kind, for the one line on the home page."""
    whole = yesterday(store, project)
    return {kind: len(rows) if isinstance(rows, list) else rows for kind, rows in whole.items()}


def given(store: Store, project: str) -> list[Row]:
    """The open tickets that are given to the owner: they wait for the owner as a question does."""
    return _given(store, project, projects.get(store, project)['settings'])


def _day(store: Store, project: str, settings: Row) -> Row:
    day, lo, hi = clock.yesterday(clock.now())
    return {
        'day': day,
        'landed': _landed(store, project, settings, lo, hi),
        'decided': _decided(store, project, lo, hi),
        'failed': _failed(store, project, lo, hi),
    }


def line_of(text: str) -> str:
    text = ' '.join(text.split())
    return text if len(text) <= LONG else f'{text[: LONG - 1].rstrip()}…'


def _landed(store: Store, project: str, settings: Row, lo: float, hi: float) -> list[Row]:
    """The tickets whose last move of the day was to done: one sent back the same day is not there."""
    titles = {
        row['key']: row['title']
        for row in store.all('SELECT key, title FROM tickets WHERE project = ?', project)
    }
    return [
        {'ticket': key, 'title': line_of(titles.get(key, ''))}
        for key in tickets.finished(store, project, settings, lo, hi)
    ]


def _decided(store: Store, project: str, lo: float, hi: float) -> list[Row]:
    """What an agent or a rule of Kairos decided. An answer of the owner is the owner's own decision."""
    rows = store.all(
        "SELECT ticket, what, by_name, overturned FROM decisions WHERE project = ? AND by_kind != 'person'"
        ' AND ask IS NULL AND at >= ? AND at < ? ORDER BY at, rowid',
        project,
        lo,
        hi,
    )
    return [
        {
            'ticket': row['ticket'],
            'what': line_of(row['what']),
            'by': row['by_name'],
            'overturned': row['overturned'] is not None,
        }
        for row in rows
    ]


def _failed(store: Store, project: str, lo: float, hi: float) -> list[Row]:
    """One line for each ticket something failed on, with the last reason, and one for each failure that is on
    no ticket. From three records: the results of sessions, the commands, and the lines of what happened."""
    found = [(row['at'], row['ticket'], row['summary']) for row in failed_results(store, project, lo, hi)]
    said = store.all(
        'SELECT ticket, text, at FROM activity WHERE project = ?'
        " AND kind IN ('trouble', 'run_trouble', 'refused') AND at >= ? AND at < ? ORDER BY id",
        project,
        lo,
        hi,
    )
    found += [(row['at'], row['ticket'], row['text']) for row in said]
    for row in failed_commands(store, project, lo, hi):
        if any(row['why'] in line['text'] for line in said):
            continue  # what happened says it already
        why = row['why'] if row['ticket'] else f'{row["name"]}: {row["why"]}'
        found.append((row['at'], row['ticket'], why))
    last: dict[tuple[str, str], Row] = {}
    for _, key, why in sorted(found, key=lambda one: one[0]):
        mark = ('ticket', key) if key else ('line', why)
        last.pop(mark, None)
        last[mark] = {'ticket': key, 'why': line_of(why)}
    return list(last.values())


def failed_results(store: Store, project: str, lo: float, hi: float) -> list[Row]:
    """The results of sessions that failed or could not run. Not a failure: a session somebody stopped, and
    one whose machine lacked a program: it goes on elsewhere."""
    return store.all(
        # The store reads a report as JSON, and one that was never written is no JSON.
        "SELECT r.session, r.role, r.ticket, r.summary, r.at, IIF(r.report = '', 'null', r.report) AS report"
        ' FROM results r'
        " LEFT JOIN sessions s ON s.id = substr(r.session, 1, instr(r.session || '/', '/') - 1)"
        " WHERE r.project = ? AND r.at >= ? AND r.at < ? AND (r.outcome = 'failed'"
        " OR (r.outcome = 'could_not_run' AND COALESCE(s.failed_for, '') != 'missing'"
        "  AND NOT (COALESCE(s.state, '') = 'ended' AND EXISTS (SELECT 1 FROM activity a"
        "   WHERE a.project = r.project AND a.ticket = r.ticket AND a.kind = 'stop'"
        '   AND a.at >= s.started AND a.at <= r.at))))',
        project,
        lo,
        hi,
    )


def failed_commands(store: Store, project: str, lo: float, hi: float) -> list[Row]:
    """The commands that failed, each with why. `line`: which line of the schedule it was; '' when none."""
    names = {
        row['id']: row['name']
        for row in store.all('SELECT id, name FROM schedule WHERE project = ?', project)
    }
    found = []
    for row in store.all(
        "SELECT id, payload, finished FROM jobs WHERE kind = 'command' AND state = 'failed'"
        " AND json_extract(payload, '$.project') = ? AND finished >= ? AND finished < ?",
        project,
        lo,
        hi,
    ):
        given = row['payload']
        if given.get('group') or given.get('of'):
            continue  # it says nothing of one ticket: each was run alone after it, and that says who failed
        found.append(
            {
                'id': row['id'],
                'at': row['finished'],
                'ticket': given.get('ticket') or None,
                'line': given.get('line') or '',
                'name': names.get(given.get('line', ''), 'A command'),
                'why': (given.get('result') or {}).get('sentence') or 'Nothing was said of it.',
            }
        )
    return found


def _waits(store: Store, project: str, settings: Row) -> list[Row]:
    """The open questions, and the open tickets that are given to the owner. News that is only to be seen
    is no question (floor/cards.py)."""
    asked = store.all(
        'SELECT ticket, question, options FROM asks WHERE project = ? AND answered IS NULL ORDER BY at',
        project,
    )
    questions = [row for row in asked if row['options'] != SEEN]
    return [{'ticket': row['ticket'], 'what': line_of(row['question'])} for row in questions] + _given(
        store, project, settings
    )


def _given(store: Store, project: str, settings: Row) -> list[Row]:
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    rows = store.all(
        'SELECT key, title, state FROM tickets WHERE project = ? AND assignee = ? ORDER BY position, key',
        project,
        crew.OWNER['id'],
    )
    return [
        {'ticket': row['key'], 'what': line_of(row['title'])} for row in rows if row['state'] not in closed
    ]
