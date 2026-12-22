"""The shares of the projects: the owner divides 100% over them. A new project gets an equal part, an
archived one
gives its part back, and changing one changes the others in proportion. Who gets the next place is decided in
`floor/handout.py`, which reads the shares from here."""

from typing import Any

from kairos.errors import Refused
from kairos.store import Store
from kairos.who import Who

TOTAL = 100.0  # the whole pie, in percent


def of(store: Store) -> dict[str, float]:
    """The share of each project that is not archived. A project that has none yet (one from before shares)
    gets an equal part of what the others do not have, which is all of it when none has one."""
    rows = store.all('SELECT id, share FROM projects WHERE archived = 0 ORDER BY id')
    given = {row['id']: row['share'] for row in rows if row['share'] is not None}
    missing = [row['id'] for row in rows if row['share'] is None]
    if missing:
        rest = max(0.0, TOTAL - sum(given.values()))
        given.update({id: rest / len(missing) for id in missing})
    return {row['id']: given[row['id']] for row in rows}


def give(store: Store, project: str, share: float) -> None:
    """Gives `project` this share, in percent, and moves the others in proportion, so that all of them stay at
    100 in all. When the others are all at 0, they split what is left equally. Written in the caller's
    change."""
    others = {id: s for id, s in of(store).items() if id != project}
    rest, total = TOTAL - share, sum(others.values())
    if others and total > 0:
        new = {id: s * rest / total for id, s in others.items()}
    else:
        new = {id: rest / len(others) for id in others}
    new[project] = share
    for id, value in new.items():
        store.set('projects', {'id': id}, share=value)


def set_by(store: Store, who: Who, project: str, share: Any) -> dict[str, float]:
    """The owner's change of one project's share. Only the owner: the pie is theirs to divide."""
    who.may_use(project)
    who.only_owner('divide the shares of the projects')
    if type(share) not in (int, float) or not 0 <= share <= TOTAL:
        raise Refused('A share is a number from 0 to 100, in percent.')
    if project not in of(store):
        raise Refused(f'The project {project} is archived, or is not there: it has no share.', 409)
    # with one project, any other share would not add up to 100
    if len(of(store)) == 1 and float(share) != TOTAL:
        raise Refused('With one project it has the whole pie: 100%.')
    with store.change():
        give(store, project, float(share))
    store.tell('', 'projects')
    return of(store)
