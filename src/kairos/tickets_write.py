"""Writing tickets: adding and editing them, placing them, and commenting on them."""

import re
from typing import Any

from kairos import crew, holds, projects, tickets_group
from kairos.errors import Refused
from kairos.store import Row, Store, now
from kairos.tickets import (
    _KEY,
    EDITABLE,
    _clean,
    _is_somebody,
    _next_key,
    _own_ticket_only,
    _text,
    _works_on_one,
    enters,
    findable,
    get,
    note,
)
from kairos.tickets_move import _check_landed, _check_says_where
from kairos.who import Who


def _check_hands_out(store: Store, who: Who, project: str, ticket: Row, to: str) -> None:
    """Who gives a ticket to somebody: people, and the orchestrator as long as no person has it. The
    orchestrator takes the owner's name off again where a session put it there for a question that is answered
    now (`holds.may_take_off`). It puts no person's name on a ticket that an open question holds."""
    if _works_on_one(store, who):
        raise Refused('Only people and the orchestrator hand out tickets.', 403)
    if who.session and ticket['assignee'] and not to and holds.may_take_off(store, ticket):
        return
    _check_is_free(store, who, project, ticket)
    numbers = holds.holding(store, project).get(ticket.get('key', ''))
    if numbers and crew.is_person(to) and not who.person:
        raise Refused(
            f'{holds.waits(ticket["key"], numbers)} The question holds it already, and the answer frees it.'
            " A person's name is for something only that person can do.",
            409,
        )


def check_for_a_person(store: Store, who: Who, project: str, ticket: Row, session: str = '') -> None:
    """A ticket that is for a person reaches an agent only when a person says so. Every way to a ticket
    comes through here. `session`: who would work on it; one that has the ticket already keeps it.
    The first ticket of a group brings the others along, so one of those in a person's name holds it too."""
    if session and ticket['session'] == session:
        return
    for one in tickets_group.members(store, project, ticket['key']) or [ticket]:
        _check_is_free(store, who, project, one)


def _check_is_free(store: Store, who: Who, project: str, ticket: Row) -> None:
    if crew.is_person(ticket['assignee']) and not who.person:
        name = crew.holder(store, projects.get(store, project)['settings'], ticket['assignee'])['name']
        raise Refused(f'{ticket["key"]} is for {name}, who can give it to somebody else.', 409)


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
        _check_hands_out(store, who, project, {'assignee': ''}, chosen['assignee'])
    named = key
    with store.change():
        enters(store, who, project, key, '', state, new=True, history=history)
        key = key or _next_key(store, project, settings['prefix'] or 'T')
        if not _KEY.fullmatch(key):
            raise Refused('A ticket key looks like ABC-12.')
        if store.one('SELECT key FROM tickets WHERE project = ? AND key = ?', project, key):
            raise Refused(f'There already is a ticket {key}.', 409)
        chosen = _clean(store, project, {**chosen, 'title': title}, key)
        _check_says_where(store, who, project, settings, {**chosen, 'key': named}, state, new=True)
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
                _check_hands_out(store, who, project, ticket, chosen['assignee'])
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
            if ticket['group_of'] and ({'needs', 'area'} & chosen.keys()):
                projects.one_machine_per_group(store, project, projects.get(store, project)['settings'])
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
