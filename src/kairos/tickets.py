"""Tickets: what must be done, where it stands, and who has it."""

import re
from dataclasses import dataclass
from typing import Any

from kairos import clock, crew, landed, projects
from kairos.errors import Refused, missing
from kairos.given import Shape
from kairos.store import Row, Store, now
from kairos.who import KAIROS, Who

TYPES = ('story', 'bug', 'finding', 'task')
EDITABLE: Shape = {
    'title': str, 'body': str, 'done_when': str, 'type': str, 'milestone': str, 'area': str, 'priority': int,
    'blocked_by': [str], 'branch': str, 'assignee': str,
}  # fmt: skip
# What a request may say about a ticket. `add` and `edit` have switches beside these, for Kairos itself.
NEW: Shape = {'key': str, 'state': str, **EDITABLE}
CHANGE: Shape = {'version': int, **EDITABLE}
_KEY = re.compile(r'[A-Za-z][A-Za-z0-9]*(-[A-Za-z0-9]+)+')
LATELY = (
    60.0  # seconds: a machine that reported longer ago has not reported lately (floor/shared.py ON: the same)
)
REVIEW = 2000  # signs of what a review asked for, kept with the ticket it sent back


class Unproven(Refused):
    """A session says a ticket is finished and the machines see otherwise."""

    def __init__(self, key: str, why: str) -> None:
        super().__init__(f'{key} does not close: {why}', 409)
        self.why = why


def note(
    store: Store,
    project: str,
    ticket: str | None,
    kind: str,
    text: str,
    who: Who,
    words: str = '',
    ask: str | None = None,
    **names: str,
) -> int:
    """`text`: as people read it. The orchestrator is told the parts instead: `words`, what `who` typed
    themselves, and `names`, what somebody may have chosen, by its label in spoken.py. `ask`: the question
    this is, or answers. Answers the id of the line."""
    id = store.add(
        'activity', project=project, ticket=ticket, kind=kind, text=text, by=who.name, speaker=who.kind,
        invited=who.roles.get(project, ''), words=words, ask=ask, names=names, at=now(),
    )  # fmt: skip
    store.tell(project, 'activity')
    return id


def is_key(key: str | None) -> bool:
    return bool(key and _KEY.fullmatch(key))


def get(store: Store, project: str, key: str) -> Row:
    row = store.one('SELECT * FROM tickets WHERE project = ? AND key = ?', project, key)
    if row is None:
        raise missing(f'The ticket {key}')
    return row


def of_session(store: Store, project: str, session: str | None) -> str | None:
    """The ticket in this project that a session works on, or worked on last."""
    one = store.one('SELECT ticket FROM sessions WHERE id = ? AND project = ?', session, project)
    return one['ticket'] if one else None


def full(store: Store, who: Who, project: str, key: str) -> Row:
    who.may_use(project)
    ticket = get(store, project, key)
    ticket['activity'] = store.all(
        'SELECT * FROM activity WHERE project = ? AND ticket = ? ORDER BY id DESC LIMIT 100', project, key
    )
    rows = store.all(
        'SELECT * FROM sessions WHERE (project = ? AND ticket = ?)'
        ' OR EXISTS (SELECT 1 FROM json_each(earlier) WHERE value = ?) ORDER BY started DESC',
        project,
        key,
        f'{project}/{key}',
    )
    ticket['sessions'] = [crew.shown(store, crew.as_seen(who, row)) for row in rows]
    live = next((row for row in rows if row['id'] == ticket['session']), None)
    ticket['has'] = crew.has(store, projects.get(store, project)['settings'], ticket, live)
    ticket['time'] = clock.of_ticket(store, project, key)
    ticket['waits_for'] = open_blockers(store, project, ticket)
    ticket['at_ceiling'] = held_back(store, project).get(key, 0)
    return ticket


@dataclass(frozen=True)
class Stands:
    """Where every ticket of a project stands, read once: whoever looks at many tickets passes it on."""

    settings: Row
    state: dict[str, str]

    def closed(self) -> set[str]:
        done = {s['id'] for s in self.settings['states'] if s['column'] == 'closed'}
        return {key for key, state in self.state.items() if state in done}


def stands(store: Store, project: str) -> Stands:
    rows = store.all('SELECT key, state FROM tickets WHERE project = ?', project)
    return Stands(projects.get(store, project)['settings'], {row['key']: row['state'] for row in rows})


def board(store: Store, who: Who, project: str) -> list[Row]:
    """Every ticket, without its long text."""
    who.may_use(project)
    here = stands(store, project)
    settings = here.settings
    rows = store.all(
        'SELECT project, key, title, type, state, milestone, area, priority, blocked_by, session, branch,'
        ' assignee, unproven, position, version, updated, stopped FROM tickets WHERE project = ?'
        ' ORDER BY position, key',
        project,
    )
    full = held_back(store, project)
    live = {
        one['id']: one
        for one in store.all(
            'SELECT s.* FROM sessions s JOIN tickets t ON t.session = s.id WHERE t.project = ?', project
        )
    }
    return [
        {
            **row,
            'waits_for': open_blockers(store, project, row, here=here),
            'at_ceiling': full.get(row['key'], 0),
            'has': crew.has(store, settings, row, live.get(row['session'])),
        }
        for row in rows
    ]


def builder_roles(settings: Row) -> set[str]:
    """The agents that build: the ones that work on a ticket that is ready or being built. Only their starts
    count against the most builder starts on one ticket; a review or a landing never does."""
    roles = {settings['workers'].get(state, '') for state in ('ready', 'building')} - {''}
    return roles or {'builder'}


def begun(store: Store, project: str, roles: set[str]) -> dict[str, int]:
    """Per ticket, how many builder starts it had: each session of a builder, and each wake-up of one."""
    marks = ', '.join('?' * len(roles))
    rows = store.all(
        'SELECT ticket, SUM(1 + wakes) AS n FROM sessions WHERE project = ? AND ours = 1'  # noqa: S608 - marks
        f' AND ticket IS NOT NULL AND role IN ({marks}) GROUP BY ticket',
        project,
        *sorted(roles),
    )
    return {row['ticket']: row['n'] for row in rows}


def allowed(settings: Row, ticket: Row) -> int:
    """How many builder starts this ticket may have: the project's most, and what the owner said Go on for."""
    return settings['builder_starts_per_ticket'] + ticket['room']


def builder_next(settings: Row, ticket: Row) -> bool:
    """Whether a builder is the one that starts on this ticket next, by itself: not one a person has, and not
    a review. A ticket that waits for a review is not held back by its builder starts."""
    if crew.is_person(ticket['assignee']):
        return False
    return (ticket['assignee'] or crew.by_state(settings, ticket)) in builder_roles(settings)


def at_ceiling(store: Store, project: str) -> dict[str, int]:
    """The open tickets that need a builder and had as many builder starts as they may have, and how many.
    The rules of a start, a wake-up and a takeover read this, whether a session works on the ticket or not."""
    settings = projects.get(store, project)['settings']
    counts = begun(store, project, builder_roles(settings))
    closed = closed_keys(store, project)
    rows = store.all('SELECT key, room, state, assignee FROM tickets WHERE project = ?', project)
    return {
        row['key']: counts[row['key']]
        for row in rows
        if row['key'] in counts
        and row['key'] not in closed
        and builder_next(settings, row)
        and counts[row['key']] >= allowed(settings, row)
    }


def held_back(store: Store, project: str) -> dict[str, int]:
    """The tickets at their most that nothing works on now: the one condition the card, the ticket and the
    owner's question read. While a builder is still at work on the ticket, nothing is held back yet."""
    busy = {
        row['key']
        for row in store.all('SELECT key FROM tickets WHERE project = ? AND session IS NOT NULL', project)
    }
    return {key: n for key, n in at_ceiling(store, project).items() if key not in busy}


def closed_keys(store: Store, project: str) -> set[str]:
    return stands(store, project).closed()


def open_blockers(store: Store, project: str, ticket: Row, here: Stands | None = None) -> list[str]:
    """What it waits for: the tickets that block it and are not closed. The one place that says so: the
    board, starting a session and taking a ticket all ask here."""
    if not ticket['blocked_by']:
        return []
    free = (here or stands(store, project)).closed()
    return [key for key in ticket['blocked_by'] if key not in free]


def ready(store: Store, who: Who, project: str) -> list[Row]:
    """What can be picked up now: in the last backlog state, nobody on it, nothing blocking it."""
    states = [s['id'] for s in projects.get(store, project)['settings']['states'] if s['column'] == 'backlog']
    rows = board(store, who, project)
    return sorted(
        (r for r in rows if r['state'] == states[-1] and not r['session'] and not r['waits_for']),
        key=lambda r: (r['priority'], r['position']),
    )


def _clean(store: Store, project: str, fields: Row, key: str | None = None) -> Row:
    if 'title' in fields and not str(fields['title']).strip():
        raise Refused('A ticket needs a title.')
    if fields.get('type', 'story') not in TYPES:
        raise Refused(f'A ticket is one of: {", ".join(TYPES)}.')
    if not 1 <= int(fields.get('priority', 3)) <= 5:
        raise Refused('Priority goes from 1 (first) to 5 (last).')
    for blocker in fields.get('blocked_by') or []:
        if blocker == key:
            raise Refused('A ticket cannot wait for itself.')
        get(store, project, blocker)
    if fields.get('assignee'):
        crew.check_assignee(store, projects.get(store, project), fields['assignee'])
    return fields


def _check_hands_out(store: Store, who: Who, project: str, ticket: Row) -> None:
    """Who gives a ticket to somebody: people, and the orchestrator as long as no person has it."""
    if _works_on_one(store, who):
        raise Refused('Only people and the orchestrator hand out tickets.', 403)
    check_for_a_person(store, who, project, ticket)


def check_for_a_person(store: Store, who: Who, project: str, ticket: Row, session: str = '') -> None:
    """A ticket that is for a person reaches an agent only when a person says so. Every way to a ticket
    comes through here. `session`: who would work on it; one that has the ticket already keeps it."""
    if session and ticket['session'] == session:
        return
    if crew.is_person(ticket['assignee']) and not who.person:
        name = crew.holder(store, projects.get(store, project)['settings'], ticket['assignee'])['name']
        raise Refused(f'{ticket["key"]} is for {name}, who can give it to somebody else.', 409)


def _is_lead(store: Store, who: Who) -> bool:
    """The orchestrator is the one session Kairos started that works for the whole project."""
    return who.session is not None and store.one(
        'SELECT 1 FROM sessions WHERE id = ? AND role = ?', who.session, crew.ORCHESTRATOR
    ) is not None  # fmt: skip


def enters(
    store: Store,
    who: Who,
    project: str,
    key: str,
    now_in: str,
    state: str,
    *,
    new: bool = False,
    history: bool = False,
    room: bool = True,
) -> None:
    """The one check for a ticket that enters `state`: an add (`new`), a move, a start or a claim (`now_in`
    is where it stands). `who`: whoever it is for; when Kairos moves it for a session, that session.

    - Only the owner moves a ticket into a state that is the owner's, and only the owner passes over one.
    - Nobody adds a ticket in a closed state, and a state with a limit takes no more than that, for a move
      or an add. A session Kairos started adds in the first state only.
    `history`: the ticket comes from an earlier board, and a person brings it in as it stood: no closed-state
    or limit rule for that import.
    `room`: off where the caller checks the limit itself, such as a start that says why not."""
    settings = projects.get(store, project)['settings']
    states = settings['states']
    ids = [s['id'] for s in states]
    target = states[ids.index(state)]
    if target.get('owner') and not (history and who.by_hand):
        who.only_owner(f'add a ticket in {state}' if new else f'move a ticket to {target["title"]}')
    if not new and not who.owner:
        lo, hi = sorted((ids.index(now_in), ids.index(state)))
        for passed in states[lo + 1 : hi]:
            if passed.get('owner'):
                raise Refused(
                    f'{key} may not pass {passed["title"]}: only the owner moves a ticket past it.', 403
                )
    session = who.session is not None
    imported = new and history and not session  # a person brings in an earlier board as it stood
    if new and not imported and target['column'] == 'closed':
        raise Refused(f'Nobody adds a ticket in {target["title"]}, which is closed.', 403)
    if new and session and state != ids[0] and not _is_lead(store, who):
        raise Refused(f'A session adds a ticket in {states[0]["title"]} only.', 403)
    if room and ((not new and target['column'] == 'active') or (new and not imported)):
        _room(store, project, settings, state, key)


def _next_key(store: Store, project: str, prefix: str) -> str:
    rows = store.all('SELECT key FROM tickets WHERE project = ?', project)
    numbers = [int(m[1]) for r in rows if (m := re.fullmatch(rf'{re.escape(prefix)}-(\d+)', r['key']))]
    return f'{prefix}-{max(numbers, default=0) + 1}'


def add(
    store: Store,
    who: Who,
    project: str,
    title: str,
    key: str = '',
    state: str = '',
    quiet: bool = False,
    history: bool = False,
    **fields: Any,
) -> Row:
    """`history`: it comes from an earlier board, so it may already stand where only the owner moves one.
    That counts for a session the owner opened by hand, not for one Kairos started."""
    who.may_add(project)
    history = history and (
        who.owner or who.by_hand
    )  # an earlier board: the owner's, or by hand, never a member's
    settings = projects.get(store, project)['settings']
    states = [s['id'] for s in settings['states']]
    state = state or states[0]
    if state not in states:
        raise Refused(f'{state} is not a state here. Choose from: {", ".join(states)}.')
    chosen = {k: v for k, v in fields.items() if k in EDITABLE and v is not None}
    _check_scheduled_adds(who, states[0], state, {**chosen, 'key': key})
    if chosen.get('assignee'):
        _check_hands_out(store, who, project, {'assignee': ''})
    with store.change():
        enters(store, who, project, key, '', state, new=True, history=history)
        key = key or _next_key(store, project, settings['prefix'] or 'T')
        if not _KEY.fullmatch(key):
            raise Refused('A ticket key looks like ABC-12.')
        if store.one('SELECT key FROM tickets WHERE project = ? AND key = ?', project, key):
            raise Refused(f'There already is a ticket {key}.', 409)
        chosen = _clean(store, project, {**chosen, 'title': title}, key)
        if who.scheduled:
            _check_run_has_room(store, who)
            _check_no_double(store, project, settings, title)
            chosen['found_by'] = who.session
        if not history and any(s['id'] == state and s['column'] == 'closed' for s in settings['states']):
            _check_landed(store, who, project, {'key': key, 'branch': '', **chosen})
        last = store.one('SELECT MAX(position) AS p FROM tickets WHERE project = ?', project)
        store.add(
            'tickets',
            project=project,
            key=key,
            state=state,
            position=((last or {})['p'] or 0) + 1,
            created=now(),
            updated=now(),
            **chosen,
        )
        store.index(project, 'ticket', key, f'{key} {title}', _text(chosen))
        if not quiet:
            type = chosen.get('type', 'story')
            # The state it was added in: where its time begins, as the moves of it are the time after.
            start = next(s['title'] for s in settings['states'] if s['id'] == state)
            note(store, project, key, 'new', f'New {type}: {title}', who, title=title, type=type, state=start)
    store.tell(project, 'tickets')
    return get(store, project, key)


def _text(ticket: Row) -> str:
    return f'{ticket.get("body", "")}\n{ticket.get("done_when", "")}'


def edit(
    store: Store,
    who: Who,
    project: str,
    key: str,
    version: int | None = None,
    quiet: bool = False,
    **fields: Any,
) -> Row:
    """`version`: the one the change was made on. Somebody else's change in between is never overwritten."""
    who.may_change(project)
    _own_ticket_only(store, who, project, key)
    with store.change():
        ticket = get(store, project, key)
        if version is not None and version != ticket['version']:
            raise Refused(f'{key} changed while you were editing it. Read it again first.', 409)
        chosen = {k: v for k, v in fields.items() if k in EDITABLE and v is not None and v != ticket[k]}
        if chosen:
            _clean(store, project, chosen, key)
            if 'assignee' in chosen:
                _check_hands_out(store, who, project, ticket)
            if 'branch' in chosen and _works_on_one(store, who):
                raise Refused('A session stays on the branch it was given.', 403)
            if not chosen.get('branch', 'kept') and not _is_somebody(who):
                raise Refused('Only people take the branch of a ticket away: it says where its work is.', 403)
            store.set(
                'tickets',
                {'project': project, 'key': key},
                **chosen,
                version=ticket['version'] + 1,
                updated=now(),
            )
            after = get(store, project, key)
            store.index(project, 'ticket', key, f'{key} {after["title"]}', _text(after))
            if not quiet:
                _note_edit(store, who, project, key, chosen, ticket)
            store.tell(project, 'tickets')
    return get(store, project, key)


def _note_edit(store: Store, who: Who, project: str, key: str, chosen: Row, ticket: Row) -> None:
    """`ticket`: as it was before the change. An assignee, a branch and blocked-by keep what they were and
    what they are now, in the words and in the names, so the change is seen afterwards."""
    if 'assignee' in chosen:
        settings = projects.get(store, project)['settings']
        to = crew.holder(store, settings, chosen['assignee'])['name'] if chosen['assignee'] else 'nobody'
        was = crew.holder(store, settings, ticket['assignee'])['name'] if ticket['assignee'] else 'nobody'
        note(
            store, project, key, 'assign', f'Given to {to}. It was given to {was}.', who,
            **{'for': to, 'from': was},
        )  # fmt: skip
    if others := [name.replace('_', ' ') for name in chosen if name != 'assignee']:
        says = [f'Changed {", ".join(others)}']
        names: dict[str, str] = {}
        if 'branch' in chosen:
            says.append(f'The branch was {ticket["branch"] or "none"} and is {chosen["branch"] or "none"}')
            names |= {'branch_from': ticket['branch'], 'branch_to': chosen['branch']}
        if 'blocked_by' in chosen:
            was_, now_ = ', '.join(ticket['blocked_by']), ', '.join(chosen['blocked_by'])
            says.append(f'It was blocked by {was_ or "nothing"} and is blocked by {now_ or "nothing"}')
            names |= {'blocked_by_from': was_, 'blocked_by_to': now_}
        note(store, project, key, 'edit', '. '.join(says), who, **names)


def _works_on_one(store: Store, who: Who) -> Row | None:
    """The session asking, unless it is the orchestrator, which hands out the work of the whole project."""
    if who.session is None:
        return None
    return store.one(
        'SELECT ticket, role FROM sessions WHERE id = ? AND role != ?',
        who.session,
        crew.ORCHESTRATOR,
    )


def _own_ticket_only(store: Store, who: Who, project: str, key: str) -> None:
    """A worker moves its own ticket. Only the orchestrator and people move others."""
    session = _works_on_one(store, who)
    if session and session['ticket'] not in (None, key):
        raise Refused(
            f'This session works on {session["ticket"]}. Report what you found as a new ticket.', 403
        )


def _check_scheduled_adds(who: Who, first: str, state: str, chosen: Row) -> None:
    """A session on a schedule adds what it found, at the start of the board, and hands out nothing."""
    if not who.scheduled:
        return
    if chosen.get('type') not in ('finding', 'bug') or state != first:
        raise Refused(
            f'A session on a schedule adds tickets of the type finding or bug only, in {first}.', 403
        )
    if given := [name for name in ('key', 'assignee', 'branch', 'blocked_by') if chosen.get(name)]:
        raise Refused(f'A session on a schedule does not say {given[0]} of what it found.', 403)


def _check_run_has_room(store: Store, who: Who) -> None:
    """One session on a schedule adds as many findings as its line says, and no more: the board is read by
    people."""
    one = store.one('SELECT most FROM sessions WHERE id = ?', who.session)
    most = one['most'].get('findings') if one else None
    added = store.one('SELECT COUNT(*) AS n FROM tickets WHERE found_by = ?', who.session)['n']
    if most and added >= most:
        raise Refused(
            f'This session added {projects.counted(added, "finding")}, the most for one session of its line.'
            ' What else you know goes in a `comment` on a ticket that is open, or waits for the next time.',
            409,
        )


def _check_no_double(store: Store, project: str, settings: Row, title: str) -> None:
    """The same words in the title of a ticket that is open, or that was given up: the owner does not want
    that one again each week. One that is done and found again is news."""
    words = sorted(re.findall(r'\w+', title.lower()))
    for old in findable(store, project, settings):
        if sorted(re.findall(r'\w+', old['title'].lower())) == words:
            how = 'is open' if old['open'] else 'was given up'
            raise Refused(
                f'{old["key"]} says the same and {how}, so this is no new finding. Is there something new'
                f' about it, comment on {old["key"]}. Is it something else, say in the title what differs.',
                409,
            )


def findable(store: Store, project: str, settings: Row) -> list[Row]:
    """The tickets that say what is known already, the newest first: all but those that are done."""
    passed = passed_state(settings)
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    rows = store.all(
        'SELECT key, title, type, state FROM tickets WHERE project = ? AND state != ? ORDER BY created DESC',
        project,
        passed,
    )
    return [{**row, 'open': row['state'] not in closed} for row in rows]


def _room(store: Store, project: str, settings: Row, state: str, key: str) -> None:
    if full := state_full(store, project, settings, state, key):
        raise Refused(full, 409)


def state_full(store: Store, project: str, settings: Row, state: str, key: str = '') -> str:
    """Why no more tickets go into this state; nothing when there is room. `key`: one that is not counted."""
    most = settings['at_most'].get(state)
    if most is None:
        return ''
    here = store.all(
        'SELECT key FROM tickets WHERE project = ? AND state = ? AND key != ?', project, state, key
    )
    if len(here) < most:
        return ''
    title = next(s['title'] for s in settings['states'] if s['id'] == state)
    if not here:
        return f'{title} takes no tickets: its limit in the project settings is {most}.'
    now_in = ', '.join(row['key'] for row in here)
    return f'{title} is full: at most {most}, now {now_in}. One of them has to move on first.'


def move(
    store: Store, who: Who, project: str, key: str, state: str, why: str = '', asked: Who | None = None
) -> Row:
    """`asked`: who wants this, when Kairos moves it for them."""
    who.may_change(project)
    _own_ticket_only(store, who, project, key)
    with store.change():
        ticket = get(store, project, key)
        settings = projects.get(store, project)['settings']
        target = next((s for s in settings['states'] if s['id'] == state), None)
        if target is None:
            raise Refused(
                f'{state} is not a state here. Choose from: {", ".join(s["id"] for s in settings["states"])}.'
            )
        if ticket['state'] == state:
            return ticket
        enters(store, asked or who, project, key, ticket['state'], state)
        if target['column'] == 'active' and (waits := open_blockers(store, project, ticket)):
            raise Refused(f'{key} waits for {", ".join(waits)}.', 409)
        if target['column'] == 'closed':
            _check_closes(store, who, project, ticket, state, why)
        actor = asked or who
        reviewed = _reviewed(settings, target)
        if reviewed and not (_is_somebody(actor) or _is_lead(store, actor)):
            _check_seen_since(store, project, ticket, target)
        sent = _sent_back(store, actor, project, settings, ticket, target, why)
        _stand(store, project, settings, ticket, target, sent_back=sent or ({} if reviewed else None))
        text = f'{target["title"]}{": " + why if why else ""}'
        note(store, project, key, 'move', text, asked or who, why, state=target['title'])
    store.tell(project, 'tickets')
    return get(store, project, key)


def _stand(
    store: Store, project: str, settings: Row, ticket: Row, target: Row, sent_back: Row | None = None
) -> None:
    """The ticket stands in the state `target` from here on. Closed, or moved back to the backlog, its
    session no longer has it. `sent_back`: what a review sent it back with, when a move says so; None keeps
    what it had, and a closed ticket has none."""
    key = ticket['key']
    stays = target['column'] == 'active' or _is_away(store, ticket['session'])
    session = ticket['session'] if stays else None
    if session is None:  # a session somebody opened by hand no longer shows it as its own
        _put_down(store, project, key)
    closed = target['column'] == 'closed'
    store.set(
        'tickets',
        {'project': project, 'key': key},
        state=target['id'],
        session=session,
        assignee=_still_for(settings, ticket),
        unproven={} if closed else ticket['unproven'],
        sent_back=({} if closed else ticket['sent_back']) if sent_back is None else sent_back,
        version=ticket['version'] + 1,
        updated=now(),
    )


def _reviewed(settings: Row, target: Row) -> bool:
    """A state a reviewer works on: an active one whose worker is not a builder. Built, here."""
    role = settings['workers'].get(target['id'])
    return target['column'] == 'active' and bool(role) and role not in builder_roles(settings)


def _sent_back(
    store: Store, actor: Who, project: str, settings: Row, ticket: Row, target: Row, why: str
) -> Row | None:
    """The review that sends the ticket back: the reviewer's session moves it from its state to an earlier
    active one. Kept with it: the commits the machines see of its branch now, and what the review asked, which
    is the last comment this reviewer's session wrote, or else the words of the move. Other people's comments
    are not its review."""
    if not actor.session or target['column'] != 'active':
        return None
    role = settings['workers'].get(ticket['state'])
    seat = store.one('SELECT role, started FROM sessions WHERE id = ?', actor.session)
    if not role or role in builder_roles(settings) or seat is None or seat['role'] != role:
        return None
    ids = [s['id'] for s in settings['states']]
    if ids.index(target['id']) >= ids.index(ticket['state']):
        return None
    said = store.one(
        "SELECT text FROM activity WHERE project = ? AND ticket = ? AND kind = 'comment'"
        ' AND by = ? AND speaker = ? AND at >= ? ORDER BY id DESC LIMIT 1',
        project,
        ticket['key'],
        actor.name,
        actor.kind,
        seat['started'] or 0,
    )
    review = (said['text'] if said else '') or why.strip() or 'Sent back, with no words.'
    commits = set().union(*(one['commits'] for one in landed.reports(store, project, ticket['branch'])))
    return {'commits': sorted(commits), 'review': review[:REVIEW]}


def _check_seen_since(store: Store, project: str, ticket: Row, target: Row) -> None:
    """A ticket a review sent back goes on only once a machine sees a commit of its branch that was not there
    at that review. A machine that has not reported lately may have one: then nothing is said yes, and the
    answer is to wait. A ticket that no review sent back, or whose project has no repository, is not held."""
    record = ticket['sent_back']
    if not record or not ticket['branch'] or not projects.get(store, project)['repo']:
        return
    key, branch = ticket['key'], ticket['branch']
    reports = landed.reports(store, project, branch)
    lately = [one for one in reports if now() - one['seen'] < LATELY]
    if any(one['commits'] - set(record['commits']) for one in lately):
        return
    if not lately or len(lately) < len(reports):
        raise Refused(
            f'{key} was sent back, and no machine has reported {branch} lately, so it cannot be seen yet'
            ' whether there is a commit since the review. Please wait and try again.',
            409,
        )
    raise Refused(
        f'{key} was sent back, and {branch} has no commit since the review, as the machines see it. The'
        f' review asked: {record["review"]} Repair that, commit it on {branch}, and then move the ticket to'
        f' {target["title"]}.',
        409,
    )


def _is_somebody(who: Who) -> bool:
    """The owner or somebody they invited. A session opened by hand is not: a model asks there too."""
    return who.owner or who.invited


def _check_closes(store: Store, who: Who, project: str, ticket: Row, state: str, why: str) -> None:
    """A session closes a ticket only when it says how that was proven, and the work is on the main branch.
    What is given up needs no such sentence."""
    passes = state == passed_state(projects.get(store, project)['settings'])
    if passes and not why.strip() and not _is_somebody(who):
        raise Refused(f'Say in one sentence how {ticket["key"]} was proven.')
    _check_landed(store, who, project, ticket)


def _check_landed(store: Store, who: Who, project: str, ticket: Row) -> None:
    if not _is_somebody(who) and (differs := landed.differences(store, project, ticket)):
        raise Unproven(ticket['key'], ' '.join(differs))


def _is_away(store: Store, session: str | None) -> bool:
    """Its work may go on outside its machine. Until that is known to be over, it keeps its ticket."""
    return store.one('SELECT 1 FROM sessions WHERE id = ? AND away = 1', session) is not None


def _put_down(store: Store, project: str, key: str, but: str = '') -> None:
    """Sessions opened by hand no longer have this ticket. That they had it is kept."""
    for one in store.all(
        'SELECT id, earlier, machine, told_at FROM sessions'
        ' WHERE project = ? AND ticket = ? AND ours = 0 AND id != ?',
        project,
        key,
        but,
    ):
        earlier = list(dict.fromkeys([*one['earlier'], f'{project}/{key}']))
        store.set('sessions', {'id': one['id']}, ticket=None, earlier=earlier)
        # No machine sees it and it tells nothing itself, so without a ticket nothing is known of it.
        if not one['machine'] and not one['told_at']:
            store.set('sessions', {'id': one['id']}, state='ended', updated=now())


def _still_for(settings: Row, ticket: Row) -> str:
    """An agent's part is over when the work moves on: where it goes then says who is next. A person keeps
    it, and so does an agent that was given what has not begun yet."""
    begun = any(s['id'] == ticket['state'] and s['column'] != 'backlog' for s in settings['states'])
    return '' if begun and not crew.is_person(ticket['assignee']) else ticket['assignee']


def passed_state(settings: Row) -> str:
    """The state of work that is done: the first closed one. Any later one is for what was given up."""
    return next(s['id'] for s in settings['states'] if s['column'] == 'closed')


NO_GATES = 'Kairos has no gates any more.'


def end_gates(store: Store) -> int:
    """An earlier version had gates: tickets of the type `gate` over other tickets, which closed only with
    their gate after a test of what landed. Done means reviewed and on the main branch, so each ticket
    under an open gate that waited there closes, and each gate is closed and becomes a task over nothing.
    Done when the hub starts, after `end_gates` in floor/orchestrator.py ended the sessions. It says how many
    gates it ended. A fault with one gate leaves the others alone."""
    ended = 0
    for row in store.all("SELECT project, key FROM tickets WHERE type = 'gate' ORDER BY project, key"):
        try:
            with store.change():
                _end_gate(store, row['project'], row['key'])
            ended += 1
        except Exception as problem:
            print(f'kairos: the gate {row["key"]} of {row["project"]} was not ended: {problem!r}', flush=True)
    return ended


LEFT_STATES = ('landed',)  # what an earlier version kept for its gates: the state On main
LEFT_AGENTS = ('tester', 'lander')  # and the agents QA and Lander, who worked on them


def end_left_behind(store: Store) -> int:
    """An earlier version had gates, with the state On main and the agents QA and Lander. Nothing uses
    them any more, and the page cannot take them out, so the hub does, once, when it starts, after
    `end_gates`. The state goes if no ticket stands in it and no worker is on it. An agent goes if no
    state, schedule line or ticket names it. Says how many projects it changed; a second start changes
    nothing."""
    changed = 0
    for row in store.all('SELECT id, settings FROM projects ORDER BY id'):
        settings, said = _without_left_behind(store, row['id'], row['settings'])
        if said:
            with store.change():
                store.set('projects', {'id': row['id']}, settings=settings)
                for text in said:
                    note(store, row['id'], None, 'project', text, KAIROS)
            store.tell('', 'projects')
            changed += 1
    return changed


def _without_left_behind(store: Store, project: str, kept: Row) -> tuple[Row, list[str]]:
    settings = dict(kept)
    said: list[str] = []
    workers = settings.get('workers', {})
    holds = {
        row['state'] for row in store.all('SELECT DISTINCT state FROM tickets WHERE project = ?', project)
    }
    states = settings.get('states', [])
    gone = [
        s
        for s in states
        if isinstance(s, dict) and s.get('id') in LEFT_STATES and s['id'] not in holds | set(workers)
    ]
    if gone and not _keeps_every_column([s for s in states if s not in gone]):
        gone = []
    if gone:
        ids = {s['id'] for s in gone}
        settings['states'] = [s for s in states if s not in gone]
        settings['at_most'] = {k: v for k, v in settings.get('at_most', {}).items() if k not in ids}
        for s in gone:
            title = s.get('title', s['id'])
            said.append(f'The state {title} is taken out: no ticket stands in it and no worker is on it.')
    named = {*workers.values()}
    named |= {row['role'] for row in store.all('SELECT role FROM schedule WHERE project = ?', project)}
    named |= {row['assignee'] for row in store.all('SELECT assignee FROM tickets WHERE project = ?', project)}
    agents = settings.get('agents', [])
    gone_agents = [
        a for a in agents if isinstance(a, dict) and a.get('id') in LEFT_AGENTS and a['id'] not in named
    ]
    if gone_agents:
        settings['agents'] = [a for a in agents if a not in gone_agents]
        for a in gone_agents:
            name = a.get('name', a['id'])
            said.append(f'The agent {name} is taken out: no state, schedule line or ticket names it.')
    return settings, said


def _keeps_every_column(states: list[Row]) -> bool:
    try:
        projects.check_states(states)
    except Refused:
        return False
    return True


def _end_gate(store: Store, project: str, key: str) -> None:
    gate = get(store, project, key)
    settings = projects.get(store, project)['settings']
    column = {s['id']: s['column'] for s in settings['states']}
    closed = [s for s in settings['states'] if s['column'] == 'closed']
    if column.get(gate['state']) != 'closed':
        for under in gate['covers']:
            _close_reviewed(store, project, settings, under)
        target = closed[0 if column.get(gate['state']) == 'active' else -1]
        _stand(store, project, settings, gate, target)
        note(store, project, key, 'move', f'{target["title"]}: {NO_GATES}', KAIROS, state=target['title'])
    store.set('tickets', {'project': project, 'key': key}, type='task', covers=[])
    store.tell(project, 'tickets')


def _close_reviewed(store: Store, project: str, settings: Row, key: str) -> None:
    """A ticket that stood under a gate is done when it waited where no role works on it and its work is on
    the main branch. One that is not there stays, and so does one in or before a state of the owner's."""
    ticket = store.one('SELECT * FROM tickets WHERE project = ? AND key = ?', project, key)
    states = settings['states']
    ids = [s['id'] for s in states]
    if ticket is None or ticket['state'] not in ids:
        return
    here, passed = ids.index(ticket['state']), ids.index(passed_state(settings))
    if states[here]['column'] != 'active' or settings['workers'].get(ticket['state']):
        return
    if any(s.get('owner') for s in states[here : passed + 1]):
        return
    if landed.differences(store, project, ticket):
        return
    _stand(store, project, settings, ticket, states[passed])
    text = f'{states[passed]["title"]}: reviewed and on the main branch. {NO_GATES}'
    note(store, project, key, 'move', text, KAIROS, state=states[passed]['title'])


def claim(store: Store, who: Who, project: str, key: str, session: str, asked: Who | None = None) -> Row:
    """One step, so two sessions never get the same ticket. `asked`: who wants this session to have it, when
    Kairos takes the ticket for it."""
    who.may_change(project)
    _own_ticket_only(store, who, project, key)
    with store.change():
        ticket = get(store, project, key)
        if ticket['session'] not in (None, session):
            raise Refused(f'{key} is taken by the session {ticket["session"][:8]}.', 409)
        check_for_a_person(store, asked or who, project, ticket, session)
        settings = projects.get(store, project)['settings']
        theirs = store.one('SELECT * FROM sessions WHERE id = ?', session)
        _check_can_have_one(who, project, theirs)
        if theirs and theirs['ours'] and theirs['ticket'] not in (None, key):
            raise Refused(
                f'{theirs["ticket"]} is the ticket this session was started on, and it keeps it.', 409
            )
        if who.session is None and who.bound:
            _check_theirs(store, who, session, theirs)
        left = [] if theirs and theirs['ours'] else _held(store, session, project, key)
        if any(not who.sees(one['project']) for one in left):
            raise Refused('That session works on another project.', 403)
        column = {s['id']: s['column'] for s in settings['states']}
        if column[ticket['state']] == 'closed':
            raise Refused(f'{key} is closed.', 409)
        if column[ticket['state']] == 'backlog':
            first = next(s['id'] for s in settings['states'] if s['column'] == 'active')
            move(store, who, project, key, first, asked=asked)
        store.set('tickets', {'project': project, 'key': key}, session=session, updated=now())
        for one in left:  # it went on to this one, so somebody else can take what it had
            release(store, one['project'], one['key'], session)
        _put_down(store, project, key, but=session)
        before = store.one('SELECT project, ticket FROM sessions WHERE id = ? AND ours = 0', session)
        if before and before['ticket'] and (before['project'], before['ticket']) != (project, key):
            _put_down(store, before['project'], before['ticket'])
        if not (theirs and theirs['ours']):
            _by_hand(store, who, project, session, theirs)
        clock.around(
            store,
            'id = ?',
            (session,),
            lambda: store.run(
                'UPDATE sessions SET ticket = ?, project = ? WHERE id = ?', key, project, session
            ),
        )
    store.tell(project, 'tickets')
    store.tell(project, 'sessions')
    return get(store, project, key)


def _check_can_have_one(who: Who, project: str, theirs: Row | None) -> None:
    if theirs is None:
        return
    if theirs['schedule'] is not None:
        raise Refused('A session on a schedule takes no ticket.', 409)
    if theirs['lead_of'] is not None:
        raise Refused('The orchestrator works for the whole project, and takes no ticket.', 409)
    # One opened by hand may work on another project than its folder's, with a key that reaches both.
    if theirs['project'] not in (None, project) and (theirs['ours'] or not who.sees(theirs['project'])):
        raise Refused('That session works on another project.', 403)


def _check_theirs(store: Store, who: Who, session: str, known: Row | None) -> None:
    """A key of somebody invited takes tickets for their own sessions. One that has or had a ticket, and of
    which is not kept whose it is, is the owner's."""
    person = known['person'] if known else None
    if person is None and (
        (known and (known['ours'] or known['ticket'] or known['earlier']))
        or store.one('SELECT 1 FROM tickets WHERE session = ?', session)
    ):
        person = ''
    if person is not None and person not in who.people:
        raise Refused('That session is of somebody else.', 403)


def _by_hand(store: Store, who: Who, project: str, session: str, known: Row | None) -> None:
    """Keeps whose session this is: the key says so. On a computer of a member no machine of the factory may
    see it, so it is known from here, and is at work as long as it has a ticket."""
    person = who.people[0] if who.people else ''
    if known:
        store.set('sessions', {'id': session}, person=person)
        if not known['machine']:
            store.set('sessions', {'id': session}, state='working', updated=now())
    elif person:
        store.add(
            'sessions', id=session, project=project, machine='', name=who.name, state='working',
            person=person, started=now(), updated=now(),
        )  # fmt: skip


def _held(store: Store, session: str, project: str, but: str) -> list[Row]:
    """The other tickets this session has, also when no machine told about the session yet."""
    return store.all(
        'SELECT project, key FROM tickets WHERE session = ? AND NOT (project = ? AND key = ?)',
        session,
        project,
        but,
    )


def release(store: Store, project: str, key: str, session: str) -> None:
    """The session is over or went on. The ticket keeps its state; somebody else can take it."""
    if store.run(
        'UPDATE tickets SET session = NULL WHERE project = ? AND key = ? AND session = ?',
        project,
        key,
        session,
    ):
        store.tell(project, 'tickets')


def place(store: Store, who: Who, project: str, key: str, before: str | None) -> None:
    """Puts a ticket just above another, or last."""
    who.may_change(project)
    get(store, project, key)
    if before:
        here = get(store, project, before)['position']
        above = store.one(
            'SELECT MAX(position) AS p FROM tickets WHERE project = ? AND position < ? AND key != ?',
            project,
            here,
            key,
        )
        spot = (here + ((above or {})['p'] or here - 1)) / 2
    else:
        last = store.one('SELECT MAX(position) AS p FROM tickets WHERE project = ?', project)
        spot = ((last or {})['p'] or 0) + 1
    store.set('tickets', {'project': project, 'key': key}, position=spot)
    store.tell(project, 'tickets')


def comment(store: Store, who: Who, project: str, key: str, text: str) -> None:
    who.may_comment(project)
    get(store, project, key)
    if not text.strip():
        raise Refused('A comment needs words.')
    note(store, project, key, 'comment', text.strip(), who, text.strip())
    store.tell(project, 'tickets')
