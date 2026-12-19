"""Which decisions are the owner's. Plain code: a session says what it faces, and this says who decides.

A project lists its kinds of decision in its settings, and only the owner changes that list. ALWAYS is for
every project, and no setting takes it away. What a session calls unclear goes to the owner. One that names no
kind, or a kind that is not there, did not look: it is asked again.
"""

import re
from typing import Any

from kairos.errors import Refused
from kairos.store import Row

# What never happens without the owner, in any project.
ALWAYS: list[Row] = [
    {'id': 'live', 'name': 'Putting a new version live'},
    {'id': 'money', 'name': 'Spending real money'},
    {'id': 'data', 'name': 'Deleting data'},
    {'id': 'kairos', 'name': 'Installing a new Kairos'},
]

UNCLEAR = 'unclear'

KINDS: list[Row] = [
    {'id': 'product', 'name': 'What the product does or looks like for its users', 'owner': True},
    {'id': 'no-way-back', 'name': 'Something that cannot be undone', 'owner': True},
    {'id': 'done', 'name': 'A change to what "done" means', 'owner': True},
    {'id': 'how', 'name': 'How something is built, behind what users see', 'owner': False},
    {'id': 'work', 'name': 'How the work is split, ordered and handed out', 'owner': False},
]


def check(kinds: Any) -> None:
    if not isinstance(kinds, list) or not all(isinstance(one, dict) for one in kinds):
        raise Refused(
            'The kinds of decision are a list, each with an id, a name and whether the owner decides.'
        )
    ids = [str(one.get('id', '')) for one in kinds]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r'[a-z][a-z0-9-]{0,29}', id) for id in ids):
        raise Refused('Each kind of decision has an id of its own: small letters, digits and dashes.')
    if UNCLEAR in ids:
        raise Refused(f'{UNCLEAR} is what a session says when no kind fits, so it cannot be a kind.')
    if fixed := {one['id'] for one in ALWAYS} & set(ids):
        raise Refused(f"{', '.join(sorted(fixed))} is the owner's in every project, and is not changed here.")
    for one in kinds:
        if set(one) - {'id', 'name', 'owner'}:
            raise Refused('A kind of decision has an id, a name, and owner (true or false).')
        if not isinstance(one.get('name'), str) or not one['name'].strip():
            raise Refused('A kind of decision needs a name.')
        if type(one.get('owner')) is not bool:
            raise Refused("Say for each kind of decision whether it is the owner's: owner is true or false.")


def every(settings: Row) -> list[Row]:
    """All kinds of a project, those that are always the owner's first."""
    return [{**one, 'owner': True, 'always': True} for one in ALWAYS] + [
        {**one, 'always': False} for one in settings['decision_kinds']
    ]


def sort(settings: Row, kind: str) -> tuple[str, str]:
    """The name of the kind, and why the owner decides it; '' when an agent may decide it."""
    kinds = every(settings)
    if kind == UNCLEAR:
        return kind, 'The session could not tell what kind of decision it is.'
    listed = next((one for one in kinds if one['id'] == kind), None)
    if listed is None:
        known = '; '.join(f'{one["id"]} ({one["name"]})' for one in kinds)
        raise Refused(
            f'Say which kind of decision this is. The kinds here: {known}. Only when you looked and none of'
            f' them fits: {UNCLEAR}. Then it goes to the owner.'
        )
    if listed['owner']:
        return listed['name'], f'{listed["name"]}: that is yours to decide.'
    return listed['name'], ''
