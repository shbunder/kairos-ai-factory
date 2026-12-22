"""Sessions somebody opened by hand, as they tell about themselves: the plugin's hooks say so at once. A
machine's report tells the same later, and which machine it is: see `_see_sessions` in floor/sessions.py."""

from kairos import projects
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.given import only
from kairos.store import Row, Store, now
from kairos.who import GUEST, Who

TELLS = {'id': str, 'state': str, 'waiting': str, 'at': float, 'repo': str, 'folder': str, 'branch': str}
STATES = ('working', 'waiting', 'idle', 'ended')
SHOWN = ('waiting', 'folder', 'branch')
LONGEST = 300  # characters of each of those
DAY = 86400.0  # a session by hand that said nothing this long, where no runner sees it, is over


def heard(store: Store, who: Who, told: Row) -> bool:
    """False when this is not news, or the board does not show that session: no machine told about it and its
    folder belongs to no project, Kairos started it, or it is of somebody else than whose key this is."""
    if who.kind != 'agent' or who.session:
        raise Refused('Only a key for Claude Code tells about a session opened by hand.', 403)
    one = {name: v[:LONGEST] if name in SHOWN else v for name, v in only(told, TELLS).items()}
    if not one.get('id') or one.get('state') not in STATES:
        raise Refused(f'Say which session it is, and its state: {", ".join(STATES)}.')
    at = max(0.0, min(one.get('at', now()), now()))
    with store.change():
        old = store.one('SELECT * FROM sessions WHERE id = ?', one['id'])
        if old and (old['ours'] or not who.sees(old['project']) or at < old['told_at']):
            return False
        has = store.one('SELECT key, project FROM tickets WHERE session = ?', one['id'])
        if who.people and (old['person'] not in who.people if old else has):
            return False
        found = projects.by_repo(store, one.get('repo', ''))
        project = (has or {}).get('project') or (found or {}).get('id') or (old or {}).get('project')
        unknown = old is None and (project is None or one['state'] == 'ended')
        if unknown or not who.sees(project) or who.roles.get(project) == GUEST:
            return False
        if one['state'] == 'ended':
            if old['state'] not in shared.OVER:
                floor_sessions.end(store, one['id'], 'ended')
            store.set('sessions', {'id': one['id']}, told_at=at)
            return True
        new = {'state': one['state'], 'waiting': one.get('waiting', ''), 'project': project}
        new |= {name: one[name] for name in ('folder', 'branch') if name in one}
        if old is None:
            new |= {'person': who.people[0] if who.people else ''}
            new |= {'machine': '', 'started': now(), **({'ticket': has['key']} if has else {})}
            store.add('sessions', id=one['id'], updated=now(), told_at=at, **new)
        else:
            store.set('sessions', {'id': one['id']}, updated=now(), told_at=at, **new)
    for place in {project, old['project'] if old else project}:
        store.tell(place or '', 'sessions')
    return True


def tidy(store: Store) -> None:
    """One round: where no runner is, nobody tells that a session was cut off. After a day without a word
    it is over, and its ticket is free; a next word brings it back. A person away for an afternoon keeps it.
    One that never told anything, such as from a plugin before this, is known only by its ticket,
    and stays."""
    for one in store.all(
        "SELECT id FROM sessions WHERE ours = 0 AND machine = '' AND told_at > 0 AND told_at < ?"
        " AND state NOT IN ('ended', 'failed')",
        now() - DAY,
    ):
        floor_sessions.end(store, one['id'], 'ended')
