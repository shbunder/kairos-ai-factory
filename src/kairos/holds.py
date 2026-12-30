"""What waits for the owner: the one rule, and the owner's name on a ticket (KAI-401).

An open question to the owner about a ticket holds it by itself. While no session has the ticket, Kairos
starts no session on it and no command of its phase (`floor/rules.py`, `floor/phases.py`), whoever asks for
it. The last answer frees it: nobody has to put it in a person's name, or take that name off again.
A question about a look holds as any other does. A session that is at work, or that waits for its own answer,
has the ticket, and goes on as it did. A question about one ticket of a group holds the whole group, by the
first ticket, as that is the one a session or a command starts on (KAI-319).

Not every open card holds a ticket:
- news that is only to be seen asks nothing;
- a permission holds the session that asked for it, not the ticket;
- what Kairos itself asks (a landing that changes a file the owner named, a ticket at its most, a phase
  that is stuck) goes with a rule of its own, which says what it holds back and until when.
"""

import json

from kairos import asks, crew, tickets_group
from kairos.store import Row, Store

SEEN = ['Seen']  # the one answer of what is only news


def open_about(store: Store, project: str, key: str) -> list[Row]:
    """Every question and permission about this ticket that waits for the owner, the oldest first."""
    return [row for row in _open(store, project) if row['ticket'] == key]


def holding(store: Store, project: str) -> dict[str, list[int]]:
    """The tickets that an open question holds, each with the numbers of those questions. The first ticket
    of a group is held by those about each ticket of it."""
    held: dict[str, list[int]] = {}
    leads = tickets_group.leads(store, project)
    for row in _open(store, project):
        if row['kind'] == 'question' and not asks.is_kairos(row):
            for key in dict.fromkeys((row['ticket'], leads.get(row['ticket'], row['ticket']))):
                held.setdefault(key, []).append(row['number'])
    return held


def _open(store: Store, project: str) -> list[Row]:
    return store.all(
        'SELECT * FROM asks WHERE project = ? AND ticket IS NOT NULL AND answered IS NULL'
        " AND kind IN ('question', 'permission') AND options != ? ORDER BY at, rowid",
        project,
        json.dumps(SEEN),
    )


def named(numbers: list[int]) -> str:
    """`question 41`, or `questions 39 and 41`. One from before questions had a number has none to say."""
    known = [str(n) for n in numbers if n]
    if len(known) < len(numbers) or not known:
        return 'a question' if len(numbers) == 1 else f'{len(numbers)} questions'
    if len(known) == 1:
        return f'question {known[0]}'
    return f'questions {", ".join(known[:-1])} and {known[-1]}'


def waits(key: str, numbers: list[int]) -> str:
    """Why nobody starts on a ticket that an open question holds."""
    return f"{key} waits for the owner's answer to {named(numbers)}. Nobody starts on it until then."


def answered(store: Store, ticket: Row) -> float:
    """When the last question about a ticket in the owner's name was answered. 0 while one is open, or when
    none was answered since the name was put there: then the name stands for something else."""
    if ticket['assignee'] != crew.OWNER['id'] or any(
        row['kind'] == 'question' for row in open_about(store, ticket['project'], ticket['key'])
    ):
        return 0.0
    last = store.one(
        "SELECT MAX(answered) AS at FROM asks WHERE project = ? AND ticket = ? AND kind = 'question'"
        ' AND options != ?',
        ticket['project'],
        ticket['key'],
        json.dumps(SEEN),
    )['at']
    return last if last and last >= _given(store, ticket)['at'] else 0.0


def may_take_off(store: Store, ticket: Row) -> bool:
    """Whether the orchestrator may take the owner's name off a ticket: only a name that a session put there,
    and only once the questions about the ticket are answered. A name that a person put there, or of which it
    is not known who did, only a person takes off."""
    given = _given(store, ticket)
    return answered(store, ticket) > 0 and given['speaker'] == 'agent' and not given['invited']


def _given(store: Store, ticket: Row) -> Row:
    """Who gave the ticket to whoever it is for, and when: the last time that changed, else its adding."""
    row = store.one(
        'SELECT speaker, invited, at FROM activity WHERE project = ? AND ticket = ?'
        " AND kind IN ('new', 'assign') ORDER BY id DESC LIMIT 1",
        ticket['project'],
        ticket['key'],
    )
    return row or {'speaker': '', 'invited': '', 'at': 0.0}
