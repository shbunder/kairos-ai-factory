"""Who has a ticket: a session claims it, and gives it up when it ends.

A session that has a ticket keeps it until it stops; only a person gives it to an agent. The orchestrator has
no ticket and cannot take one (`lead_of`). A session opened by hand holds the ticket it took last, until a
move puts the ticket where an agent other than a builder is next (`tickets_move._stand`).
"""

from kairos import clock, projects, tickets_group
from kairos.errors import Refused
from kairos.store import Row, Store, now
from kairos.tickets import _own_ticket_only, get
from kairos.tickets_move import _put_down, move
from kairos.tickets_write import check_for_a_person
from kairos.who import Who


def claim(store: Store, who: Who, project: str, key: str, session: str, asked: Who | None = None) -> Row:
    """One step, so two sessions never get the same ticket. `asked`: who wants this session to have it, when
    Kairos takes the ticket for it."""
    who.may_change(project)
    _own_ticket_only(store, who, project, key)
    with store.change():
        ticket = get(store, project, key)
        _check_is_to_have(store, asked or who, project, ticket, session)
        settings = projects.get(store, project)['settings']
        theirs = store.one('SELECT * FROM sessions WHERE id = ?', session)
        # Whose it is comes first: a member is told that it is somebody else's.
        if who.session is None and who.bound:
            _check_theirs(store, who, session, theirs)
        _check_can_have_one(who, project, theirs)
        if theirs and theirs['ours'] and theirs['ticket'] not in (None, key):
            raise Refused(
                f'{theirs["ticket"]} is the ticket this session was started on, and it keeps it.', 409
            )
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


def _check_is_to_have(store: Store, who: Who, project: str, ticket: Row, session: str) -> None:
    """No other session has it, it does not go with the first ticket of its group, and it is for no person."""
    key = ticket['key']
    if ticket['session'] not in (None, session):
        raise Refused(f'{key} is taken by the session {ticket["session"][:8]}.', 409)
    if lead := tickets_group.follows(ticket):
        raise Refused(f'{key} is built in one group with {lead}: take {lead}, and it comes along.', 409)
    check_for_a_person(store, who, project, ticket, session)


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
    """Keeps whose session this is: the key says so. On a computer no machine of the factory may see, so it is
    known from here, and is at work as long as it has a ticket. The owner's own is known too, with no person
    (`_check_theirs`): otherwise Who is at work would not show it."""
    person = who.people[0] if who.people else ''
    if known:
        store.set('sessions', {'id': session}, person=person)
        if not known['machine']:
            store.set('sessions', {'id': session}, state='working', updated=now())
    else:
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


UNSEEN = 30 * 60  # seconds: a claim by a session that nothing ever told about is kept this long, at most


def free_unseen(store: Store) -> list[str]:
    """One round: a ticket whose session is known only by its claim, as no machine and no hook of the plugin
    ever told about it, is free again after UNSEEN seconds, and that session is over: it may never have been
    there. This holds for everybody's, a member's too. A claim made just before the first report still holds.
    One that tells later is at work again, and can claim again."""
    freed = []
    with store.change():
        for row in store.all(
            'SELECT project, key, session FROM tickets WHERE session IS NOT NULL AND updated <= ?'
            ' AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.id = tickets.session'
            " AND (s.ours = 1 OR s.machine != '' OR s.told_at > 0))",
            now() - UNSEEN,
        ):
            release(store, row['project'], row['key'], row['session'])
            _put_down(store, row['project'], row['key'])  # which ends a session nothing told about
            store.tell(row['project'], 'sessions')
            freed.append(row['key'])
    return freed


def release(store: Store, project: str, key: str, session: str) -> None:
    """The session is over or went on. The ticket keeps its state; somebody else can take it."""
    if store.run(
        'UPDATE tickets SET session = NULL WHERE project = ? AND key = ? AND session = ?',
        project,
        key,
        session,
    ):
        store.tell(project, 'tickets')
