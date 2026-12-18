"""The crew of a project: its agents and the people beside them. Who can have a ticket, and who has it.

An agent is a name with a role: the text in the document roles/<id>, or the factory's own. A session is
one run of one agent. A session somebody opened by hand is that person at work.
"""

import re

from kairos import projects
from kairos.errors import Refused, missing
from kairos.store import Row, Store, new_id, now
from kairos.who import ROLES, Who, one_spelling

LEAD = 'orchestrator'  # the one agent that hands tickets to the others
PERSON = '@'  # an assignee that begins with this is a person, so no agent's id looks like one
OWNER = {'kind': 'person', 'id': '@owner', 'name': 'The owner'}


def is_person(assignee: str) -> bool:
    return assignee.startswith(PERSON)


def people() -> list[Row]:
    """Who can have a ticket beside the agents. Until people have names of their own: the owner."""
    return [OWNER]


def agent(settings: Row, id: str) -> Row:
    """One that is not in the project's list, such as a role from before there were agents, still has a
    name."""
    listed = next((one for one in settings['agents'] if one['id'] == id), {'name': id.capitalize()})
    return {'kind': 'agent', 'id': id, 'machine': '', 'at_once': 0, 'leads': id == LEAD, **listed}


def agents(settings: Row) -> list[Row]:
    workers = [*settings['workers'].values(), *settings['gate_workers'].values()]
    ids = dict.fromkeys([one['id'] for one in settings['agents']] + [one for one in workers if one])
    return [agent(settings, id) for id in ids]


def team(settings: Row) -> list[Row]:
    return agents(settings) + [{**one, 'leads': False} for one in people()]


def _short(one: Row) -> Row:
    return {k: one[k] for k in ('kind', 'id', 'name')}


def check_assignee(settings: Row, assignee: str) -> None:
    if assignee and all(one['id'] != assignee or one['leads'] for one in team(settings)):
        able = ', '.join(one['id'] for one in team(settings) if not one['leads'])
        raise Refused(f'{assignee} cannot have a ticket. Choose from: {able}.')


def named(settings: Row, assignee: str) -> str:
    return next((one['name'] for one in team(settings) if one['id'] == assignee), assignee)


def by_state(settings: Row, ticket: Row) -> str:
    """The agent whose turn it is where this ticket stands; none when nobody works on it there."""
    return settings['gate_workers' if ticket['type'] == 'gate' else 'workers'].get(ticket['state'], '')


def who_is(settings: Row, session: Row | None) -> Row:
    """Whose session this is. One that nobody told about yet was opened by hand."""
    return _short(agent(settings, session['role'])) if session and session['ours'] else OWNER


def shown(store: Store, session: Row) -> Row:
    """A session with whose it is, and what it does: its ticket, `orchestrating`, or nothing."""
    settings = projects.get(store, session['project'])['settings'] if session['ours'] else {}
    doing = 'orchestrating' if session['role'] == LEAD else session['ticket'] or ''
    return {**session, 'who': who_is(settings, session), 'doing': doing}


def has(settings: Row, ticket: Row, session: Row | None) -> Row | None:
    """Who has this ticket, and how: at work on it now, assigned, or next because of where it stands."""
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    if ticket['session']:
        return {**who_is(settings, session), 'how': 'at work'}
    if ticket['state'] in closed:
        return None
    for id, how in ((ticket['assignee'], 'assigned'), (by_state(settings, ticket), 'next')):
        if id:
            one = next((o for o in team(settings) if o['id'] == id), None) or agent(settings, id)
            return {**_short(one), 'how': how}
    return None


# People: who the owner let in, and to which projects

TAKEN = {'owner', 'the owner', 'kairos', LEAD}  # names that already stand for somebody under a change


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
        store.add('activity', project=project, ticket=None, kind='project', text=text, by=who.name, at=now())
    store.tell(project, 'activity')
    store.tell('', 'people')


def let_go(store: Store, who: Who, id: str) -> None:
    """They cannot sign in any more. Their name stays under what they did, and tickets that were for them
    wait until somebody gives them to another."""
    who.only_owner('end an invitation')
    with store.change():
        _person(store, id)
        for one in store.all('SELECT project FROM members WHERE person = ?', id):
            let_into(store, who, id, one['project'], '')
        store.set('people', {'id': id}, ended=now())
    store.tell('', 'people')
