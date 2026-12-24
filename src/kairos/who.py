"""Who is asking, and what they may touch.

The rights in short (the guide's table is in docs/how-it-works.md, *Who may do what*): a member does not start
or wake a session yet, and does not talk to the orchestrator; a guest reads and comments; a machine's key
takes jobs and reports; a session's key opens its own ticket and its project's documents and tickets. A
challenger reads and changes nothing (`READ_ONLY`). `may_change`, `may_add` and `only_owner` are the checks.

People first. There is one owner. Everybody else is somebody the owner invited by address: a member or a
guest of the projects the owner added them to, and nothing anywhere else.

Three kinds of key. The owner may do everything. A machine's key only takes work and reports. An
agent's key is for a Claude session: it changes tickets and documents, but never answers for the owner.
A session Kairos started has a key of its own, for its own project, that dies with the session.

A key belongs to a person: the owner, or somebody invited. It may do no more than that person may at that
moment. Behind a session stand whoever started it and the owner of its machine, and it may do only what each
of them may. That is looked up at every request, so what the owner takes away is gone at the next one.
"""

import hashlib
import secrets
from dataclasses import dataclass, field

from kairos.errors import Refused
from kairos.store import Row, Store, new_id, now

KINDS = ('owner', 'machine', 'agent', 'upload')
MEMBER, GUEST = 'member', 'guest'  # there is no role that makes a second owner
ROLES = (MEMBER, GUEST)
# The agents whose sessions read and change nothing: what they say is their findings (crew.CHALLENGER).
READ_ONLY = ('challenger',)


@dataclass(frozen=True)
class Who:
    kind: str
    name: str
    project: str | None = None
    session: str | None = None
    id: str = ''
    key: str = ''  # the id of the key it came with
    # What those behind this may, when the owner is not alone there: member or guest, by project.
    roles: dict[str, str] = field(default_factory=dict)
    people: tuple[str, ...] = ()  # the ids of whoever the owner invited and is behind this
    scheduled: bool = False  # a session on a schedule: it adds findings and comments, and no more
    reads_only: bool = False  # a session of READ_ONLY: it reads, and changes nothing at all

    @property
    def owner(self) -> bool:
        return self.kind == 'owner'

    @property
    def person(self) -> bool:
        """Not a session Kairos started, and not Kairos itself. One opened by hand is a person at work."""
        return self.session is None and self.kind != 'kairos'

    @property
    def invited(self) -> bool:
        """Somebody the owner invited, in a browser: not a key of theirs, and not a session."""
        return self.kind == 'person'

    @property
    def bound(self) -> bool:
        """Somebody the owner invited is behind this, so `roles` says what it may, and where."""
        return self.invited or bool(self.people)

    @property
    def by_hand(self) -> bool:
        """A Claude session the owner opened, with a key of the owner's. Who uses that key cannot be seen."""
        return self.kind == 'agent' and self.session is None and not self.bound

    def only_owner(self, what: str) -> None:
        if not self.owner:
            raise Refused(f'Only the owner can {what}.', 403)

    def sees(self, project: str | None) -> bool:
        if self.bound and project not in self.roles:
            return False
        return self.kind != 'machine' and self.project in (None, project)

    def may_use(self, project: str | None) -> None:
        """To read, and to comment. Agents reach the project their key is for; machines work through the
        runner's own calls; people are in the projects the owner added them to."""
        if self.bound and project not in self.roles:
            if self.invited:
                raise Refused('You are not in this project. The owner can add you.', 403)
            raise Refused('Somebody behind this key is not in this project. The owner can add them.', 403)
        if self.kind == 'machine':
            raise Refused("A machine's key only takes work and reports it.", 403)
        if self.project is not None and self.project != project:
            raise Refused(f'This key is for the project {self.project} only.', 403)

    def may_change(self, project: str) -> None:
        """Everything else that is not the owner's alone."""
        self.may_add(project)
        if self.scheduled:
            raise Refused(
                'A session on a schedule adds findings and comments, and changes nothing else.', 403
            )

    def may_comment(self, project: str) -> None:
        """To comment on a ticket. A challenger reads and changes nothing, comments included."""
        self.may_use(project)
        if self.reads_only:
            raise Refused('A challenger reads and changes nothing: what it says is its findings.', 403)

    def may_add(self, project: str, reading: bool = False) -> None:
        """To work in the project at all: a session on a schedule may no more than this. `reading`: only to be
        in the project, as a session that reads it, which a challenger may be; nothing is added then."""
        self.may_use(project)
        if self.reads_only and not reading:
            raise Refused('A challenger reads and changes nothing: what it says is its findings.', 403)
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
    person: str = '',
) -> str:
    """The key itself is shown once and never kept. `made_with`: the id of the key this one ends with.
    `person`: whose it is; empty: the owner's."""
    if kind not in KINDS:
        raise Refused(f'A key is for one of: {", ".join(KINDS)}.')
    if person and kind not in ('machine', 'agent'):
        raise Refused("There is one owner, and that key is the owner's.", 403)
    if kind == 'machine' and store.one(
        "SELECT 1 FROM keys WHERE kind = 'machine' AND name = ? AND person != ?", name, person
    ):  # whoever has the name has the sessions that are there
        raise Refused(f'The machine {name} is of somebody else. Choose another name.', 409)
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
        person=person,
    )
    return key


def who_has(store: Store, key: str) -> Who | None:
    row = store.one('SELECT * FROM keys WHERE hash = ? AND revoked = 0', _hash(key))
    if row is None or (row['expires'] and row['expires'] < now()):
        return None
    source = store.one('SELECT * FROM keys WHERE id = ?', row['made_with']) if row['made_with'] else row
    if source is None or source['revoked']:
        return None
    people = _behind(store, source)
    roles = _roles_of_all(store, people)
    if roles is None:
        return None
    if now() - (row['used'] or 0) > 60:
        store.run('UPDATE keys SET used = ? WHERE id = ?', now(), row['id'])
    name = row['name']
    if people and row['kind'] == 'agent' and row['session'] is None:  # what it does carries their name
        name = f'{_name(store, people[0])} ({name})'
    scheduled = store.one(
        'SELECT 1 FROM sessions WHERE id = ? AND schedule IS NOT NULL', row['session']
    )  # fmt: skip
    role = store.one('SELECT role FROM sessions WHERE id = ?', row['session']) if row['session'] else None
    return Who(
        row['kind'], name, row['project'], row['session'], key=row['id'], roles=roles, people=people,
        scheduled=scheduled is not None, reads_only=bool(role) and role['role'] in READ_ONLY,
    )  # fmt: skip


def machine_of(store: Store, machine: str) -> str:
    """Whose machine it is: the id of somebody invited, or empty for the owner's."""
    row = store.one("SELECT person FROM keys WHERE kind = 'machine' AND name = ? LIMIT 1", machine)
    return row['person'] if row else ''


def _behind(store: Store, key: Row) -> tuple[str, ...]:
    """Everybody behind this key beside the owner: whose it is, and for a session Kairos started whoever
    started it and the owner of its machine."""
    ids = [key['person']]
    if key['session'] and (
        one := store.one('SELECT people, machine FROM sessions WHERE id = ?', key['session'])
    ):
        ids += [*one['people'], machine_of(store, one['machine'])]
    return tuple(dict.fromkeys(id for id in ids if id))


def _roles_of_all(store: Store, people: tuple[str, ...]) -> dict[str, str] | None:
    """The projects all of them are in, each with the least that one of them is there. None when one of them
    was let go: then nothing is left."""
    each = []
    for id in people:
        if store.one('SELECT 1 FROM people WHERE id = ? AND ended IS NULL', id) is None:
            return None
        each.append(_roles(store, id))
    shared = set(each[0]).intersection(*each[1:]) if each else set()
    return {one: GUEST if any(roles[one] == GUEST for roles in each) else MEMBER for one in shared}


def _roles(store: Store, person: str) -> dict[str, str]:
    rows = store.all('SELECT project, role FROM members WHERE person = ?', person)
    return {one['project']: one['role'] for one in rows}


def _name(store: Store, person: str) -> str:
    return (store.one('SELECT name FROM people WHERE id = ?', person) or {'name': ''})['name']


def keys_of(store: Store, who: Who) -> list[Row]:
    """The owner sees every key, with whose it is; somebody invited sees their own. `whose` is empty for the
    owner's. `here`: the key they are signed in with now. Keys of sessions and upload addresses end by
    themselves and are not listed."""
    rows = store.all(
        "SELECT k.id, k.kind, k.name, k.project, k.created, k.used, k.person, COALESCE(p.name, '') AS whose"
        ' FROM keys k LEFT JOIN people p ON p.id = k.person'
        ' WHERE k.revoked = 0 AND k.session IS NULL AND k.expires IS NULL ORDER BY k.created'
    )
    theirs = [row for row in rows if who.owner or (who.id and row['person'] == who.id)]
    return [{**row, 'here': row['id'] == who.key} for row in theirs]


def key_for(store: Store, who: Who, kind: str, name: str, project: str | None = None) -> str:
    """Somebody makes a key, and it is theirs. A member makes one for Claude Code; a machine is the owner's to
    let in. One without a project opens all that are theirs, also later ones."""
    if not who.owner:
        if not who.invited or MEMBER not in who.roles.values():
            raise Refused('Only the owner and members of a project make keys.', 403)
        if kind != 'agent':
            who.only_owner('make a key for a machine')
        if project:
            who.may_change(project)
    if kind not in ('machine', 'agent') or not name.strip():
        raise Refused('A key needs a name, and is for a machine or an agent.')
    if who.invited and (len(name) > 60 or not name.isprintable()):
        raise Refused('The name of a key has at most 60 characters: it stands behind yours.')
    return make_key(store, kind, name.strip(), project, person=who.id)


def end_key(store: Store, who: Who, id: str) -> Row | None:
    """The key that ended, if it had not before. The owner ends any, somebody invited their own. The only key
    left that signs the owner in stays: without it nobody could sign in with a key."""
    with store.change():  # two keys ended at the same moment must not both see the other one
        key = store.one('SELECT id, kind, name, person, revoked FROM keys WHERE id = ?', id)
        if not who.owner and not (key and who.invited and key['person'] == who.id):
            raise Refused('That is not a key of yours.', 403)
        if key and key['kind'] == 'owner' and not key['revoked'] and not _another_owner_key(store, id):
            raise Refused(
                'This is your only key to sign in, so it stays. First make another one on the machine of the'
                ' hub, with `kairos key owner recovery`, and sign in with it.',
                409,
            )
        return key if revoke(store, key_id=id) else None


def _another_owner_key(store: Store, id: str) -> bool:
    return bool(
        store.one(
            "SELECT 1 FROM keys WHERE kind = 'owner' AND id != ? AND revoked = 0"
            ' AND (expires IS NULL OR expires > ?)',
            id, now(),
        )
    )  # fmt: skip


def one_spelling(address: str) -> str:
    return address.strip().lower()


def signed_in(store: Store, address: str) -> Who | None:
    """Somebody the owner invited, as they are now: what the owner takes away is gone at the next request."""
    row = store.one('SELECT * FROM people WHERE address = ? AND ended IS NULL', one_spelling(address))
    if row is None:
        return None
    if now() - (row['seen'] or 0) > 60:
        store.run('UPDATE people SET seen = ? WHERE id = ?', now(), row['id'])
    return Who('person', row['name'], id=row['id'], roles=_roles(store, row['id']), people=(row['id'],))


def key_id(store: Store, key: str) -> str:
    return (store.one('SELECT id FROM keys WHERE hash = ?', _hash(key)) or {'id': ''})['id']


def still_good(store: Store, id: str) -> bool:
    return store.one('SELECT id FROM keys WHERE id = ? AND revoked = 0', id) is not None


def revoke(store: Store, *, key_id: str | None = None, session: str | None = None) -> int:
    if session is not None:
        return store.run('UPDATE keys SET revoked = 1 WHERE session = ? AND revoked = 0', session)
    return store.run('UPDATE keys SET revoked = 1 WHERE id = ? AND revoked = 0', key_id)
