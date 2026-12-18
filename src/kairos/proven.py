"""A session closes a ticket: what it says, what the board says and what the machines see must agree.

The rule itself is in `tickets.move`. Here is what happens when it says no: the machines get the time of
one report to see what the session just did, and then it is the owner's to look at.
"""

import time

from kairos import asks, floor, tickets
from kairos.store import Row, Store
from kairos.who import KAIROS, Who

LOOK = 20.0  # a runner reports every fifteen seconds


def move(store: Store, who: Who, project: str, key: str, state: str, why: str = '') -> Row:
    """As `tickets.move`, for a session. May take `LOOK` seconds."""
    until = time.monotonic() + (LOOK if any(m['on'] for m in floor.machines(store)) else 0)
    while True:
        after = store.count
        try:
            return tickets.move(store, who, project, key, state, why)
        except tickets.Unproven as no:
            if (left := until - time.monotonic()) <= 0:
                _tell_owner(store, project, key, no.differs)
                raise
        store.wait(after, left)


def _tell_owner(store: Store, project: str, key: str, differs: str) -> None:
    """Once for each difference. A move of the ticket takes the question away: see `tickets.move`."""
    question = f'A session wants to close {key}, and its work is not all on the main branch. {differs}'
    with store.change():
        if store.one(
            "SELECT 1 FROM asks WHERE project = ? AND ticket = ? AND says = 'unproven' AND question = ?"
            ' AND answered IS NULL', project, key, question,
        ):  # fmt: skip
            return
        tickets.forget_unproven(store, project, key)
        asks.add(
            store, KAIROS, project, question,
            'See what is missing and let it land, or move the ticket yourself if it is right as it is. Until'
            ' you answer, Kairos starts nothing on it by itself.', ['Seen'], key, says='unproven',
        )  # fmt: skip
