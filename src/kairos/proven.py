"""A session closes a ticket: what it says, what the board says and what the machines see must agree.

The rule itself is in `tickets.move`. Here is what happens when it says no: the machines are asked to look
again, with what is new on the server. Only a difference that is still there then is the owner's to look at.
"""

import time

from kairos import asks, floor, tickets
from kairos.errors import Refused
from kairos.store import Row, Store
from kairos.who import KAIROS, Who

LOOK = 20.0  # a session waits this long for the machines; what they see later counts for its next try


def move(store: Store, who: Who, project: str, key: str, state: str, why: str = '') -> Row:
    """As `tickets.move`, for a session. May take `LOOK` seconds."""
    looks: list[str] | None = None
    until = time.monotonic() + LOOK
    while True:
        after = store.count
        looked = None if looks is None else floor.looked(store, looks)  # before the try that counts
        try:
            return tickets.move(store, who, project, key, state, why)
        except tickets.Unproven as no:
            if looked:
                raise Refused(f'{no.said} {_tell_owner(store, project, key, no.differs)}', 409) from no
            left = until - time.monotonic()
            if store.over or looked is False or (looks is not None and left <= 0):
                raise Refused(f'{no.said} No machine looked again yet. Try again in a minute.', 409) from no
        if looks is None:
            looks = floor.ask_to_look(store, project, key)
        else:
            store.wait(after, left)


def settle(store: Store) -> None:
    """One round: a question about a difference that is gone goes by itself, and with it what it held up."""
    for ask in store.all("SELECT * FROM asks WHERE says = 'unproven' AND answered IS NULL"):
        with floor.apart(ask['project']), store.change():
            ticket = tickets.get(store, ask['project'], ask['ticket'])
            if not set(ask['differs']) & set(tickets.differences(store, ask['project'], ticket)):
                tickets.forget_unproven(store, ask['project'], ask['ticket'])


def _tell_owner(store: Store, project: str, key: str, differs: dict[str, str]) -> str:
    """Once for each kind of difference on a ticket. Says to the session what the owner knows."""
    with store.change():
        before = store.all(
            "SELECT answered, differs FROM asks WHERE project = ? AND ticket = ? AND says = 'unproven'",
            project,
            key,
        )
        waits = any(one['answered'] is None and set(one['differs']) & set(differs) for one in before)
        answered = {kind for one in before if one['answered'] is not None for kind in one['differs']}
        if not waits and set(differs) - answered:
            tickets.forget_unproven(store, project, key)
            asks.add(
                store, KAIROS, project,
                f'A session wants to close {key}, and its work is not proven to be on the main branch.'
                f' {" ".join(differs.values())}',
                'See what is missing and let it land, or move the ticket yourself if it is right as it is.'
                ' Until you answer, Kairos starts nothing on it by itself. This question goes by itself when'
                ' the difference is gone.', ['Seen'], key, says='unproven', differs=list(differs),
            )  # fmt: skip
            waits = True
    owner = 'was asked' if waits else 'answered about this before'
    return (
        f'A machine looked again just now, and the owner {owner}. Do not try again before that changed.'
        ' If you cannot change it, stop and say so.'
    )
