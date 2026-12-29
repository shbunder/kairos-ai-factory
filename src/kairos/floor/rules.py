"""The rules that say why a ticket or a line does not start now (`why_not`), and the tables that hold them."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime

from kairos import catalogue, crew, holds, projects, shares, tickets, tickets_group, tickets_write
from kairos.errors import Refused
from kairos.floor import phases, results
from kairos.floor.machines import machines, one_machine
from kairos.floor.place import _far, _needs_of, _place, _place_at, goes_outside, keep_by, only_place
from kairos.floor.scene import Reason, Scene, Wish, _ticket_full
from kairos.floor.shared import AT_WORK, DAY, MISSING, OVER, PAUSES, RAISE, RETRIES, RETRY_PASSES
from kairos.floor.words import _role_for, _worker, role_text
from kairos.store import Row, Store, now
from kairos.who import KAIROS, MEMBER, OWNER, Who

PLAN_FULL = 90  # percent of the Claude plan; above it no orchestrator is woken and no schedule starts
PLAN_LOW = 75  # percent of the Claude plan from which it is running low: reviews go before new builds


def why_not(here: Scene, wish: Wish, place: bool = True) -> Reason | None:
    """The one place that decides whether a session starts on a ticket, and says why not: the first that
    holds. The board shows it, and `start` goes by it, so the two never differ. Nothing: it can start.

    First what stops everybody: the ticket itself, then the machines, then the limits of the project. Then
    what the board says of a ticket that is free, which stops nobody who may hand out work.
    A new rule is one more function in one of the two lists.

    Something strange about one ticket is the reason of that ticket, and of no other.

    `place`: False leaves out whether a machine has a place for it (see `_kept_for`, which that rule asks)."""
    if wish.line:
        return _why_no_run(here, wish)
    stops = STOPS if place else [rule for rule in STOPS if rule is not _no_machine]
    try:
        if why := next((why for rule in stops if (why := rule(here, wish))), None):
            return why
        if why := _plan_holds(here, wish):  # the reserve, and the plan nearly used up: one place
            return why
        if wish.who.kind != KAIROS.kind:
            return None
        return next((replace(why, starts=True) for rule in HOLDS if (why := rule(here, wish))), None)
    except Exception as problem:
        key = wish.ticket['key']
        print(f'kairos: {here.id}: cannot tell whether {key} can start: {problem!r}', flush=True)
        return Reason(
            'strange',
            f'Kairos cannot tell whether {key} can start: something in the ticket or in the project settings'
            ' is not as it should be.',
        )


def _why_no_run(here: Scene, wish: Wish) -> Reason | None:
    """The same for a session on a schedule. It always starts by itself, so all that holds it stops it."""
    why = next((why for rule in RUN_STOPS if (why := rule(here, wish))), None)
    return why and replace(why, text=why.text.replace('the ticket can start', 'it can start'))


def _job_gone(here: Scene, wish: Wish) -> Reason | None:
    """A session with nothing to look for costs money and finds nothing."""
    line = wish.line or {}
    if not catalogue.is_gone(line):
        return None
    return Reason(
        'job',
        f'Kairos no longer brings the job {line["job"]}: write what it looks for, or take it off.',
    )


def _run_before(here: Scene, wish: Wish) -> Reason | None:
    """Never two of the same line at once."""
    line = wish.line or {}
    if not here.store.one(
        "SELECT 1 FROM sessions WHERE project = ? AND schedule = ? AND state NOT IN ('ended', 'failed')",
        here.id,
        line['id'],
    ):
        return None
    return Reason('before', 'The one before it is still at work: it can start when that one is over.')


HALF_RHYTHM = {
    'day': DAY / 2,
    'week': 3.5 * DAY,
    'month': DAY * 365.25 / 24,
}  # a line late by this goes first


def is_late(line: Row, at: float) -> bool:
    """A line of the Horae late by half its own rhythm: it goes before new builds, but not before a review
    or a landing. Measured from the moment it was due, so one with a fixed hour is never before that hour."""
    return at - line['due'] > HALF_RHYTHM[line['every']]


def _ticket_wants_place(here: Scene, wish: Wish) -> Reason | None:
    """A line of the Horae waits while a ticket that could start takes the same place: the ticket goes first.
    A line that is late goes before new builds, so only a review or a landing holds it then. The place is the
    one the rule for a ticket picks, as it is for a ticket: so a ticket of any project that gets a place from
    Kairos counts."""
    place, agent, _, _ = _place_at(here, wish)
    if not place:
        return None
    late = is_late(wish.line or {}, now())
    outside = _far(one_machine(here.store, place), agent)
    found = _ticket_that_wants(here.store, place, reviews_only=late, outside=outside)
    if not found:
        return None
    key, project, name = found
    who = key if project == here.id else f'{project}/{key}'
    if late:
        return Reason(
            'wants',
            f'It is late, so it goes before new builds, but it waits for {who}, a review or a landing that'
            f' can start on {name} now.',
        )
    return Reason('wants', f'It waits for {who}, which can start on {name} now: it goes after that ticket.')


def _ticket_that_wants(
    store: Store, place: str, reviews_only: bool, outside: bool = False
) -> tuple[str, str, str] | None:
    """The first ticket that Kairos hands out work to, that could start now and whose place is `place`: its
    key, its project, and the name of the machine. With `reviews_only`, only a review or a landing counts.
    `outside`: the place is the one outside that machine, which every machine that offers it shares."""
    for here in _handed_out(store):
        project, builders = here.id, tickets.builder_roles(here.settings)
        for ticket in tickets.board(store, OWNER, project):
            role = _role_for(here.settings, ticket)
            if (reviews_only and role in builders) or not _could_start(here, ticket):
                continue
            there, agent, _, _ = _place_at(here, Wish(ticket, KAIROS, role))
            if not there:
                continue
            machine = one_machine(store, there)
            # A ticket that goes to a place outside the machine takes no place of it, nor the other way round.
            if _far(machine, agent) != outside or (there != place and not outside):
                continue
            where = machine['report']['where'][agent]['place'] if outside else machine['name']
            return ticket['key'], project, where
    return None


def _handed_out(store: Store) -> Iterator[Scene]:
    """The projects that Kairos starts work in by itself: not archived, with a share, and switched on."""
    for project, share in shares.of(store).items():
        if share <= 0:  # a project at 0% starts nothing by itself
            continue
        try:
            here = Scene(store, project)
        except Exception as problem:  # broken settings keep no place of the others: their own rules say so
            print(f'kairos: {project}: its settings do not read: {problem!r}', flush=True)
            continue
        if here.settings['coordinator']:
            yield here


@keep_by
def _kept_for(here: Scene) -> set[str]:
    """The machines that open work of any project keeps: it fits only that one, and Kairos would start it
    there by itself if a place were free. That is asked of the rules themselves, all but the one on places,
    which asks this. Only of work that fits one machine, and no more once that machine is kept. Work that goes
    to a place outside the machines now keeps none."""
    kept: set[str] = set()
    if len(here.machines) < 2:
        return kept  # there is no other place to leave it for
    for there in _handed_out(here.store):
        for ticket in here.store.all('SELECT * FROM tickets WHERE project = ? AND session IS NULL', there.id):
            role = _worker(there.settings, ticket)
            if not role:
                continue
            wish = Wish(ticket, KAIROS, role)
            only = there.once(only_place, there, role, _needs_of(there, wish))
            if only - kept and _could_start(there, ticket, place=False) and not goes_outside(there, wish):
                kept |= only
    return kept


def _could_start(here: Scene, ticket: Row, place: bool = True) -> bool:
    """Whether Kairos would start a session on this ticket now: nothing holds it, nobody works on it yet.
    `place`: False asks whether it would if a place were free."""
    if ticket['session'] or here.column.get(ticket['state']) == 'closed':
        return False
    why = why_not(here, Wish(ticket, KAIROS, _role_for(here.settings, ticket)), place)
    return why is not None and why.rule == FREE


UNTAKEN = 10  # findings of one line that nobody took up: with so many it does not start


FAILS = 3  # sessions of one line that failed in a row: then it waits for somebody


def nobody_took_up(store: Store) -> list[Row]:
    """The findings of sessions on a schedule that nobody took up in the days of their line, on every project
    that is not archived: each stands where it was put, and nobody wrote on it."""
    return store.all(
        'SELECT t.project, t.key, l.id AS line, l.days FROM tickets t JOIN sessions s ON s.id = t.found_by'
        ' JOIN schedule l ON l.project = s.project AND l.id = s.schedule JOIN projects p ON p.id = t.project'
        " WHERE t.found_by != '' AND l.days > 0 AND p.archived = 0 AND t.created <= ? - l.days * 86400.0"
        ' AND NOT EXISTS (SELECT 1 FROM activity a'
        " WHERE a.project = t.project AND a.ticket = t.key AND a.kind != 'new')",
        now(),
    )


def _findings_wait(here: Scene, wish: Wish) -> Reason | None:
    """More findings help nobody while those before them still stand where they were put. Where only the owner
    moves a ticket to what is given up, Kairos cannot give up those nobody took up in time: they stay, and
    count no more, so they do not hold the line for good."""
    line, first = wish.line or {}, here.settings['states'][0]
    n = here.store.one(
        'SELECT COUNT(*) AS n FROM tickets t JOIN sessions s ON s.id = t.found_by'
        ' WHERE t.project = ? AND s.schedule = ? AND t.state = ?',
        here.id,
        line['id'],
        first['id'],
    )['n']
    closed = [state for state in here.settings['states'] if state['column'] == 'closed']
    if n >= UNTAKEN and len(closed) > 1 and closed[-1].get('owner'):
        late = nobody_took_up(here.store)
        n -= len([one for one in late if (one['project'], one['line']) == (here.id, line['id'])])
    if n < UNTAKEN:
        return None
    return Reason(
        'untaken',
        f'{n} of its findings still stand in {first["title"]}: it can start when fewer than {UNTAKEN} do.',
    )


def _one_at_a_time(here: Scene, wish: Wish) -> Reason | None:
    """A machine runs only so many sessions on a schedule at once, of every project together: one, unless
    its runner.toml says another number. So two heavy ones never run side by side. One that works outside the
    machine burdens it with nothing: it neither waits for this nor counts."""
    place, agent, _, _ = _place_at(here, wish)
    if not place:
        return None
    machine = one_machine(here.store, place)
    if _far(machine, agent):
        return None
    most = max(1, int(machine['report'].get('horae') or 1))
    marks = ', '.join('?' * len(AT_WORK))
    at_work = here.store.all(
        "SELECT agent FROM sessions WHERE machine = ? AND ours = 1 AND schedule != ''"  # noqa: S608
        f' AND state IN ({marks})',
        place,
        *AT_WORK,
    )
    n = sum(not _far(machine, one['agent']) for one in at_work)
    if n < most:
        return None
    jobs = projects.counted(most, 'job')
    text = f'{machine["name"]} runs {jobs} at a time, and {n} {"is" if n == 1 else "are"} at work'
    return Reason('horae', f'{text}: it can start when one ends.')


def _keeps_failing(here: Scene, wish: Wish) -> Reason | None:
    line = wish.line or {}
    last = here.store.all(
        'SELECT state FROM sessions WHERE project = ? AND schedule = ? AND started > ?'
        ' ORDER BY started DESC LIMIT ?',
        here.id,
        line['id'],
        line.get('again', 0),
        FAILS,
    )
    if len(last) < FAILS or any(one['state'] != 'failed' for one in last):
        return None
    return Reason(
        'failing',
        f'It failed {FAILS} times in a row: it can start when somebody presses Try again at the job.',
    )


def _stands_nowhere(here: Scene, wish: Wish) -> Reason | None:
    state = wish.ticket['state']
    if state in here.column:
        return None
    return Reason('strange', f'This project has no state {state}. Move the ticket to one that it has.')


def _in_a_group(here: Scene, wish: Wish) -> Reason | None:
    """A ticket built in another's group starts nothing of its own: the session of the first has it."""
    if not (lead := tickets_group.follows(wish.ticket)):
        return None
    return Reason(
        'group', f'{wish.ticket["key"]} is built in one group with {lead}: it goes where {lead} goes.'
    )


def _asks_the_owner(here: Scene, wish: Wish) -> Reason | None:
    """An open question to the owner about the ticket holds it by itself: see holds.py. A command that runs on
    it already goes on, and the board says that it runs."""
    key = wish.ticket['key']
    numbers = here.asked.get(key)
    if not numbers or phases.runs_now(here.store, here.id, key, wish.ticket['state']):
        return None
    return Reason('question', holds.waits(key, numbers))


def _waits(here: Scene, wish: Wish) -> Reason | None:
    ticket = wish.ticket
    waits = tickets.open_blockers(here.store, here.id, ticket, here.stands)
    if not waits:
        return None
    if gone := [key for key in waits if key not in here.stands.state]:
        return Reason('waits', f'{ticket["key"]} waits for {", ".join(gone)}, which does not exist.')
    return Reason('waits', f'{ticket["key"]} waits for {", ".join(waits)} to be done.')


def _for_a_person(here: Scene, wish: Wish) -> Reason | None:
    try:
        tickets_write.check_for_a_person(here.store, wish.who, here.id, wish.ticket)
    except Refused as no:
        return Reason('person', no.said)
    return None


def _owner_moves_it(here: Scene, wish: Wish) -> Reason | None:
    if here.column[wish.ticket['state']] != 'backlog':
        return None  # it stays where it is
    try:  # the limit of the state is `_no_place_in_state`'s to say
        tickets.enters(
            here.store, wish.who, here.id, wish.ticket['key'], wish.ticket['state'], here.first, room=False
        )
    except Refused as no:
        return Reason('owner', f'{no.said} So the owner starts it, or moves it there.')
    return None


NOBODY = 'nobody_next'  # a state in progress that no agent works in, and a ticket in it that nobody has


def nobody_text(title: str) -> str:
    return f"No agent works on tickets in {title}. Choose one in the project's settings, under Flow."


def _nobody_next(here: Scene, wish: Wish) -> Reason | None:
    """A ticket in a state in progress that no agent is next on, and that nobody has: the owner chooses one
    in the project's settings. A ticket a person has is that person's; one with an agent has that agent."""
    ticket = wish.ticket
    if (
        here.column.get(ticket['state']) != 'active'
        or ticket['assignee']
        or crew.by_state(here.settings, ticket)
    ):
        return None
    return Reason(NOBODY, nobody_text(here.title[ticket['state']]))


def _no_role(here: Scene, wish: Wish) -> Reason | None:
    try:
        crew.check_ticket_worker(here.settings, wish.role)
        here.once(role_text, here.store, here.id, wish.role)
    except Refused as no:
        return Reason('nobody', no.said)
    return None


def _had_its_sessions(here: Scene, wish: Wish) -> Reason | None:
    """Only a builder start counts. At the most, a builder waits for the owner's Go on, and after Stop for the
    owner or the orchestrator to take the ticket up. A review or a landing always goes on."""
    key = wish.ticket['key']
    if wish.role not in tickets.builder_roles(here.settings) or key not in here.at_ceiling:
        return None
    if wish.ticket['stopped']:
        if _takes_up(here.store, wish.who):
            return None
        return Reason('ticket_full', f'{_ticket_full(here.store, here.id, key)} {TAKE_UP}')
    return Reason('ticket_full', f'{_ticket_full(here.store, here.id, key)} {RAISE_TICKET}')


def _no_place_in_state(here: Scene, wish: Wish) -> Reason | None:
    if here.column[wish.ticket['state']] != 'backlog':
        return None  # it stays where it is
    full = here.once(here.state_full, here.first)
    return Reason('state_full', full) if full else None


def _agent_is_busy(here: Scene, wish: Wish) -> Reason | None:
    full = here.once(here.agent_full, wish.role)
    return Reason('agent_full', full) if full else None


def _day_is_full(here: Scene, wish: Wish) -> Reason | None:
    return Reason('day_full', f'{here.day_full} {RAISE}') if here.day_full else None


def _no_machine(here: Scene, wish: Wish) -> Reason | None:
    return _place(here, wish)[1]


def _is_archived(here: Scene, wish: Wish) -> Reason | None:
    if not here.project['archived']:
        return None
    return Reason('archived', 'This project is archived, so no job starts in it.')


FRESH = 1200.0  # seconds: a runner reads the plan every ten minutes, so older numbers are old


def reading_counts(reset: float | None, at: float) -> bool:
    """Whether a reading of a window of the plan still counts at `at`, for the reserve and for the plan nearly
    used up: until the reset of that window has come. After it, what was read says nothing of the window any
    more, and nothing holds on it, until the next reading arrives. That reading may show the plan still full:
    then the rules hold again from that reading on, and work that started before it is not stopped. A reset
    that is not known (None) counts as before."""
    return reset is None or reset > at


def _by_the_factory(store: Store, who: Who) -> bool:
    """Kairos itself, or the orchestrator that hands work out. Not the owner, who starts what they choose."""
    if who.kind == KAIROS.kind:
        return True
    row = store.one('SELECT role FROM sessions WHERE id = ?', who.session) if who.session else None
    return bool(row and row['role'] == crew.ORCHESTRATOR)


def _takes_up(store: Store, who: Who) -> bool:
    """Who may take a stopped ticket up: the owner, or the orchestrator. Not Kairos by itself, and not
    somebody the owner invited: a Stop holds against them."""
    if who.owner:
        return True
    row = store.one('SELECT role FROM sessions WHERE id = ?', who.session) if who.session else None
    return bool(row and row['role'] == crew.ORCHESTRATOR)


def _plan_holds(here: Scene, wish: Wish | None) -> Reason | None:
    """The one place that says whether the Claude plan holds back a start, words, or the wake-up of the
    orchestrator. `wish` is what would start; None is the wake-up of the orchestrator by Kairos. The first of
    these that holds is the reason. The owner's reserve on each window holds every such thing of Kairos and
    of the orchestrator, and it is nothing at the reset. A plan nearly used up (from PLAN_FULL on) holds what
    Kairos starts by itself, and the wake-ups of the orchestrator. Nothing here holds the owner's own
    starts."""
    if why := _reserve(here, wish):
        return why
    if wish is not None and not (
        wish.who.kind == KAIROS.kind and (wish.line or here.settings['coordinator'])
    ):
        return None
    for place in here.machines:
        if place['on'] and (line := _full_line(place, now())):
            which = f' ({line["title"]})' if line.get('title') else ''
            until = f'that is set back, {line["resets"]}' if line.get('resets') else 'there is room again'
            return Reason(
                'plan',
                f'The Claude plan on {place["name"]} is {line["percent"]}% used{which}. From {PLAN_FULL}% on'
                f' Kairos starts nothing, until {until}.',
                starts=wish is not None and not wish.line,
            )
    return None


def reserve_gap(store: Store, settings: Row) -> str:
    """Said on the board and the settings page, while a reserve is set: a machine that is on and gives no
    readable window holds nothing, so the reserve does not hold there; and a reset of its plan that the runner
    could not read is named, with the machine. '' when there is nothing to say."""
    percent = settings['reserve']
    if not percent:
        return ''
    on = [m for m in machines(store) if m['on']]
    names = [
        m['name'] for m in on if not any(line.get('length') for line in m['report'].get('windows') or [])
    ]
    said = []
    if names:
        who = names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'
        plan = 'The Claude plan' if len(names) == 1 else 'The Claude plans'
        holds = 'has no readable window' if len(names) == 1 else 'have no readable window'
        said.append(f'{plan} on {who} {holds}, so the reserve of {percent}% holds nothing there.')
    for m in on:
        for line in m['report'].get('plan') or []:
            if line.get('resets') and 'reset_at' in line and line['reset_at'] is None:
                said.append(
                    f'Kairos cannot read the reset of {line["title"]} on {m["name"]}: "{line["resets"]}".'
                )
    return ' '.join(said)


def _reserve(here: Scene, wish: Wish | None) -> Reason | None:
    """The owner's reserve on each window of the Claude plan (the setting `reserve`, in percent; 0 is off).
    Less left than the reserve: nothing starts by itself or by the orchestrator, until the window resets.
    The reserve shrinks with the time left in the window, so it is nothing at the reset.

    What is left only goes down until a reset. So a reading that was under the reserve when it was read holds
    until that reset, also when it is old. An old reading that was above it holds nothing; a missing one holds
    nothing either. Once a window has reset, what was read of it counts for nothing."""
    percent = here.settings['reserve']
    if not percent or (wish is not None and not _by_the_factory(here.store, wish.who)):
        return None
    at = now()
    for place in here.machines:
        for line in (place['report'].get('windows') or []) if place['on'] else []:
            if why := _window_holds(percent, place['name'], line, at):
                return why
    return None


def _window_holds(percent: int, machine: str, line: Row, at: float) -> Reason | None:
    """`length` is how long the window lasts, as the runner names it. Without it, nothing holds."""
    if not reading_counts(line['resets'], at) or not line.get('length'):
        return None
    fresh = at - line['seen'] <= FRESH
    # An old reading is held to what it was when it was read: then it was under the reserve or it was not.
    read = at if fresh else line['seen']
    reserve = percent * min(1.0, (line['resets'] - read) / line['length'])
    left = 100 - line['used']
    if left >= reserve:
        return None
    until = datetime.fromtimestamp(line['resets']).strftime('%b %d, %H:%M')
    old = '' if fresh else f' The reading is {int((at - line["seen"]) // 60)} minutes old.'
    # The percent is the owner's setting; what it is now is smaller towards the reset, and never shown as 0%.
    now_is = 'less than 1%' if reserve < 1 else f'{reserve:.0f}%'
    return Reason(
        'reserve',
        f'The Claude plan on {machine} has {left:.0f}% left of {line.get("label", "the window")}. The reserve'
        f' the owner keeps is {percent}%, and it shrinks towards the reset: now it is {now_is}.'
        f' Until it resets, on {until}, nothing starts by itself or by the orchestrator.{old}',
    )


FREE = 'by_hand'  # the rule of a ticket that nothing holds: all that is left is who starts it


GIVEN = ('new', 'move', 'edit', 'assign')  # what puts a ticket where it stands and says what it asks


LEFT_UNDONE = 'left'
AGAIN = 'again'  # a session that could not run is started again after its pause


def _recent(store: Store, ticket: Row) -> list[Row]:
    """The newest sessions on a ticket, at most RETRIES + 1 of them, with the phase each ended in and the
    result each handed in or Kairos wrote."""
    return store.all(
        'SELECT s.role, s.state, s.failed_for, s.updated, s.waiting, s.said, s.phase, s.crossed, r.outcome,'
        ' r.at AS handed_at, r.state AS handed_in,'
        ' EXISTS (SELECT 1 FROM activity a WHERE a.project = s.project AND a.ticket = s.ticket'
        " AND a.kind = 'stop' AND a.at >= s.started) AS stopped"
        ' FROM sessions s'
        ' LEFT JOIN results r ON r.session = s.id'
        ' WHERE s.project = ? AND s.ticket = ? ORDER BY s.started DESC, s.rowid DESC LIMIT ?',
        ticket['project'],
        ticket['key'],
        RETRIES + 1,
    )


def _could_not_run(row: Row) -> bool:
    """A session that ended for a cause that can pass by itself (RETRY_PASSES) and handed in no result of its
    own: Kairos wrote its result, that it could not run. A session that handed in a result, success or failed,
    is the work itself: it is never tried again by Kairos. A session that ran through the change-over keeps
    the old rules: no result of its is written, so it is no 'could not run' either (changeover.py)."""
    return (
        row['state'] == 'failed'
        and row['failed_for'] in RETRY_PASSES
        and row['outcome'] not in results.HANDED
        and not row['crossed']
    )


def _broke_off(row: Row) -> bool:
    """A session that ended without a result, and without a cause that is known to pass or to stay: it stopped
    without a word, or it failed for a reason nobody named, such as a machine that was too busy to answer. So
    Kairos wrote that it could not run. Not one that somebody stopped, nor one that ran through the
    change-over (changeover.py)."""
    return (
        row['outcome'] == results.COULD_NOT_RUN
        and (row['state'], row['failed_for']) in (('ended', ''), ('failed', 'other'))
        and not (row['stopped'] or row['crossed'])
    )


def _in_a_row(here: Scene, ticket: Row, role: str, rows: list[Row]) -> list[Row]:
    """The newest sessions that could not run one after the other, all of this role and in the phase the
    ticket is in. A new commit does not start the count again; only a move of the ticket does. A move back to
    the state where work is ready takes nothing away: a start takes the ticket to the first state in
    progress, so its sessions there still count (KAI-418)."""
    phases_ = {ticket['state'], here.first} if ticket['state'] == here.last else {ticket['state']}
    found: list[Row] = []
    for row in rows:
        if row['role'] != role or row['phase'] not in phases_:
            break
        if not (_could_not_run(row) or _broke_off(row)):
            break
        found.append(row)
    if found and _broke_off(found[0]) and _moved_by_somebody(here, ticket, found[0]):
        return []
    return found


def _tried_enough(broken: list[Row]) -> bool:
    """Whether somebody looks now, after these sessions that could not run in a row, the newest first. A cause
    that passes is tried again RETRIES times. One that broke off is followed by one more, and when that one
    could not run either, whatever the cause, by none."""
    return len(broken) > RETRIES or any(_broke_off(one) for one in broken[1:])


def _moved_by_somebody(here: Scene, ticket: Row, last: Row) -> bool:
    """Whether a person or an agent moved the ticket while its last session was at work on it, or put it in a
    state in progress after that: they chose where it stands, so what comes next is theirs too. A move to the
    backlog once that session was over only says that it may be built. Kairos's own moves do not count."""
    backlog = {state['title'] for state in here.settings['states'] if state['column'] == 'backlog'}
    moves = here.store.all(
        "SELECT names, at FROM activity WHERE project = ? AND ticket = ? AND kind = 'move' AND speaker != ?"
        ' AND id > (SELECT COALESCE(MAX(id), 0) FROM activity'
        "  WHERE project = ? AND ticket = ? AND kind = 'start')",
        here.id,
        ticket['key'],
        KAIROS.kind,
        here.id,
        ticket['key'],
    )
    return any(move['at'] <= last['handed_at'] or move['names'].get('state') not in backlog for move in moves)


def _reason_of(row: Row) -> str:
    return (row['waiting'] or row['said'] or results.NO_REASON)[:200]


def _sent_back(here: Scene, ticket: Row, last: Row) -> bool:
    """Whether a phase sent the ticket back after its last session handed in a result: to where that session
    worked, or before it. Only a move by a phase counts (`tickets_move.by_phase`), and only when it is the
    last move: a ticket that a person or an agent moved back waits for somebody. Moves to the backlog after
    it take nothing away: a ticket that was sent back and then made ready may be built (KAI-379). How often a
    phase sends a ticket back is held in phases.py, and how often a builder starts by `_had_its_sessions`."""
    order = list(here.column)
    if last['outcome'] not in results.HANDED or last['handed_in'] not in order:
        return False
    worked = order.index(last['handed_in'])
    if order.index(ticket['state']) > worked:
        return False  # it went on
    place = {state['title']: i for i, state in enumerate(here.settings['states'])}  # a move keeps the title
    backlog = {state['title'] for state in here.settings['states'] if state['column'] == 'backlog'}
    moves = here.store.all(
        "SELECT speaker, names FROM activity WHERE project = ? AND ticket = ? AND kind = 'move' AND at >= ?"
        ' ORDER BY id DESC',
        here.id,
        ticket['key'],
        last['handed_at'],
    )
    move = next((one for one in moves if one['names'].get('state') not in backlog), None)
    return bool(
        move
        and move['speaker'] == KAIROS.kind
        and 'proof' in move['names']
        and place.get(move['names']['state'], len(order)) <= worked  # back, and not on to the next phase
    )


def _left_undone(here: Scene, wish: Wish) -> Reason | None:
    """Kairos never starts the same role twice in a row on a ticket by itself. A session that failed, that
    stopped without handing its ticket on, or whose ticket was moved back, would only be started again and
    again: somebody looks first. The owner or the orchestrator starts the next one. A session that could not
    run does not count: Kairos tries it again (`_retry_pause`), up to RETRIES times for a cause that passes
    and once when it broke off without a result (`_broke_off`). Only then is it for somebody to look at, with
    the reasons. Sessions of earlier phases of the ticket do not count.

    Two more do not count, since the next one does not do the same again. One whose machine lacked a program:
    the ticket needs that program now, so the next goes to a machine that has it. And one that handed in its
    result, after which a phase sent the ticket back (`_sent_back`)."""
    if not here.settings['coordinator']:
        return None
    rows = _recent(here.store, wish.ticket)
    broken = _in_a_row(here, wish.ticket, wish.role, rows)
    if broken:
        if not _tried_enough(broken):
            return None  # the pause (`_retry_pause`) decides, and then Kairos starts it again
        reasons = ' / '.join(dict.fromkeys(_reason_of(row) for row in broken))
        tried = f'tried it again {RETRIES} times' if len(broken) > RETRIES else 'tried it again'
        return Reason(
            LEFT_UNDONE,
            f'Its {wish.role} could not run {len(broken)} times in a row, and Kairos {tried}.'
            f' The reasons: {reasons} Kairos starts no more by itself: the owner or the orchestrator starts'
            ' the next one.',
        )
    if not rows or rows[0]['failed_for'] == MISSING or _sent_back(here, wish.ticket, rows[0]):
        return None
    if rows[0]['role'] == _role_for(here.settings, wish.ticket):
        return _same_role_again(here, wish, rows[0])
    return None


def _same_role_again(here: Scene, wish: Wish, last: Row) -> Reason:
    """Why no second session of the role starts by itself, as it happened: its last one did not hand the
    ticket on, or it did, and a newer commit made its result void (KAI-357)."""
    void = phases.void_of(here.store, here.id, wish.ticket['key'], wish.ticket['state'])
    if last['outcome'] == results.SUCCESS and void:
        return Reason(
            LEFT_UNDONE,
            f'Its last {wish.role} handed in success on commit {void["commit"][:7]}, but its branch is at'
            f' commit {void["head"][:7]}: that result is void, as the steps run again on a new commit.'
            f' Kairos starts no second {wish.role} by itself: the owner or the orchestrator starts it.',
        )
    return Reason(
        LEFT_UNDONE,
        f'Its last session was a {wish.role} too, and did not hand it on. Kairos starts no second one by'
        ' itself: the owner or the orchestrator starts it.',
    )


def _retry_pause(here: Scene, wish: Wish) -> Reason | None:
    """A session that could not run is tried again by Kairos, with the same role, after a pause that grows
    (PAUSES), as often as `_tried_enough` lets it in a phase of the ticket. Until the pause is over, the
    ticket is held back from Kairos; the owner and the orchestrator are not held by it. Where the coordinator
    is off, Kairos starts nothing, so there is no pause to tell of."""
    if not here.settings['coordinator']:
        return None
    rows = _recent(here.store, wish.ticket)
    broken = _in_a_row(here, wish.ticket, wish.role, rows)
    if not broken or _tried_enough(broken):
        return None
    n = len(broken)
    most = n if _broke_off(broken[0]) else RETRIES
    due = (rows[0]['updated'] or 0) + PAUSES[n - 1]
    if now() >= due:
        return None
    minutes = max(1, -(-int(due - now()) // 60))
    reason = _reason_of(rows[0])
    unit = 'minute' if minutes == 1 else 'minutes'
    return Reason(
        AGAIN,
        f'The {wish.role} could not run: {reason} Kairos tries it again in {minutes} {unit},'
        f' try {n} of {most}.',
    )


def _a_member_asked(here: Scene, wish: Wish) -> Reason | None:
    """A session works on the owner's machine and plan. A ticket that a member put where it stands, or
    changed last, Kairos does not start by itself: the owner or the orchestrator does, as before Kairos
    handed out the work."""
    if not here.settings['coordinator']:
        return None
    marks = ', '.join('?' * len(GIVEN))
    last = here.store.one(
        f'SELECT invited FROM activity WHERE project = ? AND ticket = ? AND kind IN ({marks})'  # noqa: S608 - only marks
        ' ORDER BY id DESC LIMIT 1',
        here.id, wish.ticket['key'], *GIVEN,
    )  # fmt: skip
    if last is None or last['invited'] != MEMBER:
        return None
    return Reason('member', 'A member put it here or changed it. The owner or the orchestrator starts it.')


def _not_by_itself(here: Scene, wish: Wish) -> Reason | None:
    if here.settings['coordinator']:
        return Reason(FREE, 'Free to start. Kairos starts it when its turn comes: the nearest to done first.')
    return Reason(FREE, 'Free to start. This project does not start work by itself: the owner starts it.')


RAISE_TICKET = 'The owner says Go on for it, or raises the number in the project settings.'


TAKE_UP = 'Nothing starts on it until the owner or the orchestrator takes it up.'


def _of_each(
    rule: Callable[[Scene, Wish], Reason | None], begun: bool = True
) -> Callable[..., Reason | None]:
    """A rule about one ticket, asked of each ticket of the group that the wish's ticket leads: a start on the
    first is a start on all of them. `begun`: False for a rule about the sessions a ticket had. Those of the
    others are from before the group, so they count only until it has begun; from then on the first has the
    sessions of all."""

    def of_each(here: Scene, wish: Wish) -> Reason | None:
        if why := rule(here, wish):
            return why
        if not begun and here.column.get(wish.ticket['state']) != 'backlog':
            return None
        for one in tickets_group.members(here.store, here.id, wish.ticket['key'])[1:]:
            if why := rule(here, replace(wish, ticket=one)):
                key = one['key']
                return why if key in why.text else replace(why, text=f'{key}: {why.text}')
        return None

    return of_each


# What stops everybody, in the order it is told. A rule that reads something only one ticket has stands in
# `_of_each`, or its own source counts the whole group: `holds.holding`, `tickets.open_blockers` and
# `tickets_write.check_for_a_person`. The others read what a group shares: its state, machine, branch, phase.
STOPS: tuple[Callable[[Scene, Wish], Reason | None], ...] = (
    _stands_nowhere, _in_a_group, _asks_the_owner, _waits, _for_a_person, _owner_moves_it, phases.reason,
    _nobody_next, _no_role, _of_each(_had_its_sessions), _no_machine, _day_is_full, _agent_is_busy,
    _no_place_in_state,
)  # fmt: skip


# What the board says of a free ticket. It stops nobody who may hand out work.
HOLDS: tuple[Callable[[Scene, Wish], Reason | None], ...] = (
    _is_archived, _of_each(_left_undone, begun=False), _retry_pause, _of_each(_a_member_asked),
    _not_by_itself,
)  # fmt: skip


# The same for a session on a schedule, which has no ticket.
RUN_STOPS: tuple[Callable[[Scene, Wish], Reason | None], ...] = (
    _is_archived, _no_role, _job_gone, _run_before, _keeps_failing, _findings_wait, _no_machine,
    _one_at_a_time, _ticket_wants_place, _day_is_full, _agent_is_busy, _plan_holds,
)  # fmt: skip


def _count_wake(store: Store, who: Who, one: Row) -> None:
    """A builder woken up after its end is one more builder start on its ticket. Whoever wakes it, the owner
    or the orchestrator takes a stopped ticket up with it."""
    if one['state'] not in OVER or not one['ticket']:
        return
    if one['role'] not in tickets.builder_roles(projects.get(store, one['project'])['settings']):
        return
    store.set('sessions', {'id': one['id']}, wakes=one['wakes'] + 1)
    if _takes_up(store, who):
        for key in tickets_group.keys_of(store, one['project'], one['ticket']):
            store.set('tickets', {'project': one['project'], 'key': key}, stopped=0)


def _full_line(place: Row, at: float, percent: int = PLAN_FULL) -> Row | None:
    """The first limit of the plan on this machine that is used up from `percent` on, and whose reading still
    counts."""
    lines = place['report'].get('plan') or []
    return next(
        (
            line for line in lines
            if line.get('percent', 0) >= percent and reading_counts(line.get('reset_at'), at)
        ),
        None,
    )  # fmt: skip
