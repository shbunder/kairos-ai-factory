"""Sessions on a schedule: the regular upkeep of a project, without a ticket somebody wrote that day.

Each line of the list says which role, how often, on which machine and the most it may use. Only the owner
changes it. `due` is the next time. It moves on only when a session started: so one that was missed, or had
to wait for a place, is done once, however often its time came by meanwhile.

What keeps one from starting is said in floor.py, with the same limits as for a ticket. What one may do is
said in who.py and tickets.py: it adds findings and comments.
"""

import re
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from zoneinfo import ZoneInfo

from kairos import crew, floor, projects, tickets
from kairos.errors import Refused, missing
from kairos.given import Shape
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS, OWNER, Who

# `day`: of the week, 0 is Monday, or of the month. `at`: such as 06:30, in the time zone `zone`. `machine`:
# empty is where the role or the project runs. `cost`: in dollars, as Claude counts it; 0 is no such limit.
SHAPE: Shape = {
    'name': str, 'role': str, 'every': str, 'day': int, 'at': str, 'zone': str, 'machine': str,
    'minutes': int, 'cost': float,
}  # fmt: skip
A_WEEK = {'day': 7.0, 'week': 1.0, 'month': 12 * 7 / 365.25}
DAYS = {'day': range(1), 'week': range(7), 'month': range(1, 29)}  # every month has those
START: Row = {
    'every': 'week',
    'day': 0,
    'at': '06:00',
    'zone': 'UTC',
    'machine': '',
    'minutes': 60,
    'cost': 0.0,
}
LONGEST = 24 * 60
WHEN = ('every', 'day', 'at', 'zone')


# The list


def every(store: Store, who: Who, project: str) -> Row:
    """The lines, each with why it waits when its time has come, what the last one did, and about how many
    sessions a week the list comes to."""
    who.may_use(project)
    projects.get(store, project)
    lines = store.all('SELECT * FROM schedule WHERE project = ? ORDER BY made, rowid', project)
    return {
        'lines': [{**line, 'why': _why(store, who, line), 'last': _last(store, line)} for line in lines],
        'a_week': round(sum(A_WEEK[line['every']] for line in lines), 2),
    }


def _why(store: Store, who: Who, line: Row) -> str:
    if line['due'] > now():
        return ''
    try:
        _zone(line['zone'])
    except Refused as no:  # this server knew it before
        return no.said
    why = floor.why_no_run(store, line)
    return why.told(who) if why else 'It starts in a moment.'


def _last(store: Store, line: Row) -> Row | None:
    """`reached`: the limit it used all of, in words; empty when it did not."""
    row = store.one(
        'SELECT id, state, started, updated, most FROM sessions WHERE project = ? AND schedule = ?'
        ' ORDER BY started DESC LIMIT 1',
        line['project'],
        line['id'],
    )
    if row:
        row['reached'] = row.pop('most').get('reached', '')
    return row


def get(store: Store, project: str, id: str) -> Row:
    row = store.one('SELECT * FROM schedule WHERE project = ? AND id = ?', project, id)
    if row is None:
        raise missing('That line of the schedule')
    return row


def add(store: Store, who: Who, project: str, given: Row) -> Row:
    _only_owner(who)
    projects.get(store, project)
    line = {'name': '', 'role': '', **START, **{k: v for k, v in given.items() if k in SHAPE}}
    _check(store, project, line)
    id = new_id()
    with store.change():
        store.add('schedule', project=project, id=id, **line, due=next_time(line, now()), made=now())
        tickets.note(store, project, None, 'project', f'On the schedule now: {_said(line)}', who)
    store.tell(project, 'schedule')
    return get(store, project, id)


def change(store: Store, who: Who, project: str, id: str, given: Row) -> Row:
    """A session that is at work keeps the limits it started with."""
    _only_owner(who)
    with store.change():
        before = get(store, project, id)
        chosen = {k: v for k, v in given.items() if k in SHAPE and v != before[k]}
        if chosen:
            line = {**before, **chosen}
            _check(store, project, line)
            if set(chosen) & set(WHEN):  # a time that was missed on the old plan is not caught up with
                chosen['due'] = next_time(line, now())
            store.set('schedule', {'project': project, 'id': id}, **chosen)
            tickets.note(store, project, None, 'project', f'Changed on the schedule: {_said(line)}', who)
    store.tell(project, 'schedule')
    return get(store, project, id)


def remove(store: Store, who: Who, project: str, id: str) -> None:
    """A session of it that is at work goes on, within its limits."""
    _only_owner(who)
    with store.change():
        line = get(store, project, id)
        store.run('DELETE FROM schedule WHERE project = ? AND id = ?', project, id)
        tickets.note(store, project, None, 'project', f'Off the schedule: {line["name"]}', who)
    store.tell(project, 'schedule')


def _only_owner(who: Who) -> None:
    who.only_owner('change which sessions are on a schedule')


def _said(line: Row) -> str:
    on = {'day': 'every day', 'week': 'every week', 'month': 'every month'}[line['every']]
    cost = f' or ${line["cost"]:g}' if line['cost'] else ''
    return f'{line["name"]}, {on} at {line["at"]}, at most {line["minutes"]} min{cost}'


def _check(store: Store, project: str, line: Row) -> None:
    if not line['name'].strip() or len(line['name']) > 60 or not line['name'].isprintable():
        raise Refused('Give it a name of at most 60 characters, on one line.')
    settings = projects.get(store, project)['settings']
    if crew.agent(settings, line['role'])['lead']:
        raise Refused('The orchestrator works for the whole project, at no set time. Choose another role.')
    if line['role'] == crew.CHALLENGER:
        raise Refused('A challenger is asked for on a document, not on a schedule. Choose another role.')
    floor.role_text(store, project, line['role'])  # it says so when there is none
    if line['machine']:
        floor.one_machine(store, line['machine'])
    if line['every'] not in DAYS:
        raise Refused(f'How often is one of: {", ".join(DAYS)}.')
    if line['every'] != 'day' and line['day'] not in DAYS[line['every']]:
        raise Refused('The day is 0 (Monday) to 6 of a week, or 1 to 28 of a month.')
    if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', line['at']):
        raise Refused('The time is like 06:30.')
    _zone(line['zone'])
    if not 1 <= line['minutes'] <= LONGEST:
        raise Refused(f'The most minutes is a whole number from 1 to {LONGEST}.')
    if not 0 <= line['cost'] <= 10_000:  # also no number at all
        raise Refused('The most it may cost is an amount in dollars, or 0 for no such limit.')


# When


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (OSError, ValueError, KeyError):  # not there, or no name of one
        raise Refused(f'Kairos does not know the time zone {name}.') from None


def next_time(line: Row, after: float) -> float:
    """The first time of this line after that moment. It goes by the clock on the wall there, so 06:00 stays
    06:00 when summer time begins or ends. A time that is skipped that night is an hour later by that clock,
    and one that comes twice counts the first time."""
    zone, (hour, minute) = _zone(line['zone']), map(int, line['at'].split(':'))
    first = datetime.fromtimestamp(after, UTC).astimezone(zone).date()
    for days in range(64):  # more than a month, whatever the day
        here = first + timedelta(days=days)
        at = datetime.combine(here, clock(hour, minute), zone).timestamp()
        if at > after and _is_day(line, here):
            return at
    raise Refused('That day never comes.')


def _is_day(line: Row, here: date) -> bool:
    if line['every'] == 'day':
        return True
    return line['day'] == (here.weekday() if line['every'] == 'week' else here.day)


# The rounds of the clock


def start(store: Store) -> list[str]:
    """One round: starts what is due, the longest due first. What cannot start now is looked at again."""
    started = []
    for row in store.all(
        'SELECT s.project, s.id FROM schedule s JOIN projects p ON p.id = s.project'
        ' WHERE s.due <= ? AND p.archived = 0 ORDER BY s.due, s.rowid',
        now(),
    ):
        # In one step, so that it starts once, also when two look at the same moment.
        with floor.apart(row['project']), suppress(Refused), store.change():
            line = get(store, row['project'], row['id'])
            if line['due'] <= now():
                due = next_time(line, now())
                id = floor.start_run(store, line)['id']
                store.set('schedule', {'project': line['project'], 'id': line['id']}, due=due)
                started.append(id)
    for project in {row['project'] for row in store.all('SELECT project FROM schedule') if started}:
        store.tell(project, 'schedule')
    return started


def tell_reasons(store: Store, told: dict[str, list[tuple[str, str]]]) -> None:
    """One round: an open list is read again when a reason on it changed, also when only time passed. `told`:
    those of the round before, by project."""
    for row in store.all('SELECT DISTINCT project FROM schedule'):
        with floor.apart(project := row['project']):
            lines = store.all('SELECT * FROM schedule WHERE project = ? ORDER BY rowid', project)
            said = [(line['id'], why) for line in lines if (why := _why(store, OWNER, line))]
            if said != told.get(project, []):
                told[project] = said
                store.tell(project, 'schedule')


def hold(store: Store) -> None:
    """One round: what used all it may is stopped, whatever it is doing."""
    for row in store.all(
        "SELECT id, project FROM sessions WHERE schedule IS NOT NULL AND state NOT IN ('ended', 'failed')"
    ):
        with floor.apart(row['project']), store.change():
            one = floor.session(store, row['id'])
            if one['state'] in floor.OVER or not (reached := floor.used_up(one)):
                continue
            if not one['most'].get('reached'):
                floor.reaches_limit(store, one, reached)
            if not floor.leaving(store, one['id']):
                floor.stop(store, KAIROS, one['id'])
            on = any(m['id'] == one['machine'] and m['on'] for m in floor.machines(store))
            if not on and floor.session(store, one['id'])['state'] not in floor.OVER:
                # Nobody can stop it there now. Its key ends here, and its program as soon as that machine
                # is back.
                floor.end(store, one['id'], 'ended')
