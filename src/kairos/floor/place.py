"""Places: which machine or place a session goes to, and how full each machine is.

The order, the first step that decides it stands: asked for by hand on a named machine; else, on a ticket
whose last session ended without a result, the machine where the work it left stands (`_left_on`); else, for
a worker on a ticket that the owner allowed outside the machines (`cloud`), work that stands on one machine
only goes there if that machine has every need, a ticket the owner will have to look at, that needs `machine`
or what the place outside lacks, or that failed to start there twice takes a machine, and every other one
goes to the place outside, while it has a free place (`_place_for`). Else a machine that fits (on, takes the
project's repository, has the agent and every need of the ticket); a machine kept for open work that only it
can do, and that Kairos would start there by itself, is left to that work (rules.py, `_kept_for`); a machine
that runs the agent itself before one that runs it outside; then the most free places, a tie in name order.
The orchestrator, a challenge and a session on the Horae need the factory's tools, so they take a machine that
runs its own program, never a place outside one. Only a job of the catalogue that does not read the board goes
outside as a ticket does: its findings are in its last message (found.py).
Each choice and each wait is one sentence on the ticket. The guide says the same in docs/how-it-works.md,
*Where work runs*. Tests: tests/test_place_choice.py, tests/test_where_runs.py, tests/test_cloud_first.py.
"""

from collections.abc import Callable
from dataclasses import replace

from kairos import asks, catalogue, crew, hearing, needs, projects, tickets, tickets_group
from kairos.errors import Refused
from kairos.floor import results
from kairos.floor.machines import has_answered, machines, one_machine
from kairos.floor.scene import Reason, Scene, Wish, _agent_full, _room, _takes, outside_has
from kairos.floor.shared import MISSING, OVER, apart, is_lead
from kairos.floor.words import _worker
from kairos.store import Row, Store, now
from kairos.who import KAIROS, Who


def _placed(store: Store, one: Row, every: list[Row]) -> Row:
    """A session as the page shows it: where it runs, and its cost, which is None (not known) when the place
    outside its machine gives none."""
    cost = one['cost'] if one.get('costed', 1) else None
    return {**one, 'place': _where_it_runs(store, one, every), 'cost': cost}


def _pick_machine(store: Store, settings: Row, wish: str, role: str) -> str:
    """For the orchestrator, which needs no place and works on no repository of its own: the machine with the
    most free places, as a worker's choice goes (see `in_order`)."""
    able, why = _able_machines(machines(store), settings, wish, role)
    if why:
        raise Refused(why, 409)
    free = {m['id']: _free(store, m['id']) for m in able}
    return in_order([m['id'] for m in able], set(), set(), free)[0]


def kept_places(needs_of_work: list[set[str]]) -> set[str]:
    """The places that open work needs and only it can do: each piece of work that fits one place alone keeps
    that place. Pure, so the rule is tested as it is used."""
    return {next(iter(able)) for able in needs_of_work if len(able) == 1}


def in_order(takes: list[str], kept: set[str], far: set[str], free: dict[str, int]) -> list[str]:
    """The places a ticket may take, first to last. A place kept for work that only it can do is left out,
    unless that leaves none. Then own machines before a place outside them (`far`: the agent works outside),
    then the machine with the most free places. Ties keep the order given."""
    alt = [m for m in takes if m not in kept] or list(takes)
    return sorted(alt, key=lambda m: (m in far, -free[m]))


def _needs_tools(settings: Row, role: str, scheduled: bool = False) -> bool:
    """Whether a session needs the factory's tools, so that it runs on its machine with that machine's own
    program and never in a place outside it: the orchestrator, a challenge, and a session on a schedule on a
    machine. A place outside has none of the factory's tools, and a challenger reads its files through a
    server that its runner starts on the machine. A job that may do without them went outside before this is
    asked (`_place_for`)."""
    return scheduled or role == crew.CHALLENGER or crew.agent(settings, role)['lead']


def _has(machine: Row, words: tuple[str, ...]) -> bool:
    """Whether this machine has every need. A runner from before needs says none, so it has none."""
    return set(words) <= set(machine['report'].get('has') or [])


def _still_asked(every: list[Row], words: tuple[str, ...]) -> bool:
    """Whether a machine that is on has not said yet whether it has these needs: it hears a new word in the
    answer to one report, and answers in the next."""
    return any(m['on'] and not has_answered(m, words) for m in every)


def _asked_text(words: tuple[str, ...]) -> str:
    return (
        f'The machines are being asked whether they have {_said_needs(words)}: the ticket can start when one'
        ' does.'
    )


def _said_needs(words: tuple[str, ...]) -> str:
    """The needs in words: `docker`, `docker and linux`, `a, b and c`."""
    return ' and '.join(words) if len(words) <= 2 else f'{", ".join(words[:-1])} and {words[-1]}'


def _able_machines(
    every: list[Row],
    settings: Row,
    wish: str,
    role: str,
    scheduled: bool = False,
    words: tuple[str, ...] = (),
    own: bool = False,
) -> tuple[list[Row], str]:
    """The one asked for, else any that is on. Else why there is none. Only a machine that has every need of
    `words` counts: work never starts where a need is missing. `own`: see `_agent_on`."""
    if words and not any(_has(m, words) for m in every):
        if _still_asked(every, words):
            return [], _asked_text(words)
        return [], f'No machine has {_said_needs(words)}: the ticket can start when one does.'
    if not wish:
        return _any_machine(every, settings, role, scheduled, words, own)
    return _named_machine(every, settings, wish, role, scheduled, words, own)


def _any_machine(
    every: list[Row], settings: Row, role: str, scheduled: bool, words: tuple[str, ...], own: bool
) -> tuple[list[Row], str]:
    """Any machine that is on, has the agent and every need. Else why there is none."""
    fit = [m for m in every if _has(m, words)]
    able = [m for m in fit if m['on'] and not _agent_on(m, settings, role, scheduled, own)[1]]
    free = [m for m in able if not m['installing']]
    if free:
        return free, ''
    if able:  # every one of them is under an install: the work waits for it
        return [], _installing_text(able[0]['name'])
    agent = crew.program(settings, role)
    outside = next((m for m in fit if m['on'] and _far(m, agent)), None)
    if outside and _needs_tools(settings, role, scheduled):  # the only program is outside the machine
        return [], _no_tools(role, outside['report']['where'][agent]['place'])
    if own and any(m['on'] for m in fit):
        return (
            [],
            'No machine that is on and fits has a program that works on it: its runner.toml says which.',
        )
    if words:
        return [], f'No machine that is on has {_said_needs(words)}: the ticket can start when one is.'
    return [], f'No machine with {agent} is on: the ticket can start when one is.'


def _named_machine(
    every: list[Row],
    settings: Row,
    name: str,
    role: str,
    scheduled: bool,
    words: tuple[str, ...],
    own: bool,
) -> tuple[list[Row], str]:
    """The one machine asked for: it must exist, have every need, be on, and have the agent."""
    chosen = next((m for m in every if m['id'] == name), None)
    if chosen is None:
        return [], f'The machine {name} does not exist. Choose another one in the project settings.'
    if not _has(chosen, words):
        return [], f'{chosen["name"]} does not have {_said_needs(words)}: it can start on a machine that has.'
    if not chosen['on']:
        return [], f'{chosen["name"]} is off: the ticket can start when it is on.'
    if chosen['installing']:
        return [], _installing_text(chosen['name'])
    why = _agent_on(chosen, settings, role, scheduled, own)[1]
    return ([], why) if why else ([chosen], '')


def _installing_text(name: str) -> str:
    return (
        f'{name} is being installed, so nothing new starts there: the install waits for the sessions at work'
        ' there to finish, then switches. The ticket can start when it is done.'
    )


def _far(machine: Row, agent: str) -> bool:
    """Whether this agent works outside the machine. A runner that does not say so, as an older one, does not:
    its machine shows as it did before."""
    return bool(machine['report'].get('where', {}).get(agent, {}).get('far'))


def _agent_on(
    machine: Row, settings: Row, role: str, scheduled: bool = False, own: bool = False
) -> tuple[str, str]:
    """The coding agent a session of this role runs on that machine, and why it cannot, when it cannot. Work
    that needs the factory's tools (see `_needs_tools`) runs the machine's own program where the project's
    agent works only outside the machine. `own`: a rule sends this work to a machine, and its agent works only
    outside them (see `_takes_own`), so it runs the machine's own program, whatever else is there."""
    tools = _needs_tools(settings, role, scheduled)
    agent = crew.program(settings, role)
    offered = machine['report'].get('agents', [])
    if own or (tools and _far(machine, agent)):
        agent = next((one for one in offered if not _far(machine, one)), agent)
    if own and (agent not in offered or _far(machine, agent)):
        return agent, f'{machine["name"]} has no program that works on it: see its runner.toml.'
    if agent not in offered:
        return agent, f'{machine["name"]} does not have {agent}. Install it there, or choose another machine.'
    if tools and _far(machine, agent):
        return agent, _no_tools(role, machine['report']['where'][agent]['place'])
    return agent, ''


def _no_tools(role: str, place: str) -> str:
    """Why work that needs the factory's tools cannot go to a place outside the machine."""
    return (
        f"{_who_needs_tools(role)} needs the factory's tools, and {place} has none. Choose a machine"
        ' with another program for the project.'
    )


def _who_needs_tools(role: str) -> str:
    if role == crew.CHALLENGER:
        return 'A challenge'
    return 'The orchestrator' if role == crew.ORCHESTRATOR else 'A session on a schedule'


def _running_agent(store: Store, one: Row, settings: Row) -> str:
    """The coding agent a session of the factory runs on: the one it started with, else its machine's own."""
    if one.get('agent'):
        return one['agent']
    found = next((m for m in machines(store) if m['id'] == one['machine']), None)
    return (
        _agent_on(found, settings, one['role'], _scheduled(one))[0]
        if found
        else crew.program(settings, one['role'])
    )


def _scheduled(one: Row) -> bool:
    return one.get('schedule') is not None


def _where_it_runs(store: Store, one: Row, every: list[Row]) -> str:
    """Where a session of the factory works, in words the page shows as they are: the place outside its
    machine and the machine it goes through. '' when it works on the machine itself."""
    found = next((m for m in every if m['id'] == one['machine']), None)
    if not (one['ours'] and one['role'] and one['project'] and found):
        return ''
    agent = (
        one.get('agent')
        or _agent_on(found, projects.get(store, one['project'])['settings'], one['role'], _scheduled(one))[0]
    )
    if not _far(found, agent):
        return ''
    return f'{found["report"]["where"][agent]["place"]}, through {found["name"]}'


def let_on(store: Store, name: str) -> None:
    """Held sessions go on, the longest held first, as far as there are places. Until then their messages
    stay here, and a permission they were given is not passed on."""
    with store.change():
        held = store.all(
            "SELECT id, project, lead_of FROM sessions WHERE machine = ? AND state = 'held'"
            ' ORDER BY updated, rowid',
            name,
        )
        for one in held:
            room, at_work, _, _ = _room(store, name)
            if at_work >= room and not is_lead(one):
                continue
            # Without a message, or with an answer its program still waits for, it is in the middle of its
            # turn, and hears that it may go on.
            hears = hearing.waits(store, one['id']) and not asks.unheard(store, one['id'])
            back = {'state': 'starting'} if hears else {'state': 'working', 'at_work': now()}
            store.set('sessions', {'id': one['id']}, **back, updated=now())
            store.tell(one['project'], 'sessions')


def _check_agent(store: Store, project: str, role: str) -> None:
    """Whoever asks: an agent has no more sessions at once than the owner said."""
    settings = projects.get(store, project)['settings']
    crew.check_worker(settings, role)  # one that was a worker wakes up no more
    if full := _agent_full(store, project, settings, role):
        raise Refused(full, 409)


def _place(here: Scene, wish: Wish) -> tuple[str, Reason | None, str]:
    """The machine this session goes to, why none, and the one sentence on the ticket that says the choice."""
    place, _, reason, choice = _place_at(here, wish)
    return place, reason, choice


def _place_at(here: Scene, wish: Wish) -> tuple[str, str, Reason | None, str]:
    """`_place`, with the coding agent the session runs on: its machine's own, or the one outside it."""
    scheduled = wish.line is not None
    key = '' if scheduled else wish.ticket.get('key') or ''
    branch = (wish.ticket.get('branch') or '') if key else ''
    line = wish.line['id'] if wish.line is not None and catalogue.may_go_outside(wish.line) else ''
    return here.once(
        _place_for, here, wish.machine, wish.role, scheduled, _needs_of(here, wish), key, branch, line
    )


def _needs_of(here: Scene, wish: Wish) -> tuple[str, ...]:
    """What the machine of a session must have: the needs of its ticket, or of the job of its line."""
    if wish.line is not None:
        return catalogue.needs_of(wish.line)
    if not wish.ticket.get('key'):
        return ()
    return tuple(needs.of(here.settings, wish.ticket))


def _free(store: Store, name: str) -> int:
    """The places a machine has free: its places, less the sessions at work or held there."""
    room, at_work, held, _ = _room(store, name)
    return room - at_work - held


def only_place(here: Scene, role: str, words: tuple[str, ...]) -> set[str]:
    """The one machine of all that this work fits: it has the needs, takes the repository, and has the agent.
    Empty when more fit, when none does, and when the agent works outside it: then no place of it is taken."""
    own = _takes_own(here, role)
    on = {m['id']: _agent_on(m, here.settings, role, own=own) for m in here.machines}
    able = {
        m['id']: on[m['id']][0]
        for m in here.machines
        if _has(m, words) and _takes(m, here.project['repo']) and not on[m['id']][1]
    }
    return {
        m['id'] for m in here.machines if m['id'] in kept_places([set(able)]) and not _far(m, able[m['id']])
    }


# Which places are kept, by the rules on what Kairos starts. Those stand in rules.py, above this part, which
# asks this part for a place: so rules.py gives its answer here (`keep_by`), and this part imports nothing.
_keeps: list[Callable[[Scene], set[str]]] = []


def keep_by(rule: Callable[[Scene], set[str]]) -> Callable[[Scene], set[str]]:
    _keeps[:] = [rule]
    return rule


def _kept_now(here: Scene) -> set[str]:
    """The machines kept for open work that only they can do, and that Kairos would start there."""
    return {name for rule in _keeps for name in rule(here)}


def _chosen(place: Row, takes: list[Row], left: set[str], words: tuple[str, ...], asked: bool) -> str:
    """The one sentence on the ticket that says where it runs, and why, in plain words."""
    name = place['name']
    if asked:
        return f'Runs on {name}: it was asked for.'
    if words:
        return f'Runs on {name}: it needs {_said_needs(words)}.'
    if held := [m['name'] for m in takes if m['id'] in left]:
        return f'Runs on {name}: {", ".join(held)} is kept for work that only it can do.'
    if len(takes) > 1:
        return f'Runs on {name}: it has the most free places.'
    return f'Runs on {name}: it is the only one that is on and takes this.'


def _outside_sentence(place: Row, agent: str) -> str:
    """The sentence on the ticket for a session that runs in a place outside its machine."""
    return f'Runs in {place["report"]["where"][agent]["place"]}, through {place["name"]}.'


def _may_outside(settings: Row, role: str, scheduled: bool, machine: str) -> bool:
    """Whether this session may work in a place outside a machine, which it then takes first: a worker
    the owner allowed it (`cloud` in its settings), on a ticket or a job of the catalogue, asked for no
    machine. The orchestrator, a challenge and any other session on a schedule (`scheduled`) need the
    factory's tools, which such a place does not have."""
    if machine or scheduled or role == crew.CHALLENGER or crew.agent(settings, role)['lead']:
        return False
    return bool(crew.agent(settings, role)['cloud'])


def _outside_agent(machine: Row) -> str:
    """The coding agent of this machine that works outside it, if it offers one; else ''."""
    return next((a for a in machine['report'].get('agents', []) if _far(machine, a)), '')


def _offers(here: Scene) -> list[tuple[Row, str]]:
    """Each machine that is on, not under an install, takes the project, and offers a place outside it: with
    the coding agent that works there."""
    offers = [(m, _outside_agent(m)) for m in here.machines if m['on'] and not m['installing']]
    return [(m, a) for m, a in offers if a and _takes(m, here.project['repo'])]


def _outside_place(here: Scene, offers: list[tuple[Row, str]]) -> tuple[str, str, str, str]:
    """The first of these machines, in name order, whose place outside it has a free place: (machine, agent,
    '', sentence). Else (`'', '', why, '')`: why none is taken, in plain words, or '' when none is there."""
    if not offers:
        return '', '', '', ''
    for machine, agent in offers:
        if here.outside_free(agent) > 0:
            where = machine['report']['where'][agent]['place']
            return (
                machine['id'],
                agent,
                '',
                f'Runs in {where}, through {machine["name"]}: work goes there first.',
            )
    machine, agent = offers[0]
    where = machine['report']['where'][agent]['place']
    room = here.outside_room
    full = f'all {room} places there are taken' if room else 'the owner gave it no places'
    return '', '', f'{where} is full: {full}.', ''


def _on_a_machine(
    here: Scene,
    offers: list[tuple[Row, str]],
    fit: list[tuple[Row, str]],
    words: tuple[str, ...],
    key: str,
    branch: str,
    line: str = '',
) -> tuple[str, str]:
    """Why this work takes a machine and not a place outside the machines, in words for the ticket, with the
    one machine it must take, if any. ('', '') when it may go outside."""
    where = offers[0][0]['report']['where'][offers[0][1]]['place'] if offers else ''
    held = held_on(here.store, here.id, branch)
    holder = next((m for m in here.machines if m['id'] == held), None)
    if holder and _has(holder, words):
        return held, f'its work that is in no commit or not pushed stands on {holder["name"]}'
    if holder and any(_has(m, words) for m in here.machines):
        return '', (
            f'it needs {_said_needs(words)}, and {holder["name"]}, where its work that is in no commit or'
            ' not pushed stands, does not have all of it'
        )
    if offers and (home := _kept_home(here, key, where)):
        return '', home
    if offers and not fit:
        return '', f'it needs {_said_needs(words)}, and {where} does not have all of it'
    far = {a for _, a in fit}
    if any(
        failed_outside(here.store, here.id, k, far, line) >= CLOUD_TRIES for k in _all_of(here, key) or ['']
    ):
        where = fit[0][0]['report']['where'][fit[0][1]]['place']
        return '', f'it failed to start in {where} {CLOUD_TRIES} times'
    return '', ''


def _kept_home(here: Scene, key: str, where: str) -> str:
    """Why the ticket says that its workers run on a machine, never in `where` outside them, in words for
    the ticket; '' when it does not. The owner will have to look at how it came out (`look`,
    KAI-373), a step after its agent asks a person how it looks (KAI-378), or its needs have the word
    `machine`: it has to ask the owner (KAI-397). A session outside has none of the factory's tools, so it can
    do neither. One ticket of a group says it for all of it."""
    group = [tickets.get(here.store, here.id, one) for one in _all_of(here, key)]
    if any(one['look'] or projects.look_after(here.settings, one) for one in group):
        return f'the owner will have to look at it, and a session in {where} cannot ask or hand in pictures'
    if any(needs.on_machine(here.settings, one) for one in group):
        return f'it needs a machine, because it has to ask the owner, and a session in {where} cannot'
    return ''


def _all_of(here: Scene, key: str) -> list[str]:
    """The tickets a session on this one works on: the whole of a group, or itself. None for no ticket."""
    return tickets_group.keys_of(here.store, here.id, key) if key else []


CLOUD_TRIES = 2  # starts outside the machines that fail for one ticket or job, before it goes to a machine
LINE_LOOKS = 90 * 86400.0  # seconds: a job comes back for ever, so its older failed starts count no more


def failed_outside(store: Store, project: str, key: str, far: set[str], line: str = '') -> int:
    """How many starts of a session on this ticket, or of this line of the schedule, failed in a place outside
    the machines. A session that began there has an address, which its runner tells as soon as it knows it;
    one that failed without an address never began. Its state before does not tell: its runner says that it
    works when it passes the first words on, before the start itself. A line comes back for ever, so of one
    only the failures of the last LINE_LOOKS count."""
    if not (key or line) or not far:
        return 0
    marks = ', '.join('?' * len(far))
    row = store.one(
        f'SELECT COUNT(*) AS n FROM sessions WHERE project = ? AND {"schedule" if line else "ticket"} = ?'  # noqa: S608
        ' AND ours = 1 AND started > ?'
        f" AND state = 'failed' AND address = '' AND agent IN ({marks})",
        project,
        line or key,
        now() - LINE_LOOKS if line else 0,
        *sorted(far),
    )
    return (row or {})['n']


def broke_off(store: Store, project: str, key: str) -> Row | None:
    """The last session on this ticket, when it is over and handed in no result: it may have left work behind.
    Not one whose machine lacked a program: that one was told to push what it had."""
    last = store.one(
        'SELECT s.role, s.machine, s.state, s.failed_for, r.outcome FROM sessions s'
        ' LEFT JOIN results r ON r.session = s.id WHERE s.project = ? AND s.ticket = ? AND s.ours = 1'
        ' ORDER BY s.started DESC, s.rowid DESC LIMIT 1',
        project,
        key,
    )
    if last is None or last['state'] not in OVER or last['failed_for'] == MISSING:
        return None
    return None if last['outcome'] in results.HANDED else last


def _left_on(here: Scene, key: str, branch: str, words: tuple[str, ...]) -> str:
    """The machine where the work stands that a session left behind when it ended without a result (KAI-418).
    '' when there is none, or when that machine lacks a need of the ticket. Its own machine goes before
    another that has older work of the branch."""
    last = broke_off(here.store, here.id, key) if key else None
    if last is None:
        return ''
    held = _held_by(here.store, here.id, branch)
    able = [m['id'] for m in here.machines if m['id'] in held and _has(m, words)]
    return last['machine'] if last['machine'] in able else next(iter(able), '')


def held_on(store: Store, project: str, branch: str) -> str:
    """The machine where the work of this branch stands and nowhere else: changes in no commit, or commits
    that are not on the repository's server. '' when there is none."""
    return next(iter(_held_by(store, project, branch)), '')


def _held_by(store: Store, project: str, branch: str) -> list[str]:
    """Every machine that has work of this branch which is not on the server, in name order."""
    if not branch:
        return []
    held = []
    for row in store.all(
        'SELECT machine, data FROM branches WHERE project = ? AND name = ? ORDER BY machine', project, branch
    ):
        data = row['data']
        if data.get('gone'):
            continue
        if data.get('dirty') or (data.get('ahead') and not data.get('pushed') and not data.get('landed')):
            held.append(row['machine'])
    return held


def _place_for(
    here: Scene,
    machine: str,
    role: str,
    scheduled: bool,
    words: tuple[str, ...],
    key: str = '',
    branch: str = '',
    line: str = '',
) -> tuple[str, str, Reason | None, str]:
    """Where a session goes, and with which agent. The first that decides it stands (2 to 4: `_sorted`):
    1. A session that may not work outside the machines (`_may_outside`) takes a machine, as it always did.
       A ticket the owner will have to look at, or that needs `machine`, runs that machine's own program there
       (`_kept_home`). Work that a session left when it ended without a result decides which (`_left_on`).
    2. Work that stands on one machine only (`held_on`) goes to that machine. When that machine lacks a need
       of the ticket, it goes to a machine that has it, if there is one.
    3. A ticket the owner will have to look at, that needs `machine` or what no place outside has, or that
       failed to start there CLOUD_TRIES times, takes a machine that has what it needs.
    4. Every other one goes to a place outside the machines, while it has a free place.
    5. When it has none, or no machine offers one, a machine with a free place, at once.
    On a machine, 2, 3 and 5 run the machine's own program.
    The sentence on the ticket says why it runs where it runs, and a wait says why it waits.
    `line`: the id of a line of the schedule whose job may go outside as a ticket does; '' for any other."""
    if not _may_outside(here.settings, role, scheduled and not line, machine):
        program = crew.program(here.settings, role)
        far = next((m['report']['where'][program]['place'] for m in here.machines if _far(m, program)), '')
        # Its program works only outside: on a machine it runs the machine's own.
        home = _kept_home(here, key, far) if far else ''
        # With a program that works outside, and no need of a machine, no folder of a machine is used.
        reads = role == crew.CHALLENGER
        left = '' if machine or reads or (far and not home) else _left_on(here, key, branch, words)
        if left:
            return _where_left(here, left, role, scheduled, words, bool(home))
        if home:
            return _own_place(here, machine, role, scheduled, words, home, True)
        return _own_place(here, machine, role, scheduled, words)
    held, because, (out, agent, why, sentence) = _sorted(here, words, key, branch, line)
    if out:
        return out, agent, None, sentence
    place, agent, reason, text = _own_place(
        here, held, role, scheduled, words, because, _takes_own(here, role)
    )
    if because or place:
        return place, agent, reason, f'{text} {why}'.rstrip()
    return '', '', _said_more(reason, why or NOT_OFFERED), ''


NOT_OFFERED = 'No machine offers a place outside it: its runner.toml says which.'


def _sorted(
    here: Scene, words: tuple[str, ...], key: str, branch: str, line: str = ''
) -> tuple[str, str, tuple[str, str, str, str]]:
    """Steps 2 to 4 of `_place_for`, for work that may go outside the machines: the one machine it must take,
    if any, why it takes a machine, and else what `_outside_place` says."""
    offers = _offers(here)
    fit = [(m, a) for m, a in offers if set(words) <= outside_has(m, a)]
    held, because = _on_a_machine(here, offers, fit, words, key, branch, line)
    return held, because, ('', '', '', '') if because else _outside_place(here, fit)


def _takes_own(here: Scene, role: str) -> bool:
    """Whether a worker allowed outside the machines has a program that works only there: on a machine it then
    runs that machine's own."""
    program = crew.program(here.settings, role)
    return _may_outside(here.settings, role, False, '') and any(_far(m, program) for m in here.machines)


def goes_outside(here: Scene, wish: Wish) -> bool:
    """Whether this work of a ticket goes to a place outside the machines now, so that it needs no machine."""
    if not _may_outside(here.settings, wish.role, wish.line is not None, wish.machine):
        return False
    ticket = wish.ticket
    return bool(_sorted(here, _needs_of(here, wish), ticket['key'], ticket.get('branch') or '')[2][0])


def _said_more(reason: Reason | None, more: str) -> Reason:
    """The reason the session waits, with one more sentence for the owner to read."""
    if reason is None:  # a place was there, but it is not kept for a session outside
        return Reason('room', more)
    return replace(reason, text=f'{reason.text} {more}')


def _because_more(because: str) -> str:
    """Why a session waits for a machine and not a place outside the machines, as one sentence."""
    return f'Not outside the machines: {because}.'


def _own_place(
    here: Scene,
    machine: str,
    role: str,
    scheduled: bool,
    words: tuple[str, ...],
    because: str = '',
    own: bool = False,
) -> tuple[str, str, Reason | None, str]:
    """The machine of the agent this session runs on, its agent, why none, and the sentence that says the
    choice: of those it may go to, the one `in_order` puts first with a place. Else why none. `because`: why
    it takes a machine and not a place outside the machines, which the sentence and a wait then say. `own`: it
    runs the machine's own program there (see `_agent_on`)."""
    place, agent, reason, text = _own_place_at(here, machine, role, scheduled, words, own)
    if not because:
        return place, agent, reason, text
    if place:
        name = next(m['name'] for m in here.machines if m['id'] == place)
        return place, agent, None, f'Runs on {name}: {because}.'
    return '', '', _said_more(reason, _because_more(because)), ''


def _where_left(
    here: Scene, machine: str, role: str, scheduled: bool, words: tuple[str, ...], own: bool
) -> tuple[str, str, Reason | None, str]:
    """The one machine where a session left work behind. It waits for that one when it is off or full:
    elsewhere the work would be done again, and what stands there lost."""
    name = next(m['name'] for m in here.machines if m['id'] == machine)
    because = f'work of the session before it, in no commit or not pushed, stands on {name}'
    place, agent, reason, _ = _own_place_at(here, machine, role, scheduled, words, own)
    if place:
        return place, agent, None, f'Runs on {name}: {because}.'
    return '', '', _said_more(reason, f'It goes to no other machine: {because}.'), ''


def _own_place_at(
    here: Scene, machine: str, role: str, scheduled: bool, words: tuple[str, ...], own: bool
) -> tuple[str, str, Reason | None, str]:
    able, why = _able_machines(here.machines, here.settings, machine, role, scheduled, words, own)
    if why:
        return '', '', Reason('machine', why), ''
    takes = [m for m in able if _takes(m, here.project['repo'])]
    if not takes and not here.project['repo']:
        text = 'This project has no repository yet: the owner gives its address in the project settings.'
        return '', '', Reason('repo', text), ''
    if not takes:
        one = f'{able[0]["name"]} does not take' if len(able) == 1 else 'No machine that is on takes'
        text = f'{one} this project. The runner.toml on a machine says what it takes.'
        return '', '', Reason('machine', text), ''
    kept = set() if machine else here.once(_kept_now, here)  # the owner's machine is not kept for others
    agent = {m['id']: _agent_on(m, here.settings, role, scheduled, own)[0] for m in takes}
    far = {m['id'] for m in takes if _far(m, agent[m['id']])}
    free = {
        m['id']: here.outside_free(agent[m['id']]) if m['id'] in far else _free(here.store, m['id'])
        for m in takes
    }
    order = in_order([m['id'] for m in takes], kept, far, free)
    left = {m['id'] for m in takes if m['id'] in kept and m['id'] not in order}  # kept, and not to be taken
    by_id = {m['id']: m for m in takes}
    for place in order:
        taken = here.outside_free(agent[place]) <= 0 if place in far else here.once(here.places_taken, place)
        if not taken:
            text = (
                _outside_sentence(by_id[place], agent[place])
                if place in far
                else _chosen(by_id[place], takes, left, words, bool(machine))
            )
            return place, agent[place], None, text
    return '', '', _waiting_for(here, takes, order, left, words), ''


def _waiting_for(
    here: Scene, takes: list[Row], order: list[str], left: set[str], words: tuple[str, ...]
) -> Reason:
    """Why no place is free for this session: the places it may take are all full, or a place kept for other
    work is the only free one left."""
    by_id = {m['id']: m for m in takes}
    told = ' or '.join(by_id[m]['name'] for m in order)
    held = [m['name'] for m in takes if m['id'] in left]
    if held:
        text = (
            f'Waits for {told}: {" and ".join(held)} is kept for work that only it can do,'
            f' and {told} has no free place.'
        )
        return Reason('room', text)
    if words:
        room = sum(_room(here.store, m['id'])[0] for m in takes)
        there = {1: 'its one place there is taken', 2: 'both places there are taken'}.get(
            room, 'all places there are taken'
        )
        return Reason('room', f'Waits for {told}: it needs {_said_needs(words)}, and {there}.')
    if len(takes) > 1:
        return Reason(
            'room',
            'Every machine that is on and takes this is full: the ticket can start when a place is free.',
        )
    text = f'{takes[0]["name"]} is full: the ticket can start when a place there is free.'
    return Reason('room', text, here.once(here.places_taken, takes[0]['id']))


def _add_session(
    store: Store,
    who: Who,
    id: str,
    project: str,
    place: str,
    role: str,
    name: str,
    branch: str,
    lead: bool = False,
    agent: str = '',
) -> None:
    """`lead`: it is the orchestrator. The column `lead_of` says so with an empty text, and is NULL for every
    other session. `agent`: the coding agent it runs on, when it is chosen by `_place_at`; '' is the machine's
    own. A session outside its machine has no cost known to Kairos: `costed` is 0 for it."""
    outside = bool(agent) and _far(one_machine(store, place), agent)
    store.add(
        'sessions', id=id, project=project, machine=place, role=role, name=name, state='queued', ours=1,
        branch=branch, people=list(who.people), lead_of='' if lead else None, started=now(), updated=now(),
        agent=agent, costed=0 if outside else 1,
    )  # fmt: skip


def lacking(store: Store, project: Row, words: tuple[str, ...]) -> str:
    """Why no machine of this project can do work with these needs, whether it is on now or not. '' when one
    can."""
    mine = [m for m in machines(store) if _takes(m, project['repo'])]
    if not words or any(_has(m, words) for m in mine):
        return ''
    if _still_asked(mine, words):
        return f'The machines are being asked whether they have {_said_needs(words)}. Look again in a minute.'
    return f'It needs {_said_needs(words)}, and no machine of this project has that.'


def tell_needs(store: Store) -> None:
    """One round, for each project that is not archived: the owner is asked once about each open ticket whose
    needs no machine has all of, and only once every machine that is on has said so. Not about one whose
    worker may work in a place outside the machines that has them: it starts there. The question is taken
    away when it no longer holds, such as when a machine gets the need, or the ticket's needs change. Told
    once is kept, so the same need is not asked again."""
    every = machines(store)
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        project = row['id']
        with apart(project):
            settings = projects.get(store, project)['settings']
            closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
            wanted = {}
            for ticket in store.all('SELECT * FROM tickets WHERE project = ?', project):
                words = tuple(needs.of(settings, ticket))
                if ticket['state'] in closed or not words or any(_has(m, words) for m in every):
                    continue
                if tickets_group.follows(ticket):
                    continue  # its group needs the same: the owner is asked once, about the first
                group = tickets_group.members(store, project, ticket['key']) or [ticket]
                outside = not any(needs.on_machine(settings, one) for one in group)
                if not (outside and _outside_can(every, settings, _worker(settings, ticket), words)):
                    wanted[ticket['key']] = words
            for ask in store.all(
                "SELECT * FROM asks WHERE project = ? AND says = 'needs' AND answered IS NULL", project
            ):
                if wanted.get(ask['ticket']) is None or ask['question'] not in (
                    _needs_question(ask['ticket'], wanted[ask['ticket']]),
                    _needs_question_before(ask['ticket'], wanted[ask['ticket']]),
                ):
                    store.run('DELETE FROM asks WHERE id = ?', ask['id'])
                    store.tell(project, 'asks')
            for key, words in wanted.items():
                # One that stands stays, also while a machine that starts again is asked again.
                if not any(m['on'] for m in every) or _still_asked(every, words):
                    continue
                _ask_needs(store, project, key, words)


def _outside_can(every: list[Row], settings: Row, role: str, words: tuple[str, ...]) -> bool:
    """Whether this worker may work in a place outside the machines that has every one of these needs."""
    if not role or not _may_outside(settings, role, False, ''):
        return False
    return any((agent := _outside_agent(m)) and set(words) <= outside_has(m, agent) for m in every)


def _needs_question(key: str, words: tuple[str, ...]) -> str:
    them = _them(words)
    return f'{key} needs {_said_needs(words)}, and no machine has {them}. Nothing starts on it until one has.'


def _needs_question_before(key: str, words: tuple[str, ...]) -> str:
    """The same question as it was worded before KAI-411. One that is still open with these words holds as it
    stands: taken away, it would be lost, as a need is told only once (`_ask_needs`)."""
    said = _said_needs(words)
    return f'{key} needs {said}, and no machine has all of them. Nothing starts on it until one does.'


def _them(words: tuple[str, ...]) -> str:
    return 'it' if len(words) == 1 else 'all of them'


def _ask_needs(store: Store, project: str, key: str, words: tuple[str, ...]) -> None:
    """Once for each ticket and what it needs: told is kept, so an answer or a removed question is not asked
    again."""
    mark = f'needs {key} {" ".join(words)}'
    if store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', project, mark):
        return
    with store.change():
        store.put('marks', ('project', 'name'), project=project, name=mark, value=now())
        asks.add(
            store, KAIROS, project, _needs_question(key, words),
            'Give a machine the program, or change what the ticket needs. Until a machine has'
            f' {_them(words)}, the ticket waits and nothing is started on it.',
            ['Seen'], key, says='needs',
        )  # fmt: skip


PLACES_GONE = 'places-gone'  # the mark: the owner was told that the places they chose by hand are gone


def tell_places(store: Store) -> None:
    """Drops what the owner chose by hand for a project and for each agent (*Where the project runs*,
    *Runs on*), now that Kairos picks the place by itself. Each project that had any is told so once, on the
    page."""
    for row in store.all('SELECT id, settings FROM projects'):
        settings = row['settings'] or {}
        agents = settings.get('agents') or []
        if 'machine' not in settings and not any(
            isinstance(one, dict) and 'machine' in one for one in agents
        ):
            continue
        cleaned = {k: v for k, v in settings.items() if k != 'machine'}
        cleaned['agents'] = [
            {k: v for k, v in one.items() if k != 'machine'} if isinstance(one, dict) else one
            for one in agents
        ]
        with store.change():
            store.set('projects', {'id': row['id']}, settings=cleaned)
            if store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', row['id'], PLACES_GONE):
                continue
            store.put('marks', ('project', 'name'), project=row['id'], name=PLACES_GONE, value=now())
            asks.add(
                store, KAIROS, row['id'],
                'Where the project runs and Runs on are gone: Kairos picks the place by itself now.',
                'What you chose there is dropped. Each ticket says in one sentence where it runs, and why.'
                ' Asking for a machine when you start a session by hand still works.',
                ['Seen'],
            )  # fmt: skip
        store.tell(row['id'], 'asks')
