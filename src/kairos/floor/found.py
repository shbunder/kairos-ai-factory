"""What a session on a schedule found in a place outside the machines, without the factory's tools.

It writes its findings in a fixed form at the end of its last message. The machine that follows it reads them
there and tells them with its own key; the form is that machine's to know. Here they are added as if the
session had added them itself, by the same rules (tickets_write.py): only findings, at the start of the board,
no more than its line says, and none that is open already or was given up. It is text from outside: it is
kept as a finding, and nothing in it is done.
"""

import json
from typing import Any

from kairos import tickets_write
from kairos.errors import Refused
from kairos.floor.shared import _cut_to, _short
from kairos.store import Row, Store
from kairos.who import Who

FIELDS = ('type', 'title', 'body', 'done_when')
TITLE = 300  # signs of a title
TEXT = 20000  # signs of the text of a finding, and of how it is shown
MOST = 20  # findings looked at of one message: a line adds at most 5 (schedule.py)
NOT_READ = 'its machine told its findings in a form Kairos does not know.'
NOTHING_CAME = 'What it found, if anything, did not reach Kairos.'


def hold(store: Store, id: str, told: Any) -> None:
    """What a machine says the last turn of this session holds: findings, or why there are none to read. Only
    the last turn counts, and it is added when the session ends (`settle`)."""
    if type(told) is not dict:
        return
    if 'missing' in told:
        kept: Row = {'missing': _short(' '.join(str(told['missing']).split()))}
    elif not _well_formed(told.get('findings')):
        kept = {'missing': NOT_READ}
    else:
        kept = {'findings': [{name: one[name] for name in FIELDS} for one in told['findings'][:MOST]]}
    store.set('sessions', {'id': id}, handed=json.dumps(kept))


def _well_formed(findings: Any) -> bool:
    return type(findings) is list and all(
        type(one) is dict and all(type(one.get(name)) is str and one[name].strip() for name in FIELDS)
        for one in findings
    )


def settle(store: Store, one: Row, state: str) -> str:
    """The session is over: its findings come on the board, with its name. Answers what did not, and why, in
    words for its line of the schedule; '' when nothing was left out."""
    if one['costed']:  # it worked on its machine, and added what it found itself
        return ''
    kept = json.loads(one['handed'] or '{}')
    if not kept:
        return NOTHING_CAME if state == 'ended' else ''  # one that failed says why itself
    store.set('sessions', {'id': one['id']}, handed='')
    if 'missing' in kept:
        return f'Nothing of it was added: {kept["missing"]}'
    itself = Who('agent', one['name'], one['project'], one['id'], scheduled=True)
    left = []
    for found in kept['findings']:
        title = _cut_to(' '.join(found['title'].split()), TITLE)
        body, done_when = _cut_to(found['body'], TEXT), _cut_to(found['done_when'], TEXT)
        try:
            tickets_write.add(
                store, itself, one['project'], title, type=found['type'], body=body, done_when=done_when
            )
        except Refused as no:
            left.append(f'"{title}" was not added: {no.said}')
    return ' '.join(left)
