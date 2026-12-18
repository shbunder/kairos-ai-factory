"""Who is asking, and what they may touch.

People first. There is one owner. Everybody else is somebody the owner invited by address: a member or a
guest of the projects the owner added them to, and nothing anywhere else. They have no key of their own.

Three kinds of key. The owner may do everything. A machine's key only takes work and reports. An
agent's key is for a Claude session: it changes tickets and documents, but never answers for the owner.
A session Kairos started has a key of its own, for its own project, that dies with the session.
"""

import hashlib
import secrets
from dataclasses import dataclass, field

from kairos.errors import Refused
from kairos.store import Store, new_id, now

KINDS = ('owner', 'machine', 'agent', 'upload')
MEMBER, GUEST = 'member', 'guest'  # there is no role that makes a second owner
ROLES = (MEMBER, GUEST)


@dataclass(frozen=True)
class Who:
    kind: str
    name: str
    project: str | None = None
    session: str | None = None
    id: str = ''
    key: str = ''  # the id of the key it came with
    roles: dict[str, str] = field(default_factory=dict)  # of somebody invited: member or guest, by project

    @property
    def owner(self) -> bool:
        return self.kind == 'owner'

    @property
    def person(self) -> bool:
        """Not a session Kairos started, and not Kairos itself. One opened by hand is a person at work."""
        return self.session is None and self.kind != 'kairos'

    @property
    def invited(self) -> bool:
        return self.kind == 'person'

    @property
    def by_hand(self) -> bool:
        """A Claude session the owner opened. Every key for Claude Code is the owner's, as long as people have
        none of their own: this cannot tell who uses it."""
        return self.kind == 'agent' and self.session is None

    def only_owner(self, what: str) -> None:
        if not self.owner:
            raise Refused(f'Only the owner can {what}.', 403)

    def sees(self, project: str | None) -> bool:
        if self.invited:
            return project in self.roles
        return self.kind != 'machine' and self.project in (None, project)

    def may_use(self, project: str | None) -> None:
        """To read, and to comment. Agents reach the project their key is for; machines work through the
        runner's own calls; people are in the projects the owner added them to."""
        if self.invited and not self.sees(project):
            raise Refused('You are not in this project. The owner can add you.', 403)
        if self.kind == 'machine':
            raise Refused("A machine's key only takes work and reports it.", 403)
        if self.project is not None and self.project != project:
            raise Refused(f'This key is for the project {self.project} only.', 403)

    def may_change(self, project: str) -> None:
        """Everything else that is not the owner's alone."""
        self.may_use(project)
        if self.roles.get(project) == GUEST:
            raise Refused('A guest reads and comments, and changes nothing else.', 403)


OWNER = Who('owner', 'owner')
KAIROS = Who('kairos', 'Kairos')  # when it starts something by itself; no key is of this kind


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def make_key(
    store: Store,
    kind: str,
    name: str,
    project: str | None = None,
    session: str | None = None,
    expires: float | None = None,
    made_with: str | None = None,
) -> str:
    """The key itself is shown once and never kept. `made_with`: the id of the key this one ends with."""
    if kind not in KINDS:
        raise Refused(f'A key is for one of: {", ".join(KINDS)}.')
    key = f'kairos_{kind}_{secrets.token_urlsafe(32)}'
    store.add(
        'keys',
        id=new_id(),
        hash=_hash(key),
        kind=kind,
        name=name,
        project=project,
        session=session,
        created=now(),
        expires=expires,
        made_with=made_with,
    )
    return key


def who_has(store: Store, key: str) -> Who | None:
    row = store.one('SELECT * FROM keys WHERE hash = ? AND revoked = 0', _hash(key))
    if row is None or (row['expires'] and row['expires'] < now()):
        return None
    if row['made_with'] and not still_good(store, row['made_with']):
        return None
    if now() - (row['used'] or 0) > 60:
        store.run('UPDATE keys SET used = ? WHERE id = ?', now(), row['id'])
    return Who(row['kind'], row['name'], row['project'], row['session'], key=row['id'])


def one_spelling(address: str) -> str:
    return address.strip().lower()


def signed_in(store: Store, address: str) -> Who | None:
    """Somebody the owner invited, as they are now: what the owner takes away is gone at the next request."""
    row = store.one('SELECT * FROM people WHERE address = ? AND ended IS NULL', one_spelling(address))
    if row is None:
        return None
    if now() - (row['seen'] or 0) > 60:
        store.run('UPDATE people SET seen = ? WHERE id = ?', now(), row['id'])
    places = store.all('SELECT project, role FROM members WHERE person = ?', row['id'])
    return Who('person', row['name'], id=row['id'], roles={one['project']: one['role'] for one in places})


def key_id(store: Store, key: str) -> str:
    return (store.one('SELECT id FROM keys WHERE hash = ?', _hash(key)) or {'id': ''})['id']


def still_good(store: Store, id: str) -> bool:
    return store.one('SELECT id FROM keys WHERE id = ? AND revoked = 0', id) is not None


def revoke(store: Store, *, key_id: str | None = None, session: str | None = None) -> int:
    if session is not None:
        return store.run('UPDATE keys SET revoked = 1 WHERE session = ? AND revoked = 0', session)
    return store.run('UPDATE keys SET revoked = 1 WHERE id = ? AND revoked = 0', key_id)
