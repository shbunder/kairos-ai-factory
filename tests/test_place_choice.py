"""Which place a piece of work takes when more than one fits: the rule itself, and a board of sixty tickets
played through it. A rare place (here the Mac, the only one with `xcodebuild`) is kept for the work that
only it can do while such work waits; then own machines before a place outside them; then the most free
places.
"""

from kairos.floor.place import in_order, kept_places

MAC, NAS = 'mac', 'nas'  # the Mac is the rare place, and the first free one by name
ROOM = {MAC: 2, NAS: 4}
GENERIC = (3, 5, 4, 2, 6)  # hours a ticket that fits either machine takes
RARE = (2, 3, 1)  # hours a ticket that only the Mac can do takes


def test_a_rare_place_is_kept_while_work_that_only_it_can_do_waits() -> None:
    waiting = [{MAC, NAS}, {MAC}]  # a generic ticket, and one that needs the Mac
    kept = kept_places(waiting)
    assert kept == {MAC}
    assert in_order([MAC, NAS], kept, set(), {MAC: 2, NAS: 1}) == [NAS]  # the free Mac is left for it


def test_the_rare_place_is_taken_when_no_work_needs_only_it() -> None:
    assert kept_places([{MAC, NAS}, {MAC, NAS}]) == set()
    assert in_order([MAC, NAS], set(), set(), {MAC: 1, NAS: 1}) == [MAC, NAS]  # first free by name


def test_work_that_fits_only_the_kept_place_still_takes_it() -> None:
    kept = kept_places([{MAC}])
    assert in_order([MAC], kept, set(), {MAC: 1}) == [MAC]  # no other place: it is not left out


def test_own_machines_come_before_a_place_outside_them() -> None:
    free = {'box': 5, 'mac': 1}  # the cloud through the box has the most free places, and still comes last
    assert in_order(['box', 'mac'], set(), {'box'}, free) == ['mac', 'box']


def test_then_the_machine_with_the_most_free_places() -> None:
    assert in_order(['aaa', 'bbb', 'ccc'], set(), set(), {'aaa': 2, 'bbb': 5, 'ccc': 3}) == [
        'bbb',
        'ccc',
        'aaa',
    ]


def board() -> list[tuple[set[str], int]]:
    """Sixty invented tickets in board order, with fixed run times in hours. Forty fit either machine and come
    first; twenty need the Mac and were put on the board after them, as rare work is in practice."""
    generic = [({MAC, NAS}, GENERIC[i % len(GENERIC)]) for i in range(40)]
    rare = [({MAC}, RARE[i % len(RARE)]) for i in range(20)]
    return generic + rare


def play(tickets: list[tuple[set[str], int]], choose) -> float:
    """Hours until every ticket is done: a ticket starts on the first place its rule gives it, in board order,
    and a place that is free starts the next ticket. `choose(fit, waiting, busy)` gives a place or None."""
    queue = list(range(len(tickets)))
    busy: dict[str, list[float]] = {MAC: [], NAS: []}
    now, end = 0.0, 0.0
    while queue:
        started = True
        while started:
            started = False
            waiting = [tickets[i][0] for i in queue]
            for i in queue:
                fit, hours = tickets[i]
                place = choose(fit, waiting, busy)
                if place is not None:
                    busy[place].append(now + hours)
                    end = max(end, now + hours)
                    queue.remove(i)
                    started = True
                    break
        ends = [t for places in busy.values() for t in places if t > now]
        if not ends:
            break
        now = min(ends)
        for places in busy.values():
            places[:] = [t for t in places if t > now]
    return end


def first_free(fit: set[str], waiting: list[set[str]], busy: dict[str, list[float]]) -> str | None:
    """The rule without the rare place: the first machine by name with a free place."""
    return next((m for m in sorted(fit) if len(busy[m]) < ROOM[m]), None)


def the_rule(fit: set[str], waiting: list[set[str]], busy: dict[str, list[float]]) -> str | None:
    kept = kept_places(waiting)
    free = {m: ROOM[m] - len(busy[m]) for m in fit}
    return next((m for m in in_order(sorted(fit), kept, set(), free) if len(busy[m]) < ROOM[m]), None)


def test_a_board_of_sixty_tickets_finishes_clearly_sooner_than_the_first_free_machine() -> None:
    tickets = board()
    assert len(tickets) == 60
    first = play(tickets, first_free)
    rule = play(tickets, the_rule)
    assert rule <= 0.8 * first, (first, rule)  # 49 hours against 37 on this board

    # The gain is the rare place's: with it not kept for the Mac's work, the board finishes much later.
    def without_the_rare_place(fit, waiting, busy):
        free = {m: ROOM[m] - len(busy[m]) for m in fit}
        return next((m for m in in_order(sorted(fit), set(), set(), free) if len(busy[m]) < ROOM[m]), None)

    assert play(tickets, without_the_rare_place) > 0.9 * first
