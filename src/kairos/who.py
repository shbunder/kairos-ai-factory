"""Who is asking, and what they may touch.

Three kinds of key. The owner may do everything. A machine's key only takes work and reports. An
agent's key is for a Claude session: it changes tickets and documents, but never answers for the owner.
A session Kairos started has a key of its own, for its own project, that dies with the session.
"""

import hashlib
import secrets
from dataclasses import dataclass

from kairos.errors import Refused
from kairos.store import Store, new_id, now

KINDS = ('owner', 'machine', 'agent', 'upload')


@dataclass(frozen=True)
class Who:
    kind: str
    name: str
    project: str | None = None
    session: str | None = None

    @property
    def owner(self) -> bool:
        return self.kind == 'owner'

    @property
    def person(self) -> bool:
        """Not a session Kairos started, and not Kairos itself. One opened by hand is a person at work."""
        return self.session is None and self.kind != 'kairos'

    def only_owner(self, what: str) -> None:
        if not self.owner:
            raise Refused(f'Only the owner can {what}.', 403)

    def may_use(self, project: str) -> None:
        """Agents reach the project their key is for; machines work through the runner's own calls."""
        if self.kind == 'machine':
            raise Refused("A machine's key only takes work and reports it.", 403)
        if self.project is not None and self.project != project:
            raise Refused(f'This key is for the project {self.project} only.', 403)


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
) -> str:
    """The key itself is shown once and never kept."""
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
    )
    return key


def who_has(store: Store, key: str) -> Who | None:
    row = store.one('SELECT * FROM keys WHERE hash = ? AND revoked = 0', _hash(key))
    if row is None or (row['expires'] and row['expires'] < now()):
        return None
    if now() - (row['used'] or 0) > 60:
        store.run('UPDATE keys SET used = ? WHERE id = ?', now(), row['id'])
    return Who(row['kind'], row['name'], row['project'], row['session'])


def key_id(store: Store, key: str) -> str:
    return (store.one('SELECT id FROM keys WHERE hash = ?', _hash(key)) or {'id': ''})['id']


def still_good(store: Store, id: str) -> bool:
    return store.one('SELECT id FROM keys WHERE id = ? AND revoked = 0', id) is not None


def revoke(store: Store, *, key_id: str | None = None, session: str | None = None) -> int:
    if session is not None:
        return store.run('UPDATE keys SET revoked = 1 WHERE session = ? AND revoked = 0', session)
    return store.run('UPDATE keys SET revoked = 1 WHERE id = ? AND revoked = 0', key_id)
