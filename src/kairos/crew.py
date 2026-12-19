"""The crew of a project: its agents and the people beside them. Who can have a ticket, and who has it.

An agent is a name with a role: the text in the document roles/<id>, or the factory's own. People talk to a
lead, which works for the whole project; every other agent is a worker, and works on tickets. A session is
one run of one agent. A session somebody opened by hand is that person at work.
"""

import re

from kairos import projects
from kairos.errors import Refused, missing
from kairos.store import Row, Store, new_id, now
from kairos.who import MEMBER, ROLES, Who, one_spelling

ORCHESTRATOR = 'orchestrator'  # the one lead that hands tickets to the workers, and hears the board
PRODUCT = 'product'  # the one other lead that changes and moves tickets; the rest add them and comment
CHALLENGER = 'challenger'  # gives a fresh look at a document; no ticket, and it changes nothing (see who.py)
# Which lead may start which kind of session, and no other: the one place for it. Nothing else starts one.
STARTS = {'architect': (CHALLENGER,)}
ALWAYS = {ORCHESTRATOR: {'lead': True}}  # whatever the settings say
# What people go to a lead for: one line on the page. A project can say it in its own words.
ABOUT = {
    ORCHESTRATOR: 'Priorities, how things stand',
    PRODUCT: 'Something new, or a result',
    'design': 'Screens, flows, wireframes',
    'architect': 'How it is built, or a review',
}
# Until the project chooses another one. Those it adds itself share what is left.
COLOURS = {ORCHESTRATOR: 'blue', PRODUCT: 'purple', 'design': 'pink', 'architect': 'green'}
MORE_COLOURS = [one for one in projects.COLOURS if one not in COLOURS.values()]
PERSON = '@'  # an assignee that begins with this is a person, so no agent's id looks like one
OWNER = {'kind': 'person', 'id': '@owner', 'name': 'The owner'}


def is_person(assignee: str) -> bool:
    return assignee.startswith(PERSON)


def people(store: Store, project: str) -> list[Row]:
    """Who can have a ticket beside the agents: the owner and the members. A guest changes nothing."""
    rows = store.all(
        'SELECT p.id, p.name FROM people p JOIN members m ON m.person = p.id'
        ' WHERE m.project = ? AND m.role = ? AND p.ended IS NULL ORDER BY p.name',
        project,
        MEMBER,
    )
    return [OWNER, *(_as_person(row) for row in rows)]


def _as_person(row: Row) -> Row:
    return {'kind': 'person', 'id': f'{PERSON}{row["id"]}', 'name': row['name']}


def holder(store: Store, settings: Row, assignee: str) -> Row:
    """Whoever a ticket is for. Somebody who left the project since then still has their name."""
    if not is_person(assignee):
        return _short(agent(settings, assignee))
    row = store.one('SELECT id, name FROM people WHERE id = ?', assignee.removeprefix(PERSON))
    return _as_person(row) if row else OWNER


def agent(settings: Row, id: str) -> Row:
    """One that is not in the project's list, such as a role from before there were agents, still has a
    name."""
    listed = next((one for one in settings['agents'] if one['id'] == id), {})
    fixed = ALWAYS.get(id, {})
    lead = {**listed, **fixed}.get('lead', False)
    quiet = {'machine': '', 'at_once': 0, 'model': '', 'shown': lead}  # workers work unseen
    return {
        'kind': 'agent',
        'id': id,
        'name': id.capitalize(),
        **quiet,
        'lead': False,
        **listed,
        'about': listed.get('about') or ABOUT.get(id, ''),
        'colour': (listed.get('colour') or colour(id)) if lead else '',
        **fixed,
    }


def colour(id: str) -> str:
    """By its id, so that it keeps it, whoever comes or goes."""
    return COLOURS.get(id) or MORE_COLOURS[sum(id.encode()) % len(MORE_COLOURS)]


def called(project: Row, session: Row) -> str:
    """The name of a session, on the page and in its agent's own app: the project, the agent and its ticket,
    by the names the settings give them now."""
    name = agent(project['settings'], session['role'])['name']
    return ' - '.join(part for part in (project['name'], name, session['ticket']) if part)


def may_start(lead: str, role: str) -> None:
    """Whether a session of this lead may start a session of that role. Only what STARTS names."""
    if role not in STARTS.get(lead, ()):
        raise Refused(f'The {lead} does not start a {role}.', 403)


def started_by(role: str) -> str:
    """The lead whose conversation hears what a session of that role says; '' for one that no lead starts."""
    return next((lead for lead, roles in STARTS.items() if role in roles), '')


def check_worker(settings: Row, id: str) -> None:
    if agent(settings, id)['lead']:
        raise Refused(f'The agent {id} is a lead: it works for the whole project, not on a ticket.')


def check_ticket_worker(settings: Row, id: str) -> None:
    """For a session that is given a ticket: a challenger is never one, it is started on a document."""
    check_worker(settings, id)
    if id == CHALLENGER:
        raise Refused('A challenger is started by an architect, on a document: not on a ticket.', 403)


def check_lead(settings: Row, id: str) -> None:
    if not agent(settings, id)['lead']:
        raise Refused(f'This project has no lead {id}.', 404)


def program(settings: Row, id: str) -> str:
    """The coding agent this agent works with: its own, else the project's."""
    return agent(settings, id).get('runs') or settings['agent']


def agents(settings: Row) -> list[Row]:
    workers = [*settings['workers'].values(), *settings['gate_workers'].values()]
    ids = dict.fromkeys([one['id'] for one in settings['agents']] + [one for one in workers if one])
    return [agent(settings, id) for id in ids]


def missing_leads(settings: Row) -> list[Row]:
    """The leads of a new project that this one does not have. An id that is in use, also by a worker, is
    the project's own and stays what it is."""
    here = {one['id'] for one in agents(settings)}
    return [one for one in projects.LEADS if one['id'] not in here]


def add_leads(store: Store, who: Who, project: str, lead: str = '') -> Row:
    """Gives a project the leads of a new one that it misses, or only `lead`. Its own agents and role texts
    stay as they were."""
    who.only_owner('add leads to a project')
    with store.change():
        settings = projects.get(store, project)['settings']
        if more := [one for one in missing_leads(settings) if lead in ('', one['id'])]:
            projects.update(store, who, project, settings={'agents': [*settings['agents'], *more]})
    return projects.get(store, project)


def team(store: Store, project: Row) -> list[Row]:
    return agents(project['settings']) + [{**one, 'lead': False} for one in people(store, project['id'])]


def _short(one: Row) -> Row:
    return {k: one[k] for k in ('kind', 'id', 'name')}


def check_assignee(store: Store, project: Row, assignee: str) -> None:
    others = [one for one in team(store, project) if not one['lead']]
    if assignee and all(one['id'] != assignee for one in others):
        able = ', '.join(one['id'] + (f' ({one["name"]})' if is_person(one['id']) else '') for one in others)
        raise Refused(f'{assignee} cannot have a ticket. Choose from: {able}.')


def by_state(settings: Row, ticket: Row) -> str:
    """The agent whose turn it is where this ticket stands; none when nobody works on it there."""
    return settings['gate_workers' if ticket['type'] == 'gate' else 'workers'].get(ticket['state'], '')


def who_is(store: Store, settings: Row, session: Row | None) -> Row:
    """Whose session this is. One opened by hand is of the person whose key it has; as long as that is not
    known, it counts as the owner's."""
    if session and session['ours']:
        return _short(agent(settings, session['role']))
    return holder(store, settings, f'{PERSON}{session["person"]}') if session and session['person'] else OWNER


def shown(store: Store, session: Row) -> Row:
    """A session with whose it is, and what it does: its ticket, `orchestrating` or `in
    conversation` for a lead, its name on the schedule, or nothing. `called`: its name as the agent's own
    app has it from its next start on. One opened by hand without a name is called after whose it is."""
    project = projects.get(store, session['project']) if session['ours'] else {}
    settings = project.get('settings', {})
    doing = session['ticket'] or ''
    if session['schedule'] is not None:
        doing = session['name']
    if session['lead_of'] is not None:
        doing = 'orchestrating' if session['role'] == ORCHESTRATOR else 'in conversation'
    who = who_is(store, settings, session)
    name = called(project, session) if project else session['name'] or who['name']
    return {**session, 'who': who, 'doing': doing, 'called': name}


def as_seen(who: Who, session: Row) -> Row:
    """A session opened by hand may have gone on to another project, or come from one, that whoever asks
    cannot read."""
    earlier = [one for one in session['earlier'] if who.sees(one.partition('/')[0])]
    if who.sees(session['project']):
        return {**session, 'earlier': earlier}
    gone = dict.fromkeys(('folder', 'branch', 'said', 'waiting', 'address', 'seen_as'), '')
    return {**session, **gone, 'project': None, 'ticket': None, 'earlier': earlier}


def has(store: Store, settings: Row, ticket: Row, session: Row | None) -> Row | None:
    """Who has this ticket, and how: at work on it now, assigned, or next because of where it stands."""
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    if ticket['session']:
        return {**who_is(store, settings, session), 'how': 'at work'}
    if ticket['state'] in closed:
        return None
    for id, how in ((ticket['assignee'], 'assigned'), (by_state(settings, ticket), 'next')):
        if id:
            return {**holder(store, settings, id), 'how': how}
    return None


# People: who the owner let in, and to which projects

TAKEN = {'owner', 'the owner', 'kairos', ORCHESTRATOR}  # names that already stand for somebody under a change


def invited(store: Store, who: Who) -> list[Row]:
    """Everybody who can sign in beside the owner, with their projects. Addresses are for the owner only."""
    who.only_owner('see who was invited')
    places: dict[str, Row] = {}
    for one in store.all('SELECT * FROM members'):
        places.setdefault(one['person'], {})[one['project']] = one['role']
    rows = store.all('SELECT * FROM people WHERE ended IS NULL ORDER BY name')
    keep = ('id', 'address', 'name', 'invited', 'seen')
    return [{**{k: row[k] for k in keep}, 'projects': places.get(row['id'], {})} for row in rows]


def invite(store: Store, who: Who, address: str, name: str, owner: str = '') -> Row:
    """`owner`: the owner's own address, which is nobody else's. Somebody who was here before is the same
    person again, in no project yet."""
    who.only_owner('invite somebody')
    address, name = one_spelling(address), name.strip()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', address) or not address.isprintable():
        raise Refused('An address is like ada@example.com.')
    if address == one_spelling(owner):
        raise Refused('That is your own address. There is one owner.', 409)
    if not name or len(name) > 60 or not name.isprintable():
        raise Refused('Somebody needs a name, of at most 60 characters: it stands under what they do.')
    with store.change():
        before = store.one('SELECT id, ended FROM people WHERE address = ?', address)
        if before and before['ended'] is None:
            raise Refused(f'{address} was invited already.', 409)
        id = before['id'] if before else new_id()
        others = {one['name'].lower() for one in store.all('SELECT name FROM people WHERE id != ?', id)}
        if name.lower() in TAKEN | others:
            raise Refused(f"The name {name} is already somebody else's here.", 409)
        store.put('people', ('id',), id=id, address=address, name=name, invited=now(), ended=None)
    store.tell('', 'people')
    return next(one for one in invited(store, who) if one['id'] == id)


def _person(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM people WHERE id = ? AND ended IS NULL', id)
    if row is None:
        raise missing('That person')
    return row


def let_into(store: Store, who: Who, id: str, project: str, role: str) -> None:
    """Makes somebody a member or a guest of a project; with no role they leave it."""
    who.only_owner('say who is in a project')
    if role and role not in ROLES:
        raise Refused(f'Somebody in a project is one of: {", ".join(ROLES)}. There is one owner.')
    with store.change():
        one = _person(store, id)
        projects.get(store, project)
        if role:
            store.put('members', ('project', 'person'), project=project, person=id, role=role, added=now())
            text = f'{one["name"]} is a {role} of this project now'
        else:
            if not store.run('DELETE FROM members WHERE project = ? AND person = ?', project, id):
                return
            text = f'{one["name"]} is no longer in this project'
        if role != MEMBER:
            _put_down_all(store, id, project)
        store.add('activity', project=project, ticket=None, kind='project', text=text, by=who.name, at=now())
    store.tell(project, 'activity')
    store.tell('', 'people')


def _put_down_all(store: Store, id: str, project: str) -> None:
    """Sessions somebody opened by hand have no ticket here any more, so another can take it."""
    theirs = 'SELECT id FROM sessions WHERE ours = 0 AND person = ?'
    store.run(
        f'UPDATE tickets SET session = NULL WHERE project = ? AND session IN ({theirs})',  # noqa: S608 - no value in it
        project,
        id,
    )
    store.run(
        "UPDATE sessions SET ticket = NULL, state = CASE machine WHEN '' THEN 'ended' ELSE state END,"
        ' updated = ? WHERE ours = 0 AND person = ? AND project = ?',
        now(),
        id,
        project,
    )
    store.tell(project, 'tickets')
    store.tell(project, 'sessions')


def let_go(store: Store, who: Who, id: str) -> None:
    """They cannot sign in any more. Their name stays under what they did, and tickets that were for them
    wait until somebody gives them to another."""
    who.only_owner('end an invitation')
    with store.change():
        _person(store, id)
        store.run('UPDATE keys SET revoked = 1 WHERE person = ?', id)  # also when they are invited again
        for one in store.all('SELECT project FROM members WHERE person = ?', id):
            let_into(store, who, id, one['project'], '')
        store.set('people', {'id': id}, ended=now())
    store.tell('', 'people')
