"""The questions to the owner as their cards show them (KAI-373): how many tickets wait for each, in which
order they come up, and whether their pictures are of an older commit.

The order: what a session may do, then what holds up the most tickets, then the oldest. News that is only
to be seen is no question: it comes last, and the page puts it apart."""

from kairos import asks, tickets
from kairos.floor.commands import head_of
from kairos.store import Row, Store, now
from kairos.who import Who

SEEN = ['Seen']  # the one answer of what is only news
SETTLES = 120.0  # seconds the machines get to name a commit that was pushed just before the question


def waiting(store: Store, who: Who) -> list[Row]:
    """Every open question this person sees, in the order they come up."""
    rows = asks.waiting(store, who)
    here = {project: _tickets(store, project) for project in {row['project'] for row in rows}}
    cards = [_card(store, row, *here[row['project']]) for row in rows]
    return sorted(cards, key=lambda a: (a['news'], a['kind'] != 'permission', -a['holds'], a['at']))


def _tickets(store: Store, project: str) -> tuple[dict[str, Row], set[str]]:
    rows = store.all('SELECT key, title, branch, blocked_by FROM tickets WHERE project = ?', project)
    return {row['key']: row for row in rows}, tickets.closed_keys(store, project)


def _card(store: Store, ask: Row, every: dict[str, Row], closed: set[str]) -> Row:
    ticket = every.get(ask['ticket'] or '')
    return {
        **ask,
        'ticket_title': ticket['title'] if ticket else '',
        'holds': len(_held_by(ask['ticket'], every, closed)),
        'news': ask['options'] == SEEN,
        'pictures_old': are_old(store, ask, ticket['branch'] if ticket else ''),
    }


def _held_by(key: str | None, every: dict[str, Row], closed: set[str]) -> set[str]:
    """The open tickets that wait for the answer: the question's own, and what waits for that one in turn."""
    held: set[str] = set()
    look = [key] if key in every and key not in closed else []
    while look:
        one = look.pop()
        held.add(one or '')
        look += [k for k, row in every.items() if one in row['blocked_by'] and k not in closed | held]
    return held


def are_old(store: Store, ask: Row, branch: str) -> bool | None:
    """Whether the ticket's branch has left the commit the pictures show, as the machines see it. The machines
    may name a push later than the question comes: for SETTLES seconds the commit they named then is no new
    one. None when there is nothing to compare: no commit, no branch, or no machine that names it."""
    commit = ask['pictures_of']
    if not ask['pictures'] or not commit or not branch:
        return None
    head = head_of(store, ask['project'], branch)
    if not head:
        return None
    if head.startswith(commit):
        return False
    return head != ask['pictures_seen'] or now() - ask['at'] > SETTLES
