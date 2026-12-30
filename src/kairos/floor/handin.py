"""One question to a session that stopped without a result (KAI-423): go on, or hand in.

Kairos sees only that no result was handed in. It does not judge the work, and no model does. The session is
asked once, in the conversation it has, since it knows the work: a next one would read it all again. When it
stops without a result again, it ends, and the rule for one that broke off holds (`_broke_off` in rules.py).
"""

from kairos import holds, tickets
from kairos.floor import results
from kairos.floor.rules import _plan_holds
from kairos.floor.scene import Scene
from kairos.floor.shared import _log, leaving, stop_failed
from kairos.floor.words import _tell
from kairos.store import Row, Store
from kairos.who import KAIROS, READ_ONLY

ASKED = 'asked_result'  # the kind of the line on the ticket
WORDS = (
    'You stopped without a result, and no question of yours is open. So Kairos does not know where your'
    ' ticket stands. It asks this once.\n\n'
    '- Is there work left that you can do? Go on with it now, and hand in your result at the end.\n'
    '- Is there none? Hand in your result now, also when it is `failed`.\n'
    '- Did you stop on purpose, because the ticket cannot be met as it is written? That is a good reason to'
    ' stop. Do not build around it: hand in `failed`, with the reason and what you advise.'
)
WITH_TOOL = 'Hand in with `finish`.'
# For a session that has none of the factory's tools: its machine reads the result from its last message.
IN_WORDS = (
    'You have no `finish`: end your last message with your result, on lines of their own. `Result: success`'
    ' or `Result: failed`, then `Summary:` and one sentence, then `Report:` and what was done and how it was'
    ' shown. Kairos reads only that form.'
)


def ask_once(store: Store, one: Row, well: bool) -> bool:
    """Asks a session whose turn is over, and that has no open question, for its result. Whether it did: then
    the session goes on. `well`: its turn did not go wrong, as it does at a limit of its plan."""
    if not well or not _may_be_asked(store, one):
        return False
    in_words = bool(results.told_in_words(store, one['id']))
    text = f'{WORDS}\n\n{IN_WORDS if in_words else WITH_TOOL}'
    store.set('sessions', {'id': one['id']}, asked_result=1)
    _tell(store, one, 'say', text, [])  # for this session only: no next one is told it
    _log(store, one['id'], KAIROS.name, text, KAIROS.name)
    said = f'The {one["role"]} stopped without a result. Kairos asked it once to go on, or to hand one in.'
    tickets.note(store, one['project'], one['ticket'], ASKED, said, KAIROS, role=one['role'])
    return True


def _may_be_asked(store: Store, one: Row) -> bool:
    # The orchestrator is on no ticket, and `heard` asks of no session that is over.
    if not (one['ours'] and one['project'] and one['ticket']) or one['asked_result']:
        return False
    if one['role'] in READ_ONLY or one['schedule'] is not None or one['crossed']:
        return False
    if leaving(store, one['id']) or stop_failed(store, one['id']) or results.handed_in(store, one['id']):
        return False
    here = Scene(store, one['project'])
    ticket = tickets.get(store, one['project'], one['ticket'])
    if ticket['session'] != one['id'] or here.column.get(ticket['state']) == 'closed':
        return False  # nothing to go on with: one that works outside its machine keeps a closed ticket
    # What holds back other words of Kairos: an open question about the ticket, and the Claude plan.
    return not holds.holding(store, one['project']).get(one['ticket']) and _plan_holds(here, None) is None
