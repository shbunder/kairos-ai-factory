"""The crew of a project: its agents and the people beside them. Who can have a ticket, and who has it.

An agent is a name with a role: the text in the document roles/<id>, or the factory's own. A session is
one run of one agent. A session somebody opened by hand is that person at work.
"""

from kairos import projects
from kairos.errors import Refused
from kairos.store import Row, Store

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
    quiet = {'machine': '', 'at_once': 0, 'model': '', 'shown': id == LEAD}  # the others work unseen
    return {'kind': 'agent', 'id': id, **quiet, 'leads': id == LEAD, **listed}


def program(settings: Row, id: str) -> str:
    """The coding agent this agent works with: its own, else the project's."""
    return agent(settings, id).get('runs') or settings['agent']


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
