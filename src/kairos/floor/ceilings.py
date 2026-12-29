"""The limits on sessions: per day, per ticket, and what a session has used up."""

from kairos import asks, decisions, holds, projects, tickets, tickets_group
from kairos.errors import Refused
from kairos.floor.rules import RAISE_TICKET, TAKE_UP, _takes_up
from kairos.floor.scene import _day_full, _ticket_full
from kairos.floor.shared import DAY, RAISE, TICKET_ANSWERS, _log, apart
from kairos.floor.words import _last_words
from kairos.store import Row, Store, now
from kairos.who import KAIROS, Who


def _minutes(n: int) -> str:
    return projects.counted(n, 'minute')


def used_up(one: Row) -> str:
    """Which of its limits a session on a schedule reached, in words. The minutes count from its start, also
    while it waits for somebody. What it costs is known only when a turn of it is over."""
    most = one['most']
    if most.get('reached'):
        return most['reached']
    if now() - one['started'] >= most['minutes'] * 60:
        return _minutes(most['minutes'])
    if most['cost'] and one['cost'] >= most['cost']:
        return f'${most["cost"]:g} at API prices'
    return ''


def reaches_limit(store: Store, one: Row, reached: str) -> None:
    """It is kept, so that what happened says it once the session is over."""
    with store.change():
        store.set('sessions', {'id': one['id']}, most={**one['most'], 'reached': reached})
        _log(store, one['id'], 'trouble', f'It reached its limit of {reached}, so Kairos stops it.')
    store.tell(one['project'], 'sessions')


def _check_day(store: Store, project: str) -> None:
    """Whoever asks, also the owner: past the day's number no session starts, or wakes up after its end."""
    if full := _day_full(store, project):
        raise Refused(f'{full} {RAISE}', 409)


def _check_room(store: Store, who: Who, one: Row) -> None:
    """Waking a session is a start on its ticket, which an open question may hold (holds.py). That is no
    reason of `room_reason`: an answer that wakes nobody for it is kept, not taken back."""
    if numbers := holds.holding(store, one['project']).get(one['ticket'] or ''):
        raise Refused(holds.waits(one['ticket'], numbers), 409)
    if why := room_reason(store, who, one):
        raise Refused(why, 409)


def room_reason(store: Store, who: Who, one: Row) -> str:
    """Why a session that wakes up may not start now, '' when it may. A builder that wakes up is a builder
    start: at its ticket's most it waits. Stop holds it for the owner or the orchestrator to take up, and a
    review or a landing that wakes up always goes on."""
    project, key = one['project'], one['ticket']
    if not key or one['role'] not in tickets.builder_roles(projects.get(store, project)['settings']):
        return ''
    full = tickets.at_ceiling(store, project)
    for each in tickets_group.keys_of(store, project, key):  # a builder of a group builds all of them
        stopped = tickets.get(store, project, each)['stopped']
        if each in full and not (stopped and _takes_up(store, who)):
            return f'{_ticket_full(store, project, each)} {TAKE_UP if stopped else RAISE_TICKET}'
    return ''


def tell_ceilings(store: Store) -> None:
    """One round, for each project. A ticket at its most that needs a builder again gets one question for the
    owner, until the owner answers it: Go on or Stop. A day that is full gets one, once a day. A question that
    no longer holds is taken away, so that no message says that nothing starts when something does."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        project = row['id']
        with apart(project):
            settings = projects.get(store, project)['settings']
            wanted = [
                key
                for key in tickets.held_back(store, project)
                if _needs_builder(store, project, settings, key)
            ]
            for ask in _open_asks(store, project, 'ticket_full'):
                if ask['ticket'] not in wanted or list(ask['options']) != TICKET_ANSWERS:
                    _take_away(store, project, ask)
            for key in wanted:
                _ask_room(store, project, settings, key)
            if full := _day_full(store, project):
                _tell_day(store, project, settings, full)
            else:
                for ask in _open_asks(store, project, 'day_full'):
                    _take_away(store, project, ask)


def _needs_builder(store: Store, project: str, settings: Row, key: str) -> bool:
    """A held-back ticket that is not stopped (the owner has said so already) and not waiting for another."""
    one = tickets.get(store, project, key)
    return not one['stopped'] and not tickets.open_blockers(store, project, one)


def _open_asks(store: Store, project: str, says: str) -> list[Row]:
    """The questions of Kairos of this kind that the owner has not answered."""
    return store.all(
        "SELECT * FROM asks WHERE project = ? AND says = ? AND kind = 'question' AND answered IS NULL",
        project,
        says,
    )


def _take_away(store: Store, project: str, ask: Row) -> None:
    """Nothing is answered for it: the card is gone, and so is what it said."""
    store.run('DELETE FROM asks WHERE id = ?', ask['id'])
    store.tell(project, 'asks')


def _ask_room(store: Store, project: str, settings: Row, key: str) -> None:
    """Asks the owner once about a ticket at its most: Go on gives it room for as many builder starts as the
    project's most, on this ticket alone; Stop leaves it where it stands."""
    if store.one(
        "SELECT 1 FROM asks WHERE project = ? AND ticket = ? AND says = 'ticket_full' AND answered IS NULL",
        project,
        key,
    ):
        return
    had = tickets.at_ceiling(store, project)[key]
    most = settings['builder_starts_per_ticket']
    asks.add(
        store, KAIROS, project,
        f'{key} had {projects.counted(had, "builder start")}, the most it may have. Go on, or stop?',
        _last_words(store, project, key),
        TICKET_ANSWERS, key, says='ticket_full',
        explains=[
            f'It may have {most} more builder starts, on this ticket alone.',
            'It stays as it is, with its work, until you or the orchestrator take it up.',
        ],
    )  # fmt: skip
    decisions.by_rule(
        store,
        project,
        'builder_starts_per_ticket',
        'The ceiling on builder starts for one ticket',
        'Nothing more starts on it until the owner says Go on or Stop',
        f'{key} had {had} builder starts',
        key,
    )


def _tell_day(store: Store, project: str, settings: Row, full: str) -> None:
    """Once a day that the day is full, and again once the owner raised the number and that is reached too."""
    mark = f'day at {settings["sessions_per_day"]}'
    if store.one(
        'SELECT 1 FROM marks WHERE project = ? AND name = ? AND value > ?', project, mark, now() - DAY
    ):
        return
    with store.change():
        store.put('marks', ('project', 'name'), project=project, name=mark, value=now())
        asks.add(
            store, KAIROS, project, f'{full} Nothing more starts until older ones are a day old.',
            'See what its sessions said before you let it go on. To let it, raise the number in the project'
            ' settings.', ['Seen'], None, says='day_full',
        )  # fmt: skip
        decisions.by_rule(
            store,
            project,
            'sessions_per_day',
            'The ceiling on sessions in a day',
            'Nothing more starts until older ones are a day old',
            full,
            None,
        )
