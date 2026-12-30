"""The shares of the projects: the owner divides 100% over them. A new project gets an equal part, an
archived one
gives its part back, and the others move in proportion. Who gets the next place is decided in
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


def divide(store: Store, who: Who, told: Any) -> dict[str, float]:
    """The owner divides the whole pie at once: the share of every project that is not archived, 100% in all.
    Only the owner: the pie is theirs to divide. Told whole, so that what the page shows is what is kept."""
    who.only_owner('divide the shares of the projects')
    if type(told) is not dict or any(
        type(s) not in (int, float) or not 0 <= s <= TOTAL for s in told.values()
    ):
        raise Refused('A share is a number from 0 to 100, in percent.')
    if set(told) != set(of(store)):
        raise Refused('The projects changed meanwhile. Look at them again, then divide the work.', 409)
    if abs(sum(told.values()) - TOTAL) > 0.01:
        raise Refused(f'The shares make {sum(told.values()):g}% in all. They must make 100%.')
    with store.change():
        for id, share in told.items():
            store.set('projects', {'id': id}, share=float(share))
    store.tell('', 'projects')
    return of(store)
