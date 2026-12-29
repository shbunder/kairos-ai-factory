"""Tickets built as one group (KAI-319): two to five tickets that touch the same files, built by one builder
in one session, on one branch, one after the other, with a commit for each that names its key.

The first ticket of the group leads it: its session, its phase and its moves are the group's. The others say
whose group they are in (`group_of`), start nothing of their own, and stand where the first stands
(`tickets_move._stand`). So one check, one review and one landing judge the whole group, and it lands as one
branch. In a state with a limit the group counts once (`tickets.state_full`).

The owner or the orchestrator makes a group, of tickets that have not started and need the same machines
(`make`). A ticket the builder cannot finish is taken out with its reason, and the others go on (`take_out`).
A group leaves its builder's state only when each of its tickets has a commit on the branch that names it, as
the machines see the branch (`unnamed`).
"""

import re

from kairos import needs, projects, tickets
from kairos.errors import Refused
from kairos.store import Row, Store, now
from kairos.tickets import _is_lead, builder_roles, get, note
from kairos.who import KAIROS, Who

LEAST, MOST = 2, 5  # tickets in one group


def follows(ticket: Row) -> str:
    """The first ticket of the group this one goes with; '' when it is in none or leads its own."""
    lead = ticket.get('group_of') or ''
    return lead if lead != ticket['key'] else ''


def members(store: Store, project: str, lead: str) -> list[Row]:
    """The tickets of the group that `lead` leads, the first one first; [] when it leads none."""
    if not lead:
        return []
    rows = store.all(
        'SELECT * FROM tickets WHERE project = ? AND group_of = ? ORDER BY key = ? DESC, position, key',
        project,
        lead,
        lead,
    )
    return rows if len(rows) > 1 or (rows and rows[0]['key'] != lead) else []


def keys_of(store: Store, project: str, key: str) -> list[str]:
    """What a start on this ticket is about: each ticket of the group it leads, else itself alone. A rule that
    looks at one ticket before work starts on it asks here, as the work is on all of them."""
    return [row['key'] for row in members(store, project, key)] or [key]


def leads(store: Store, project: str) -> dict[str, str]:
    """Per ticket that goes with another one: the first ticket of its group."""
    rows = store.all(
        "SELECT key, group_of FROM tickets WHERE project = ? AND group_of NOT IN ('', key)", project
    )
    return {row['key']: row['group_of'] for row in rows}


def make(store: Store, who: Who, project: str, keys: list[str]) -> list[Row]:
    """Puts these tickets in one group, the first leading it. Only the owner and the orchestrator do: they
    know which tickets touch the same files. Refused: fewer than two or more than five, a ticket that has
    started or is in a group already, tickets that need different machines, as one session runs them, and
    tickets in different states, as a group moves as one: else one would pass a state unseen."""
    who.may_change(project)
    if not (who.owner or _is_lead(store, who)):
        raise Refused('Only the owner and the orchestrator put tickets in a group.', 403)
    keys = list(dict.fromkeys(keys))
    if not LEAST <= len(keys) <= MOST:
        raise Refused(f'A group has {LEAST} to {MOST} tickets, not {len(keys)}.')
    with store.change():
        settings = projects.get(store, project)['settings']
        backlog = {s['id'] for s in settings['states'] if s['column'] == 'backlog'}
        rows = [get(store, project, key) for key in keys]
        for row in rows:
            if row['group_of']:
                raise Refused(f'{row["key"]} is in the group of {row["group_of"]} already.', 409)
            if row['state'] not in backlog or row['session']:
                raise Refused(f'{row["key"]} has started: a group is made of tickets that have not.', 409)
            if row['state'] != rows[0]['state']:
                raise Refused(
                    f'{row["key"]} stands in another state than {rows[0]["key"]}, and a group moves as one:'
                    ' bring them to the same state first.',
                    409,
                )
        first = sorted(needs.of(settings, rows[0]))
        if differ := [row['key'] for row in rows[1:] if sorted(needs.of(settings, row)) != first]:
            raise Refused(
                f'{", ".join(differ)} needs other machines than {keys[0]}, and one session builds a group on'
                ' one machine. Let them run side by side instead.',
                409,
            )
        lead, branch = keys[0], f'group/{keys[0]}'
        for row in rows:
            store.set(
                'tickets', {'project': project, 'key': row['key']}, group_of=lead, branch=branch,
                version=row['version'] + 1, updated=now(),
            )  # fmt: skip
            others = ', '.join(key for key in keys if key != row['key'])
            before = f' Its branch was {row["branch"]}.' if row['branch'] else ''
            text = f'Built in one group with {others}, on {branch}.{before}'
            note(store, project, row['key'], 'edit', text, who)
    store.tell(project, 'tickets')
    return [get(store, project, key) for key in keys]


def take_out(store: Store, who: Who, project: str, key: str, why: str) -> Row:
    """Takes a ticket out of its group, with the reason it cannot be finished in it; the others go on. It goes
    back to the first state, without a branch, so it is not started again by itself on the same reason: the
    owner or the orchestrator makes it ready. The builder of the group, the owner and the orchestrator take
    one out. When it led the group, the next one leads it from here on, with its session, branch and phase."""
    who.may_change(project)
    if not why.strip():
        raise Refused(f'Say why {key} is taken out of its group.')
    with store.change():
        ticket = get(store, project, key)
        lead = ticket['group_of']
        if not lead:
            raise Refused(f'{key} is in no group.', 409)
        if key in tickets.closed_keys(store, project):  # its work is over: sending it back would undo it
            raise Refused(f'{key} is closed with its group: nothing is left to take it out of.', 409)
        builder = who.session is not None and _is_builder_of(store, who.session, project, lead)
        if not (who.owner or _is_lead(store, who) or builder):
            raise Refused(
                'Only the builder of the group, the owner and the orchestrator take a ticket out.', 403
            )
        rest = [row for row in members(store, project, lead) if row['key'] != key]
        if key == lead and rest:
            _hand_on(store, project, ticket, rest[0])
        if len(rest) == 1:
            store.set('tickets', {'project': project, 'key': rest[0]['key']}, group_of='')
        else:
            for row in rest:
                store.set('tickets', {'project': project, 'key': row['key']}, group_of=rest[0]['key'])
        first = projects.get(store, project)['settings']['states'][0]
        store.set(
            'tickets', {'project': project, 'key': key}, group_of='', branch='', session=None,
            state=first['id'], phase_steps={}, version=ticket['version'] + 1, updated=now(),
        )  # fmt: skip
        text = f'Taken out of the group of {lead}, back to {first["title"]}: {why.strip()}'
        note(store, project, key, 'move', text, who, why.strip(), state=first['title'])
        for row in rest:
            note(
                store,
                project,
                row['key'],
                'comment',
                f'{key} is taken out of the group: {why.strip()}',
                KAIROS,
            )
    store.tell(project, 'tickets')
    store.tell(project, 'sessions')
    return get(store, project, key)


def _is_builder_of(store: Store, session: str, project: str, lead: str) -> bool:
    row = store.one('SELECT ticket, role FROM sessions WHERE id = ? AND project = ?', session, project)
    settings = projects.get(store, project)['settings']
    return bool(row) and row['ticket'] == lead and row['role'] in builder_roles(settings)


def _hand_on(store: Store, project: str, old: Row, new: Row) -> None:
    """The next ticket leads the group: it gets the session and the phase of the one that led it."""
    store.set(
        'tickets', {'project': project, 'key': new['key']}, session=old['session'],
        phase_steps=old['phase_steps'], updated=now(),
    )  # fmt: skip
    if old['session']:
        store.set('sessions', {'id': old['session']}, ticket=new['key'])


def unnamed(store: Store, project: str, key: str, state: str, head: str) -> list[str] | None:
    """The tickets of the group `key` leads that no commit on its branch names, as the machines saw the branch
    at `head`, when the group would leave `state` and that is its builder's. [] when it leads no group. None
    when nobody can say: no machine told the subjects of the branch at that commit yet, or its runner is one
    of before KAI-319. The group then goes on, and says so."""
    settings = projects.get(store, project)['settings']
    group = members(store, project, key)
    if not group or settings['workers'].get(state) not in builder_roles(settings):
        return []
    told = [
        row['data']['subjects']
        for row in store.all(
            'SELECT data FROM branches WHERE project = ? AND name = ?', project, group[0]['branch']
        )
        if row['data'].get('commit') == head and type(row['data'].get('subjects')) is list
    ]
    if not told:
        return None
    subjects = [str(one) for one in told[0]]
    return [
        row['key']
        for row in group
        if not any(re.search(rf'(?<![\w-]){re.escape(row["key"])}(?![\w-])', one) for one in subjects)
    ]


def said(store: Store, ticket: Row, role: str) -> str:
    """What a session on the first ticket of a group is told of the group at its start; '' for any other."""
    group = members(store, ticket['project'], ticket['key'])
    if not group:
        return ''
    keys = ', '.join(row['key'] for row in group)
    settings = projects.get(store, ticket['project'])['settings']
    texts = '\n\n'.join(
        f'{row["key"]}: {row["title"]}\n{row["body"]}'
        + (f'\nDone when: {row["done_when"]}' if row['done_when'] else '')
        for row in group[1:]
    )
    if role in builder_roles(settings):
        how = (
            f'This ticket leads a group, built as one: {keys}. Build them one after the other on this branch,'
            ' with a commit for each whose message names its key first. One check and one review follow for'
            ' the whole group, and it lands as one branch. A ticket of the group you cannot finish: take it'
            ' out with `take_out`, with its reason, and go on with the others. Your result is for the group.'
        )
    else:
        how = f'This ticket leads a group, built as one on this branch: {keys}. Judge them all, as one.'
    return f'{how}\n\nThe other tickets of the group:\n\n{texts}'
