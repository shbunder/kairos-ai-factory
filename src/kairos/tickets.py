"""Tickets: what must be done, where it stands, and who has it."""

import re
from dataclasses import dataclass
from typing import Any

from kairos import clock, crew, landed, projects
from kairos.errors import Refused, missing
from kairos.given import Shape
from kairos.store import Row, Store, now
from kairos.who import KAIROS, Who

TYPES = ('story', 'bug', 'finding', 'task', 'gate')
EDITABLE: Shape = {
    'title': str, 'body': str, 'done_when': str, 'type': str, 'milestone': str, 'area': str, 'priority': int,
    'blocked_by': [str], 'branch': str, 'covers': [str], 'assignee': str,
}  # fmt: skip
# What a request may say about a ticket. `add` and `edit` have switches beside these, for Kairos itself.
NEW: Shape = {'key': str, 'state': str, **EDITABLE}
CHANGE: Shape = {'version': int, **EDITABLE}
_KEY = re.compile(r'[A-Za-z][A-Za-z0-9]*(-[A-Za-z0-9]+)+')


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
    ticket['at_ceiling'] = at_ceiling(store, project).get(key, 0)
    ticket['no_gate'] = key in without_gate(store, project)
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
        ' covers, assignee, unproven, position, version,'
        ' updated FROM tickets WHERE project = ?'
        ' ORDER BY position, key',
        project,
    )
    under, full = gates(store, project), at_ceiling(store, project)
    loose = set(without_gate(store, project))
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
            'gate': under.get(row['key'], ''),
            'no_gate': row['key'] in loose,
            'at_ceiling': full.get(row['key'], 0),
            'has': crew.has(store, settings, row, live.get(row['session'])),
        }
        for row in rows
    ]


def at_ceiling(store: Store, project: str) -> dict[str, int]:
    """The open tickets that had as many sessions as the project allows on one, and how many that was."""
    most = projects.get(store, project)['settings']['sessions_per_ticket']
    rows = store.all(
        'SELECT ticket, COUNT(*) AS n FROM sessions WHERE project = ? AND ours = 1 AND ticket IS NOT NULL'
        ' GROUP BY ticket HAVING n >= ?',
        project,
        most,
    )
    closed = closed_keys(store, project)
    return {row['ticket']: row['n'] for row in rows if row['ticket'] not in closed}


def gates(store: Store, project: str) -> dict[str, str]:
    """For each ticket under a gate that is still open: that gate."""
    closed = closed_keys(store, project)
    rows = store.all("SELECT key, covers FROM tickets WHERE project = ? AND type = 'gate'", project)
    return {key: row['key'] for row in rows if row['key'] not in closed for key in row['covers']}


def without_gate(store: Store, project: str) -> list[str]:
    """The tickets that stand on `landed` with no open gate over them. A gate tests what is under it, so a
    ticket with none is never tested and never reaches done. This is only for a project that uses gates: the
    hub takes that to be so when one of its tickets is a gate. A gate, and a ticket that is done or dropped,
    is never in it."""
    if not store.one("SELECT 1 FROM tickets WHERE project = ? AND type = 'gate'", project):
        return []
    if not any(s['id'] == 'landed' for s in projects.get(store, project)['settings']['states']):
        return []
    under = gates(store, project)
    rows = store.all(
        "SELECT key FROM tickets WHERE project = ? AND state = 'landed' AND type != 'gate'"
        ' ORDER BY position, key',
        project,
    )
    return [row['key'] for row in rows if row['key'] not in under]


def behind(here: Stands, gate: Row, state: str = '') -> list[str]:
    """The tickets under a gate that have not come as far as the gate stands, or as `state`. A closed
    ticket is through, and one that is not there, or stands in no known state, came nowhere.
    A gate closes when all of them reached the last state before closing."""
    if not gate.get('covers'):
        return []
    states = here.settings['states']
    last = max(i for i, s in enumerate(states) if s['column'] != 'closed')
    far = {s['id']: len(states) if s['column'] == 'closed' else i for i, s in enumerate(states)}
    wanted = min(far.get(state or gate['state'], last), last)
    return [key for key in gate.get('covers') or [] if far.get(here.state.get(key, ''), -1) < wanted]


def closed_keys(store: Store, project: str) -> set[str]:
    return stands(store, project).closed()


def open_blockers(
    store: Store, project: str, ticket: Row, state: str = '', here: Stands | None = None
) -> list[str]:
    """What it waits for: the tickets that block it, and for a gate the ones that are not as far yet. The one
    place that says so: the board, starting a session and taking a ticket all ask here.

    A ticket that blocks is out of the way when it is closed."""
    if not (ticket['blocked_by'] or ticket['covers']):
        return []
    here = here or stands(store, project)
    free = here.closed()
    waits = [key for key in ticket['blocked_by'] if key not in free]
    return waits + [key for key in behind(here, ticket, state) if key not in waits]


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
    is where it stands), and a gate that passes on to what is under it. `who`: whoever it is for; when Kairos
    moves it for a session, that session.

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


def _may_group(store: Store, who: Who, what: str) -> None:
    """A gate, and what a gate covers, is set by the orchestrator and by people. A session Kairos started
    sets neither: it would make its own ticket a gate and take the others with it."""
    if who.session is not None and not _is_lead(store, who):
        raise Refused(f'Only the orchestrator and people {what}.', 403)


def _check_covers(store: Store, project: str, key: str, type: str, covers: list[str]) -> None:
    if covers and type != 'gate':
        raise Refused('Only a gate covers other tickets.')
    under = gates(store, project)
    for one in covers:
        if one == key or get(store, project, one)['type'] == 'gate':
            raise Refused('A gate covers tickets that are not gates.')
        if under.get(one, key) != key:
            raise Refused(f'{one} is already under the gate {under[one]}.', 409)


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
    under: str = '',
    **fields: Any,
) -> Row:
    """`history`: it comes from an earlier board, so it may already stand where only the owner moves one.
    That counts for a session the owner opened by hand, not for one Kairos started.
    `under`: an open gate it is added under, such as a finding from a test. Any session may do that."""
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
    if chosen.get('type') == 'gate' or chosen.get('covers'):
        _may_group(store, who, 'make a ticket a gate, or say what a gate covers')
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
        _check_covers(store, project, key, chosen.get('type', 'story'), chosen.get('covers') or [])
        if not history and any(s['id'] == state and s['column'] == 'closed' for s in settings['states']):
            bare = {'key': key, 'branch': '', 'type': 'story', 'covers': []}
            _check_landed(store, who, project, {**bare, **chosen}, state)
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
        if under:
            _cover(store, who, project, under, key)
        if not quiet:
            type = chosen.get('type', 'story')
            note(store, project, key, 'new', f'New {type}: {title}', who, title=title, type=type)
    store.tell(project, 'tickets')
    return get(store, project, key)


def _cover(store: Store, who: Who, project: str, gate: str, key: str) -> None:
    """Puts `key` under the open gate `gate`, as a test does: only the gate's list of what it covers grows."""
    over = get(store, project, gate)
    if over['type'] != 'gate' or gate in closed_keys(store, project):
        raise Refused(f'{gate} is not an open gate.', 409)
    covers = [*over['covers'], key]
    _check_covers(store, project, gate, 'gate', covers)
    store.set(
        'tickets',
        {'project': project, 'key': gate},
        covers=covers,
        version=over['version'] + 1,
        updated=now(),
    )
    note(store, project, gate, 'edit', 'Changed covers', who)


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
            after = {**ticket, **chosen}
            if 'covers' in chosen or ('type' in chosen and 'gate' in (ticket['type'], chosen['type'])):
                _may_group(store, who, 'make a ticket a gate, or say what a gate covers')
            _check_covers(store, project, key, after['type'], after['covers'])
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
                _note_edit(store, who, project, key, chosen, ticket['branch'])
            store.tell(project, 'tickets')
    return get(store, project, key)


def _note_edit(store: Store, who: Who, project: str, key: str, chosen: Row, branch: str) -> None:
    """`branch`: the one it had. Which work a ticket stands for is to be seen afterwards."""
    if 'assignee' in chosen:
        settings = projects.get(store, project)['settings']
        given = chosen['assignee']
        to = crew.holder(store, settings, given)['name'] if given else 'nobody'
        note(store, project, key, 'assign', f'Given to {to}', who, **{'for': to})
    if others := [name.replace('_', ' ') for name in chosen if name != 'assignee']:
        to = (
            f'. The branch was {branch or "none"} and is {chosen["branch"] or "none"}'
            if 'branch' in chosen
            else ''
        )
        note(store, project, key, 'edit', f'Changed {", ".join(others)}{to}', who)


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
        own = store.one(
            'SELECT covers FROM tickets WHERE project = ? AND key = ?', project, session['ticket']
        )
        if own and key in own['covers']:
            return  # whoever works on a gate lands and moves what is under it
        raise Refused(
            f'This session works on {session["ticket"]}. Report what you found as a new ticket.', 403
        )


def _check_scheduled_adds(who: Who, first: str, state: str, chosen: Row) -> None:
    """A session on a schedule adds what it found, at the start of the board, and hands out nothing."""
    if not who.scheduled:
        return
    if chosen.get('type') != 'finding' or state != first:
        raise Refused(f'A session on a schedule adds tickets of the type finding only, in {first}.', 403)
    if given := [name for name in ('key', 'assignee', 'branch', 'covers', 'blocked_by') if chosen.get(name)]:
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
        if target['column'] == 'active' or (target['column'] == 'closed' and ticket['type'] == 'gate'):
            given_up = target['column'] == 'closed' and state != passed_state(settings)
            if (waits := open_blockers(store, project, ticket, state)) and not given_up:
                raise Refused(f'{key} waits for {", ".join(waits)}.', 409)
        if target['column'] == 'closed':
            _check_closes(store, who, project, ticket, state, why)
        stays = target['column'] == 'active' or _is_away(store, ticket['session'])
        session = ticket['session'] if stays else None
        if session is None:  # a session somebody opened by hand no longer shows it as its own
            _put_down(store, project, key)
        store.set(
            'tickets',
            {'project': project, 'key': key},
            state=state,
            session=session,
            assignee=_still_for(settings, ticket),
            unproven={} if target['column'] == 'closed' else ticket['unproven'],
            version=ticket['version'] + 1,
            updated=now(),
        )
        text = f'{target["title"]}{": " + why if why else ""}'
        note(store, project, key, 'move', text, asked or who, why, state=target['title'])
        if ticket['type'] == 'gate' and state == passed_state(settings):
            _pass(store, asked or who, project, ticket, target)
    store.tell(project, 'tickets')
    return get(store, project, key)


def _is_somebody(who: Who) -> bool:
    """The owner or somebody they invited. A session opened by hand is not: a model asks there too."""
    return who.owner or who.invited


def _check_closes(store: Store, who: Who, project: str, ticket: Row, state: str, why: str) -> None:
    """A session closes a ticket only when it says how that was proven, and the work is on the main branch.
    What is given up needs no such sentence."""
    if not who.owner and (gate := gates(store, project).get(ticket['key'])):
        raise Refused(f'{ticket["key"]} is under the gate {gate} and closes with it.', 409)
    passes = state == passed_state(projects.get(store, project)['settings'])
    if passes and not why.strip() and ticket['key'] in without_gate(store, project):
        raise Refused(
            f'{ticket["key"]} is on main under no gate, so no tester will prove it. Say in one sentence'
            ' why it is done, or put it under a gate first.'
        )
    if passes and not why.strip() and not _is_somebody(who):
        raise Refused(f'Say in one sentence how {ticket["key"]} was proven.')
    _check_landed(store, who, project, ticket, state)


def _check_landed(store: Store, who: Who, project: str, ticket: Row, state: str) -> None:
    if not _is_somebody(who) and (differs := differences(store, project, ticket, state)):
        raise Unproven(ticket['key'], ' '.join(differs))


def differences(store: Store, project: str, ticket: Row, state: str) -> list[str]:
    """What keeps a session from closing this ticket as `state`. With a gate that passes, also what is under
    it and still open."""
    out = landed.differences(store, project, ticket)
    if ticket['type'] == 'gate' and state == passed_state(projects.get(store, project)['settings']):
        closed = closed_keys(store, project)
        for key in ticket['covers']:
            if key not in closed:
                under = landed.differences(store, project, get(store, project, key))
                out += [f'{key}: {text}' for text in under]
    return out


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


def _pass(store: Store, who: Who, project: str, gate: Row, target: Row) -> None:
    """A gate that passes takes everything under it along. `who`: whoever moved the gate."""
    closed = closed_keys(store, project)
    owned = {s['id'] for s in projects.get(store, project)['settings']['states'] if s.get('owner')}
    for key in gate['covers']:
        if key not in closed:
            where = {'project': project, 'key': key}
            store.run('UPDATE tickets SET version = version + 1 WHERE project = ? AND key = ?', project, key)
            under = get(store, project, key)
            if (
                under['state'] in owned and not who.owner
            ):  # a ticket in the owner's state, only the owner moves
                raise Refused(f"{gate['key']} may not pass on: {key} is in a state of the owner's.", 403)
            enters(store, who, project, key, under['state'], target['id'])
            one = under['session']
            session = one if _is_away(store, one) else None
            if session is None:
                _put_down(store, project, key)
            store.set('tickets', where, state=target['id'], session=session, unproven={}, updated=now())
            text = f'{target["title"]}: its gate {gate["key"]} passed'
            note(store, project, key, 'move', text, KAIROS, state=target['title'], gate=gate['key'])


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
