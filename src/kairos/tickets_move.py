"""Moving a ticket from one state to the next: what must hold, and what is sent back."""

from kairos import crew, landed, needs, projects, tickets_group
from kairos.errors import Refused
from kairos.floor import returned
from kairos.floor.machines import machines
from kairos.floor.scene import _takes
from kairos.store import Row, Store, now
from kairos.tickets import (
    LATELY,
    REVIEW,
    Unproven,
    _is_away,
    _is_lead,
    _is_somebody,
    _own_ticket_only,
    builder_roles,
    enters,
    get,
    note,
    open_blockers,
    passed_state,
)
from kairos.who import KAIROS, Who


class NotSeen(Refused):
    """A ticket a review sent back is not built again yet: no machine has seen a new commit of its branch.
    `proven.move` asks the machines to look, and says when to try again."""


def move(
    store: Store, who: Who, project: str, key: str, state: str, why: str = '', asked: Who | None = None,
    passes: bool = False,
) -> Row:  # fmt: skip
    """`asked`: who wants this, when Kairos moves it for them. `passes`: see `enters`."""
    who.may_change(project)
    _own_ticket_only(store, who, project, key)
    _agents_report(store, who, project, key)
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
        if lead := tickets_group.follows(ticket):
            raise Refused(
                f'{key} is built in one group with {lead}, and moves with it: move {lead}, or take {key} out'
                ' of the group first.',
                409,
            )
        if _is_lead(store, who) and _stuck(ticket) and state != ticket['state']:
            raise Refused(
                f'{key} failed in {ticket["state"]} three times, and waits for a choice. A failed step cannot'
                ' be passed: the orchestrator chooses with choose_after_failure, to try again, send it back'
                ' with a note, change it, ask the owner, or give it up.',
                409,
            )
        enters(store, asked or who, project, key, ticket['state'], state, passes=passes)
        if target['column'] == 'active' and (waits := open_blockers(store, project, ticket)):
            raise Refused(f'{key} waits for {", ".join(waits)}.', 409)
        if asked is None:  # Kairos that starts a session on it goes on: it asks for no more than was asked
            _check_all_say_where(store, who, project, settings, ticket, state)
        if target['column'] == 'closed':
            _check_closes(store, who, project, ticket, state, why, settings)
        actor = asked or who
        reviewed = _reviewed(settings, target)
        if reviewed and not (_is_somebody(actor) or _is_lead(store, actor)):
            _check_seen_since(store, project, ticket, target)
        sent = _sent_back(store, actor, project, settings, ticket, target, why)
        _stand(store, project, settings, ticket, target, sent_back=sent or ({} if reviewed else None))
        text = f'{target["title"]}{": " + why if why else ""}'
        if target['column'] == 'closed':
            text += _not_on_main(store, project, ticket, settings)
        note(store, project, key, 'move', text, asked or who, why, state=target['title'])
    store.tell(project, 'tickets')
    return get(store, project, key)


def _check_all_say_where(
    store: Store, who: Who, project: str, settings: Row, ticket: Row, state: str
) -> None:
    """A group moves as one, so each ticket of it says where it can run."""
    for one in tickets_group.members(store, project, ticket['key']) or [ticket]:
        _check_says_where(store, who, project, settings, one, state)


def _check_says_where(
    store: Store, who: Who, project: str, settings: Row, ticket: Row, state: str, new: bool = False
) -> None:
    """A ticket that comes to where a worker starts says where it can run (`needs.said`), when the machines of
    the project differ in system: else it starts on one that cannot do it. A ticket that is there already, or
    comes back from a state in progress, is not held, and neither is one for a person. `new`: it is added
    there, so it has no state yet and its key may be unknown to who asks."""
    workers = settings['workers']
    if who.kind == KAIROS.kind or not workers.get(state) or crew.is_person(ticket.get('assignee', '')):
        return
    active = {s['id'] for s in settings['states'] if s['column'] == 'active'}
    if not new and (workers.get(ticket['state']) or ticket['state'] in active):
        return
    if needs.said(settings, ticket) or not _systems_differ(store, project):
        return
    raise Refused(_say_where(store, who, settings, ticket, new), 409)


def _systems_differ(store: Store, project: str) -> bool:
    """Whether a Mac and a machine that is no Mac both take the project's repository. Read from what each says
    it is (`system`): the words of `has` are only those that somebody named, so they show no difference where
    nobody named a need. Two kinds of Linux are one system here; a program one lacks is found by
    `missing_program`."""
    repo = projects.get(store, project)['repo']
    told = [m['report'].get('system', '') for m in machines(store) if _takes(m, repo)]
    return len({system.lower().startswith('macos') for system in told if system}) > 1


def _say_where(store: Store, who: Who, settings: Row, ticket: Row, new: bool) -> str:
    """What to set, for who asks: the page has no field for it, and only the owner and the orchestrator set
    what an area needs."""
    area = ticket.get('area', '')
    text = (
        f'{"This ticket" if new and not ticket["key"] else ticket["key"]} does not say where it can run, and'
    )
    text += ' the machines of this project have different systems: '
    if _is_somebody(who):
        first = f'add it in {settings["states"][0]["title"]} first, and ' if new else ''
        whom = 'the orchestrator' if who.owner else 'the owner'
        text += f"{first}ask {whom} to set its needs, such as ['macos'], or ['any'] for any machine"
        return text + (f', or to list its area {area}, which is not listed.' if area else '.')
    how = 'give it `needs` as you add it' if new else 'set its `needs` with edit_ticket'
    text += f"{how}, such as ['macos'], or ['any'] for any machine"
    if not area:
        return text + '.'
    if _is_lead(store, who):
        return (
            text + f'; or list its area {area}, which is not listed, with set_area_needs: [] is any machine.'
        )
    return text + f'. Its area {area} is not listed: only the owner and the orchestrator list one.'


def _stuck(ticket: Row) -> bool:
    """A ticket whose phase in its state failed the third time: it waits for the orchestrator's choice."""
    return bool((ticket['phase_steps'] or {}).get('stuck') == ticket['state'])


def _agents_report(store: Store, who: Who, project: str, key: str) -> None:
    """An agent that works on a ticket reports its result, and Kairos moves the ticket when its steps have
    succeeded: the agent does not move it (the owner's decision of 22 December 2026). This holds for a project
    on phases of steps. A project on its old rules keeps its agents' moves until its change-over (KAI-337,
    changeover.py), and a session open at the change-over keeps them until it ends. A person, a session
    opened by hand and Kairos keep the right. The orchestrator keeps its own: it makes tickets ready, sends
    them back to an idea and drops them, as its role says."""
    if who.session is None or _is_lead(store, who):
        return
    row = store.one('SELECT ours, crossed FROM sessions WHERE id = ?', who.session)
    if row is None:  # no session rows are ever removed, so an agent whose session is unknown is refused
        raise Refused(f'{key} is not moved: Kairos does not know the session that asks.', 403)
    if not row['ours']:
        return  # a session opened by hand: the person at work
    if row['crossed']:
        return  # open at the change-over: it keeps the old rules until it ends, so it moves its ticket
    if projects.get(store, project)['flow'] != projects.STEPS_FLOW:
        return  # its old rules: the agent moves its ticket, as it did before phases of steps
    raise Refused(
        f'{key} moves when its steps succeed. An agent does not move it: it reports its result, and Kairos'
        ' moves the ticket.',
        403,
    )


def by_phase(
    store: Store, project: str, key: str, from_state: str, to_state: str, sentence: str, output: str = ''
) -> bool:
    """A command of a phase (floor/phases.py) moves its ticket to `to_state`, when it still stands in
    `from_state`. Kairos moves it: the command has shown the work, so no session is asked for a proof. Nothing
    else is checked, and no limit of a state: the flow's command goes on. `output`: what the command printed,
    kept with the ticket as a comment. False when the ticket was moved meanwhile: then nothing is changed."""
    with store.change():
        ticket = get(store, project, key)
        if ticket['state'] != from_state:
            return False
        settings = projects.get(store, project)['settings']
        target = next(s for s in settings['states'] if s['id'] == to_state)
        enters(store, KAIROS, project, key, from_state, to_state, room=False)
        text = f'{target["title"]}: {sentence}'
        if target['column'] == 'closed':
            text += _not_on_main(store, project, ticket, settings)
        _stand(store, project, settings, ticket, target)
        note(store, project, key, 'move', text, KAIROS, state=target['title'], proof=sentence)
        if output:
            note(store, project, key, 'comment', f'The output of the command:\n{output}', KAIROS)
    store.tell(project, 'tickets')
    return True


def _not_on_main(store: Store, project: str, ticket: Row, settings: Row) -> str:
    """What a done ticket says when its work is not on the main branch, as the machines see it: information
    only, for a project whose tickets need not land (KAI-321)."""
    if projects.must_land(settings):
        return ''
    differs = landed.differences(store, project, ticket)
    return (
        f' Its work is not on {settings["branch"]}, as the machines see it: {" ".join(differs)}'
        if differs
        else ''
    )


def _stand(
    store: Store, project: str, settings: Row, ticket: Row, target: Row, sent_back: Row | None = None
) -> None:
    """The ticket stands in the state `target` from here on. Closed, or moved back to the backlog, its
    session no longer has it. `sent_back`: what a review sent it back with, when a move says so; None keeps
    what it had, and a closed ticket has none."""
    key = ticket['key']
    stays = _is_away(store, ticket['session']) or (
        target['column'] == 'active' and not _handed_on(store, settings, ticket, target)
    )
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
        phase_steps=returned.after_move(ticket['phase_steps'] or {}, settings, target['id'], bool(sent_back)),
        version=ticket['version'] + 1,
        updated=now(),
    )
    _group_follows(store, project, settings, key, target)


def _group_follows(store: Store, project: str, settings: Row, key: str, target: Row) -> None:
    """The other tickets of the group this one leads stand where it stands: the group moves as one."""
    for one in store.all(
        'SELECT key, state, version, assignee FROM tickets WHERE project = ? AND group_of = ? AND key != ?',
        project,
        key,
        key,
    ):
        if one['state'] == target['id']:
            continue
        store.set(
            'tickets', {'project': project, 'key': one['key']}, state=target['id'], session=None,
            assignee=_still_for(settings, one), sent_back={}, version=one['version'] + 1, updated=now(),
        )  # fmt: skip
        note(store, project, one['key'], 'move', f'{target["title"]}: with {key}, its group', KAIROS,
             state=target['title'])  # fmt: skip


def _handed_on(store: Store, settings: Row, ticket: Row, target: Row) -> bool:
    """A session opened by hand gives its ticket up when the move puts it where an agent other than a builder
    is next: Kairos starts that agent now, and the builder does not review its own work. A move within its own
    work (a builder is next) keeps it. A session Kairos started keeps its ticket until it ends."""
    if not ticket['session'] or not _reviewed(settings, target):
        return False
    return store.one('SELECT 1 FROM sessions WHERE id = ? AND ours = 0', ticket['session']) is not None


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
        raise NotSeen(
            f'{key} was sent back, and no machine has reported {branch} lately, so it cannot be seen yet'
            ' whether there is a commit since the review. Please wait and try again.',
            409,
        )
    raise NotSeen(
        f'{key} was sent back, and {branch} has no commit since the review, as the machines see it. The'
        f' review asked: {record["review"]} Repair that, commit it on {branch}, and then move the ticket to'
        f' {target["title"]}.',
        409,
    )


def _check_closes(
    store: Store, who: Who, project: str, ticket: Row, state: str, why: str, settings: Row
) -> None:
    """A session closes a ticket only when it says how that was proven, and the work is on the main branch.
    What is given up needs no such sentence. The main-branch check goes for a project that must land, see
    `projects.must_land`."""
    passes = state == passed_state(settings)
    if passes and not why.strip() and not _is_somebody(who):
        raise Refused(f'Say in one sentence how {ticket["key"]} was proven.')
    if projects.must_land(settings):
        _check_landed(store, who, project, ticket)


def _check_landed(store: Store, who: Who, project: str, ticket: Row) -> None:
    if not _is_somebody(who) and (differs := landed.differences(store, project, ticket)):
        raise Unproven(ticket['key'], ' '.join(differs))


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
