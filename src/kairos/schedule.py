"""The Horae, sessions on a schedule: the regular upkeep of a project, with no ticket written that day.

Each line of the list says which role, what to look for, how often, at what time and the most it may use. The
machine is chosen for each session as for a ticket (see *Where work runs*). The owner changes the list, and
within what the owner allows in the project's settings the orchestrator and a session the owner opened.
`due` is the next time. It moves on only when a session started: so one that was missed, or had to wait for
a place, is done once, however often its time came by meanwhile. Or when there was nothing to look at: a job
that looks only at new code does not start while the main branch is where its last look saw it.

What keeps one from starting is said in floor/rules.py, with the same limits as for a ticket: a due line waits
while a ticket that could start wants its place, and one late by half its rhythm goes before new builds, but
not before a review or a landing. What one may do is said in who.py and tickets.py: it adds findings and
comments, and no more findings than its line says. A finding of it that nobody took up is given up here, after
the days of its line.

A line may be made from a job of the catalogue that comes with Kairos (catalogue.py): `job` is its id. Its
`look` is empty while it has the job's own text, so a better text in a later Kairos reaches it; once somebody
changes that text by hand, the line keeps theirs. `own_words` is what only holds for this project.
"""

import re
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from zoneinfo import ZoneInfo

from kairos import catalogue, crew, projects, shares, tickets, tickets_move, upkeep
from kairos.errors import Refused, missing
from kairos.floor import ceilings, commands, machines, place, rules, runs, shared
from kairos.floor import sessions as floor_sessions
from kairos.floor import words as floor_words
from kairos.given import Shape
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS, OWNER, Who

# `day`: of the week, 0 is Monday, or of the month. `at`: such as 06:30, in the time zone `zone`. There is no
# machine of a line: the place is chosen for each session as for a ticket. `cost`: in dollars, as Claude
# counts
# it; 0 is no such limit. `look`: what this one looks for, beside what its role says. `findings`: the most one
# session of it adds. `days`: after so many a finding of it that nobody took up is given up; 0 is never.
SHAPE: Shape = {
    'name': str, 'role': str, 'look': str, 'every': str, 'day': int, 'at': str, 'zone': str,
    'minutes': int, 'cost': float, 'findings': int, 'days': int,
    'commands': str, 'branch': str, 'starts': str, 'moves': str, 'job': str, 'own_words': str,
}  # fmt: skip
A_WEEK = {'day': 7.0, 'week': 1.0, 'month': 12 * 7 / 365.25}
DAYS = {'day': range(1), 'week': range(7), 'month': range(1, 29)}  # every month has those
START: Row = {
    'every': 'week',
    'day': 0,
    'at': '06:00',
    'zone': 'UTC',
    'minutes': 60,
    'cost': 0.0,
    'look': '',
    'findings': 1,
    'days': 7,
    'commands': '',  # a command line: its commands, one a line, instead of a role
    'branch': '',  # the branch its commands run in; '' is the project's
    'starts': 'time',  # 'time': at its time; 'new': when its branch has something new that passed
    'moves': '',  # a branch the owner lets it move, after its commands succeed; '' none
    'job': '',  # of the catalogue: chosen once, when the line is put on
    'own_words': '',
}
LONGEST = 24 * 60
LATE_SAID = 60.0  # seconds after its time from which the page says that a session started late
LOOK = 4000  # signs of what to look for
FINDINGS = 5  # the most one session adds, whatever its line says
DAYS_KEPT = 90
WHEN = ('every', 'day', 'at', 'zone')
STARTS = ('time', 'new')


# The list


def every(store: Store, who: Who, project: str) -> Row:
    """The lines, each with why it waits when its time has come, what the last one did, and about how many
    sessions a week the list comes to."""
    who.may_use(project)
    projects.get(store, project)
    lines = _lines(store, project)
    settings = projects.get(store, project)['settings']
    counts = upkeep.counts(store, project)
    return {
        'lines': [
            {
                **line,
                'look': catalogue.look_of(line),
                'by_hand': bool(line['job'] and line['look']),  # it keeps its own text, not that of its job
                'why': _why(store, who, line),
                'stuck': _stuck(store, line),
                'last': _last(store, line),
                'found': counts.get(line['id']),  # None: it never ran, or it is a line of commands
            }
            for line in lines
        ],
        'a_week': round(sum(A_WEEK[line['every']] for line in lines), 2),
        'a_day': round(_a_day(lines), 2),
        'agents': {'lines': settings['schedule_lines'], 'dollars': settings['schedule_dollars']},
        'kept': commands.kept(store, project),  # the hours the command lines keep on their machines
        'catalogue': upkeep.offered(store, project),
    }


def _why(store: Store, who: Who, line: Row) -> str:
    if line['due'] > now() or not commands.wants_run(store, line):
        return ''
    try:
        _zone(line['zone'])
    except Refused as no:  # this server knew it before
        return no.said
    why = runs.why_no_run(store, line)
    if why:
        return why.told(who)
    return 'It starts in a moment.' if runs.nothing_new_since(store, line) is None else ''


def _stuck(store: Store, line: Row) -> bool:
    """It waits for somebody to say: try it again."""
    why = runs.why_no_run(store, line) if line['due'] <= now() else None
    return why is not None and why.rule == 'failing'


def next_words(store: Store, project: str, id: str) -> str:
    """What happens next with a line whose run went wrong, in words. Empty when it is off the schedule."""
    line = store.one('SELECT * FROM schedule WHERE project = ? AND id = ?', project, id)
    if line is None:
        return ''
    if _stuck(store, line):
        return 'It does not start again by itself: say so in the project settings, under Jobs.'
    if line['due'] <= now():
        return 'It starts again as soon as it can.'
    due = datetime.fromtimestamp(line['due'])
    return f'Its next time is {due:%A} {due.day} {due:%B} at {due:%H:%M}.'


def _last(store: Store, line: Row) -> Row | None:
    """`reached`: the limit it used all of, in words; empty when it did not. `left`: what of its findings did
    not come on the board, and why, of one that worked outside its machine. `late`: how far after its time it
    started, and why it waited; None when it was on time. A command line keeps its runs as jobs
    (`commands`)."""
    if line['commands'].strip():
        return commands.last_of(store, line)
    row = store.one(
        'SELECT id, state, started, updated, most, was_due, waited FROM sessions WHERE project = ?'
        ' AND schedule = ? ORDER BY started DESC LIMIT 1',
        line['project'],
        line['id'],
    )
    if row:
        most = row.pop('most')
        row['reached'], row['left'] = most.get('reached', ''), most.get('left', '')
        due, waited = row.pop('was_due'), row.pop('waited')
        late = due is not None and row['started'] - due >= LATE_SAID
        row['late'] = {'due': due, 'by': row['started'] - due, 'why': waited} if late else None
    return row


def get(store: Store, project: str, id: str) -> Row:
    row = store.one('SELECT * FROM schedule WHERE project = ? AND id = ?', project, id)
    if row is None:
        raise missing('That line of the schedule')
    return row


def add(store: Store, who: Who, project: str, given: Row) -> Row:
    _may_change(store, who, project)
    given = {k: v for k, v in given.items() if k in SHAPE}
    proposed = catalogue.proposal(given['job']) if given.get('job') else {}
    line = {'name': '', 'role': '', **START, **proposed, **given}
    line['look'] = _own_look(line, line['look'])
    _check(store, project, line)
    _check_owner_moves(who, line, START)
    id = new_id()
    with store.change():
        _check_job(store, project, line)
        _check_allowed(store, who, project, [*_lines(store, project), line], line)
        by = _by(who)
        # `machine`: the column of older lists; a line has none of its own now, so it stays empty.
        store.add(
            'schedule',
            project=project,
            id=id,
            **line,
            machine='',
            by=by,
            own_by=by,
            due=due_of(line, now()),
            made=now(),
        )
        tickets.note(store, project, None, 'project', f'New job: {_said(line)}', who)
    store.tell(project, 'schedule')
    return get(store, project, id)


def change(store: Store, who: Who, project: str, id: str, given: Row) -> Row:
    """A session that is at work keeps the limits it started with."""
    _may_change(store, who, project)
    with store.change():
        before = get(store, project, id)
        if 'look' in given:
            given = {**given, 'look': _own_look(before, given['look'])}
        chosen = {k: v for k, v in given.items() if k in SHAPE and v != before[k]}
        if 'job' in chosen:
            raise Refused('A line keeps the job it was made from. Take it off, and turn on the other job.')
        if chosen:
            line = {**before, **chosen}
            _check(store, project, line)
            _check_owner_moves(who, line, before, chosen)
            others = [one for one in _lines(store, project) if one['id'] != id]
            _check_allowed(store, who, project, [*others, line], line)
            if set(chosen) & {
                *WHEN,
                'starts',
            }:  # a time that was missed on the old plan is not caught up with
                chosen['due'] = due_of(line, now())
            if set(chosen) & {'look', 'role'}:  # what the session is told to do is now this one's words
                chosen['by'] = _by(who)
            if 'own_words' in chosen:
                chosen['own_by'] = _by(who)
            store.set('schedule', {'project': project, 'id': id}, **chosen)
            tickets.note(store, project, None, 'project', f'Changed the job {_said(line)}', who)
    store.tell(project, 'schedule')
    return get(store, project, id)


def _own_look(line: Row, look: str) -> str:
    """The text a line keeps for itself: none while it is that of its job or only blanks, so that a better
    one reaches it."""
    if line['job'] and look.strip() in ('', catalogue.jobs().get(line['job'], {}).get('look')):
        return ''
    return look


def _check_job(store: Store, project: str, line: Row) -> None:
    """A new line made from a job of the catalogue: once in a project, and where a machine can do it."""
    if not line['job']:
        return
    if on := next((one for one in _lines(store, project) if one['job'] == line['job']), None):
        raise Refused(f'That job is on already, as {on["name"]}.', 409)
    needs = catalogue.needs_of(line)
    if why := place.lacking(store, projects.get(store, project), needs):
        raise Refused(f'{line["name"]} cannot be turned on. {why}', 409)


def _check_owner_moves(who: Who, line: Row, before: Row, chosen: Row | None = None) -> None:
    """Only the owner names a branch a line may move, and only the owner changes what a line that moves one
    runs: its commands and the branch they run in. Anybody else may keep it on, as it is."""
    if who.owner:
        return
    if chosen is None:  # a new line
        if line['moves']:
            raise Refused('Only the owner names a branch that a line may move.', 403)
        return
    if 'moves' in chosen:
        raise Refused('Only the owner names a branch that a line may move.', 403)
    if (before['moves'] or line['moves']) and set(chosen) & {'commands', 'branch', 'starts'}:
        raise Refused('Only the owner changes what a line that moves a branch runs, and when.', 403)


def _by(who: Who) -> str:
    return 'the owner' if who.owner else who.name


def remove(store: Store, who: Who, project: str, id: str) -> None:
    """A session of it that is at work goes on, within its limits."""
    _may_change(store, who, project)
    with store.change():
        line = get(store, project, id)
        _check_allowed(store, who, project, [], None)
        store.run('DELETE FROM schedule WHERE project = ? AND id = ?', project, id)
        tickets.note(store, project, None, 'project', f'Took off the job {line["name"]}', who)
    store.tell(project, 'schedule')


def again(store: Store, who: Who, project: str, id: str) -> Row:
    """One that failed too often in a row may start again: what failed before now no longer counts."""
    _may_change(store, who, project)
    with store.change():
        line = get(store, project, id)
        _check_allowed(store, who, project, [], None)
        store.set('schedule', {'project': project, 'id': id}, again=now())
        tickets.note(store, project, None, 'project', f'{line["name"]} may start again', who)
    store.tell(project, 'schedule')
    return get(store, project, id)


def put(store: Store, who: Who, project: str, name: str, given: Row, off: bool = False) -> Row:
    """For a tool: the line of that name, or without a name the one of that job, is put on, changed, or taken
    off. Then the list as it is; the catalogue without its long texts, which a line that is on shows."""
    who.may_change(project)  # a tool that changes: so not for a session on a schedule, also to read
    job = given.get('job', '')
    if name.strip() or job:
        which, value = ('name', name) if name.strip() else ('job', job)
        same = [one for one in _lines(store, project) if one[which] == value]
        if off and not same:
            raise missing('That line of the schedule')
        if off:
            remove(store, who, project, same[0]['id'])
        elif same:
            change(store, who, project, same[0]['id'], given)
        else:
            add(store, who, project, {**given, **({'name': name} if name.strip() else {})})
    listed = every(store, who, project)
    short = [{k: v for k, v in one.items() if k != 'look'} for one in listed['catalogue']]
    return {**listed, 'catalogue': short}


def _lines(store: Store, project: str) -> list[Row]:
    return store.all('SELECT * FROM schedule WHERE project = ? ORDER BY made, rowid', project)


def _a_day(lines: list[Row]) -> float:
    """What the list may cost in a day at the most, in dollars: of the lines that say an amount."""
    return sum(line['cost'] * A_WEEK[line['every']] / 7 for line in lines)


def _may_change(store: Store, who: Who, project: str) -> None:
    """The owner. And, as far as the owner's settings go: the orchestrator and a session the owner opened."""
    projects.get(store, project)
    if who.owner:
        return
    who.may_change(project)
    mine = store.one('SELECT role FROM sessions WHERE id = ?', who.session) if who.session else None
    if not (who.by_hand or (mine and mine['role'] == crew.ORCHESTRATOR)):
        raise Refused(
            'Only the owner, the orchestrator and a session the owner opened change which sessions are on'
            ' a schedule.',
            403,
        )


def _check_allowed(store: Store, who: Who, project: str, lines: list[Row], line: Row | None) -> None:
    """What anybody but the owner leaves on the list stays within the owner's two numbers. `lines`: the list
    as it would be. `line`: the one that is new or changed."""
    if who.owner:
        return
    settings = projects.get(store, project)['settings']
    most, dollars = settings['schedule_lines'], settings['schedule_dollars']
    if not most:
        raise Refused(
            "Only the owner changes the schedule of this project. In the project's settings the owner can"
            ' let agents keep some lines on it.',
            403,
        )
    if line is None:
        return
    if len(lines) > most:
        raise Refused(
            f'That would be {projects.counted(len(lines), "line")} on the schedule, and the owner lets agents'
            f' keep it at {most} at the most. Take one off, or ask the owner.',
            409,
        )
    if not line['cost'] and not line['commands'].strip():  # a command costs no Claude
        raise Refused('Say the most one session of it may cost in dollars. Only the owner leaves that open.')
    if (a_day := _a_day(lines)) > dollars:
        raise Refused(
            f'With this the schedule may cost ${a_day:.2f} a day, and the owner lets agents keep it at'
            f' ${dollars} a day at the most. Make it cheaper or less often, or ask the owner.',
            409,
        )


def _said(line: Row) -> str:
    on = {'day': 'every day', 'week': 'every week', 'month': 'every month'}[line['every']]
    cost = f' or ${line["cost"]:g}' if line['cost'] else ''
    return f'{line["name"]}, {on} at {line["at"]}, at most {line["minutes"]} min{cost}'


def _check(store: Store, project: str, line: Row) -> None:
    if not line['name'].strip() or len(line['name']) > 60 or not line['name'].isprintable():
        raise Refused('Give it a name of at most 60 characters, on one line.')
    if line['commands'].strip():
        _check_command_line(line)
    else:
        _check_role_line(store, project, line)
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
    _check_findings(line)


def _check_role_line(store: Store, project: str, line: Row) -> None:
    """A line whose session is a role: a Claude session, at its time, that finds what its role says."""
    settings = projects.get(store, project)['settings']
    if line['branch'] or line['moves'] or line['starts'] != 'time':
        raise Refused(
            'Only a line of commands names a branch, starts when a branch has something new, or moves one.'
        )
    if not line['role']:
        raise Refused('Give it a role, or the commands it runs.')
    if crew.agent(settings, line['role'])['lead']:
        raise Refused('The orchestrator works for the whole project, at no set time. Choose another role.')
    if line['role'] == crew.CHALLENGER:
        raise Refused('A challenger is asked for on a document, not on a schedule. Choose another role.')
    floor_words.role_text(store, project, line['role'])  # it says so when there is none


def _check_command_line(line: Row) -> None:
    """A line of commands: no session, so no role; its commands, the branch they run in and the branch they
    may move, which are plain names. It starts at its time, or when its branch has something new."""
    if line['role'] or line['job']:
        raise Refused('A line is either a role or commands, not both. Choose one.')
    if line['look']:
        raise Refused('What a session looks for is for a role. A line of commands says its commands instead.')
    commands.steps_of(line['commands'])
    for name in (line['branch'], line['moves']):
        if name and not commands.branch_ok(name):
            raise Refused('A branch is named plainly, such as next or story/KAI-282.')
    if line['starts'] not in STARTS:
        raise Refused('A line starts at its time (time) or when its branch has something new (new).')


def _check_findings(line: Row) -> None:
    if line['own_words'] and not line['job']:
        raise Refused(
            'What only holds for this project goes with a job of the catalogue. Without a job, say it in what'
            ' it looks for.'
        )
    if len(line['own_words']) > LOOK:
        raise Refused(f'What only holds for this project is at most {LOOK} characters.')
    if len(line['look']) > LOOK:
        raise Refused(
            f'What it looks for is at most {LOOK} characters. More belongs in the text of its role.'
        )
    if not 1 <= line['findings'] <= FINDINGS:
        raise Refused(f'The most findings of one session is a whole number from 1 to {FINDINGS}.')
    if not 0 <= line['days'] <= DAYS_KEPT:
        raise Refused(f'The days a finding waits to be taken up is 0, for ever, to {DAYS_KEPT}.')


# When


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (OSError, ValueError, KeyError):  # not there, or no name of one
        raise Refused(f'Kairos does not know the time zone {name}.') from None


def due_of(line: Row, after: float) -> float:
    """When a line is due next. A line that starts when its branch has something new is due at once: whether
    it has something new is looked at each round (`commands.wants_run`)."""
    return 0.0 if line['starts'] == 'new' else next_time(line, after)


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
    given = shares.of(store)
    for row in store.all(
        'SELECT s.project, s.id FROM schedule s JOIN projects p ON p.id = s.project'
        ' WHERE s.due <= ? AND p.archived = 0 ORDER BY s.due, s.rowid',
        now(),
    ):
        if given.get(row['project'], 0) == 0:  # a project at 0% starts nothing by itself: its lines wait
            continue
        # In one step, so that it starts once, also when two look at the same moment.
        with shared.apart(row['project']):
            try:
                with store.change():
                    line = get(store, row['project'], row['id'])
                    if line['due'] <= now() and line['commands'].strip():
                        if not commands.wants_run(store, line):
                            continue  # its branch has nothing new since its last run that passed
                        id = commands.start_line(store, line)
                        store.set(
                            'schedule',
                            {'project': line['project'], 'id': line['id']},
                            due=due_of(line, now()),
                            waited='',
                        )
                        started.append(id)
                    elif line['due'] <= now():
                        due, skipped = next_time(line, now()), _skipped(store, line)
                        if not skipped:
                            started.append(runs.start_run(store, line)['id'])
                        store.set(
                            'schedule',
                            {'project': line['project'], 'id': line['id']},
                            due=due,
                            waited='',
                            skipped=skipped,
                        )
                        if skipped:  # said on the list alone: it is no run, no failure and no news
                            store.tell(line['project'], 'schedule')
            except Refused as no:  # what holds it is said on the list, and kept for when it starts late
                _waited(store, row['project'], row['id'], no.said)
    for project in {row['project'] for row in store.all('SELECT project FROM schedule') if started}:
        store.tell(project, 'schedule')
    return started


def _skipped(store: Store, line: Row) -> str:
    """Why a line that looks only at new code has nothing to start for, in words. Empty when it starts."""
    since = runs.nothing_new_since(store, line)
    if since is None:
        return ''
    day = datetime.fromtimestamp(since, _zone(line['zone']))
    return f'Nothing new landed since {day.day} {day:%B}, so it did not start.'


def _waited(store: Store, project: str, id: str, said: str) -> None:
    """Keeps why a due line waits, so a session that starts late can say why. Written when that changes."""
    if get(store, project, id)['waited'] != said:
        with store.change():
            store.set('schedule', {'project': project, 'id': id}, waited=said)


def tell_reasons(store: Store, told: dict[str, list[tuple[str, str]]]) -> None:
    """One round: an open list is read again when a reason on it changed, also when only time passed. `told`:
    those of the round before, by project."""
    for row in store.all('SELECT DISTINCT project FROM schedule'):
        with shared.apart(project := row['project']):
            lines = store.all('SELECT * FROM schedule WHERE project = ? ORDER BY rowid', project)
            said = [(line['id'], why) for line in lines if (why := _why(store, OWNER, line))]
            if said != told.get(project, []):
                told[project] = said
                store.tell(project, 'schedule')


def give_up(store: Store) -> list[str]:
    """One round: a finding of a session on a schedule that nobody took up in the days of its line is given
    up. Taken up: it left the first state, or somebody wrote something on it. Without a state for what is
    given up, and once its line is off the list, it stays. A state between that the owner guards does not hold
    it: it was in none of them. Where the owner guards the state for what is given up, only the owner puts it
    there: it stays, and no longer holds its line (`rules._findings_wait`)."""
    gone = []
    for row in rules.nobody_took_up(store):
        project, key = row['project'], row['key']
        with shared.apart(project), store.change():
            states = projects.get(store, project)['settings']['states']
            closed = [state for state in states if state['column'] == 'closed']
            written = (
                store.one(  # again, now that nobody else changes it: a ticket that moved has that written
                    "SELECT 1 FROM activity WHERE project = ? AND ticket = ? AND kind != 'new'", project, key
                )
            )
            if len(closed) < 2 or written or closed[-1].get('owner'):
                continue
            why = f'Nobody took it up in {projects.counted(row["days"], "day")}, so Kairos gave it up.'
            tickets_move.move(store, KAIROS, project, key, closed[-1]['id'], why, passes=True)
            gone.append(key)
    return gone


def hold(store: Store) -> None:
    """One round: what used all it may is stopped, whatever it is doing."""
    for row in store.all(
        "SELECT id, project FROM sessions WHERE schedule IS NOT NULL AND state NOT IN ('ended', 'failed')"
    ):
        with shared.apart(row['project']), store.change():
            one = shared.session(store, row['id'])
            if one['state'] in shared.OVER or not (reached := ceilings.used_up(one)):
                continue
            if not one['most'].get('reached'):
                ceilings.reaches_limit(store, one, reached)
            if not shared.leaving(store, one['id']):
                floor_sessions.stop(store, KAIROS, one['id'])
            on = any(m['id'] == one['machine'] and m['on'] for m in machines.machines(store))
            if not on and shared.session(store, one['id'])['state'] not in shared.OVER:
                # Nobody can stop it there now. Its key ends here, and its program as soon as that machine
                # is back.
                floor_sessions.end(store, one['id'], 'ended')
