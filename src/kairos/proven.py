"""A session closes a ticket: what it says, what the board says and what the machines see must agree.

The rule itself is in `tickets_move.move`. Here is what happens when it says no: the session hears why at
once, the ticket shows it until the difference is gone, and the machines are asked to look again.
"""

from kairos import landed, tickets, tickets_move
from kairos.errors import Refused
from kairos.floor import machines as floor_machines
from kairos.store import Row, Store
from kairos.who import Who


def move(store: Store, who: Who, project: str, key: str, state: str, why: str = '') -> Row:
    """As `tickets_move.move`, for a session."""
    with store.change():
        try:
            return tickets_move.move(store, who, project, key, state, why)
        except tickets.Unproven as no:  # it says so before anything is written
            if tickets.get(store, project, key)['unproven'].get('why') != no.why:
                _show(store, project, key, {'state': state, 'why': no.why})
                tickets.note(store, project, key, 'unproven', f'Not closed. {no.why}', who, reason=no.why)
            said, tail = no.said, ' If it did not land, let it land first, or stop and say so.'
        except tickets_move.NotSeen as no:  # a sent-back ticket: nothing is written before it is said
            said, tail = no.said, ''
        looks = floor_machines.ask_to_look(store, project)
    again = (
        'The machines that are on were asked to look again: if it just landed, try again in half a minute.'
        if looks
        else 'No machine that is on works with this repository, so nothing newer is known until one does.'
    )
    raise Refused(f'{said} {again}{tail}', 409)


def settle(store: Store) -> None:
    """One round: what a ticket shows follows what the machines see now, and goes when nothing is left."""
    with store.change():
        for ticket in store.all("SELECT * FROM tickets WHERE unproven != '{}'"):
            project, key, shown = ticket['project'], ticket['key'], ticket['unproven']
            try:
                why = ' '.join(landed.differences(store, project, ticket))
            except Refused:  # such as a repository that was taken out: nothing to compare with
                continue
            if why != shown['why']:
                _show(store, project, key, {**shown, 'why': why} if why else {})


def _show(store: Store, project: str, key: str, unproven: Row) -> None:
    store.set('tickets', {'project': project, 'key': key}, unproven=unproven)
    store.tell(project, 'tickets')
