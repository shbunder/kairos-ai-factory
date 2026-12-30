"""Bringing material in from files: documents, tickets and pictures a project already has.

A session asks for an address that works for an hour and only takes things in. The files then go there
straight from the disk, so nothing has to pass through a model word by word.
"""

from dataclasses import replace
from typing import Any

from kairos import docs, projects, tickets, tickets_write
from kairos.errors import Refused, missing
from kairos.given import only
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS, Who, make_key, who_has

HOUR = 3600
PICTURES = {'image/png', 'image/jpeg', 'image/webp', 'image/gif'}
LARGEST = 12 * 1024 * 1024


def open_for(store: Store, who: Who, project: str) -> str:
    """The word in the address."""
    who.may_change(project)
    if not who.owner and who.kind != 'agent':  # what comes in there counts as an agent's, not as theirs
        raise Refused('Only the owner and a Claude session bring files in this way.', 403)
    projects.get(store, project)
    return make_key(
        store, 'upload', who.name, project, who.session, expires=now() + HOUR, made_with=who.key or None
    )


def who_brings(store: Store, word: str) -> Who:
    found = who_has(store, word)
    if found is None or found.kind != 'upload':
        raise Refused('That address no longer works. Ask for a new one with the tool upload_address.', 401)
    return replace(found, kind='agent')


def take(store: Store, who: Who, told: Row) -> Row:
    """All or nothing. What is already here stays as it is, so the same files can come twice."""
    project = who.project or ''
    with store.change():
        given = only(told, {'docs': [dict], 'tickets': [dict]})
        shape = {'path': str, 'title': str, 'body': str}
        new_docs = [d for one in given.get('docs', []) if _doc(store, who, project, d := only(one, shape))]
        new_tickets = [
            t for one in given.get('tickets', []) if _ticket(store, who, project, t := only(one, tickets.NEW))
        ]
        for one in new_tickets:  # only now: a ticket may wait for one further on in the list
            if one.get('blocked_by'):
                # By Kairos, as a part of adding it: not everybody who adds a ticket may change one.
                tickets_write.edit(
                    store, KAIROS, project, one['key'], blocked_by=one['blocked_by'], quiet=True
                )
        if new_docs or new_tickets:
            docs_in = projects.counted(len(new_docs), 'document')
            tickets_in = projects.counted(len(new_tickets), 'ticket')
            text = f'Brought in {docs_in} and {tickets_in}'
            tickets.note(store, project, None, 'project', text, who)
    return {'documents': len(new_docs), 'tickets': len(new_tickets)}


def _doc(store: Store, who: Who, project: str, one: dict[str, Any]) -> bool:
    path = one.get('path', '')
    if store.one('SELECT path FROM docs WHERE project = ? AND path = ?', project, path):
        return False
    docs.save(store, who, project, path, one.get('body', ''), one.get('title', ''), quiet=True)
    return True


def _ticket(store: Store, who: Who, project: str, one: dict[str, Any]) -> bool:
    if not one.get('key') or not one.get('title'):
        raise Refused(f'Each ticket needs a key and a title: {str(one)[:120]}')
    if store.one('SELECT key FROM tickets WHERE project = ? AND key = ?', project, one['key']):
        return False
    fields = {k: v for k, v in one.items() if k in tickets.EDITABLE and k not in ('title', 'blocked_by')}
    tickets_write.add(
        store,
        who,
        project,
        one['title'],
        one['key'],
        one.get('state', ''),
        quiet=True,
        history=True,
        **fields,
    )
    return True


def picture(store: Store, who: Who, project: str, name: str, type: str, data: bytes) -> str:
    who.may_change(project)
    projects.get(store, project)
    if type not in PICTURES:
        raise Refused('Only PNG, JPEG, WebP and GIF pictures.')
    if len(data) > LARGEST:
        raise Refused('That picture is larger than 12 MB.')
    id = new_id()
    (store.files / id).write_bytes(data)
    store.add(
        'files', id=id, project=project, name=name or id, type=type, size=len(data), by=who.name, at=now()
    )
    return id


def picture_file(store: Store, who: Who, id: str) -> Row:
    row = store.one('SELECT * FROM files WHERE id = ?', id)
    if row is None:
        raise missing('That file')
    who.may_use(row['project'])
    return row
