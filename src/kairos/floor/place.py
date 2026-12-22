"""Places: which machine or place a session goes to, and how full each machine is."""

from kairos import asks, crew, hearing, needs, projects
from kairos.errors import Refused
from kairos.floor.machines import machines
from kairos.floor.scene import Reason, Scene, Wish, _agent_full, _room, _takes
from kairos.floor.shared import apart, is_lead
from kairos.store import Row, Store, now
from kairos.who import KAIROS, Who


def _placed(store: Store, one: Row, every: list[Row]) -> Row:
    return {**one, 'place': _where_it_runs(store, one, every)}


def _pick_machine(store: Store, settings: Row, wish: str, role: str) -> str:
    """For the orchestrator, which needs no place and works on no repository of its own."""
    able, why = _able_machines(machines(store), settings, wish, role)
    if why:
        raise Refused(why, 409)
    return able[0]['id']


def _needs_tools(settings: Row, role: str, scheduled: bool = False) -> bool:
    """Whether a session needs the factory's tools, so that it runs on its machine with that machine's own
    program and never in a place outside it: the orchestrator, a challenge, and a session on a schedule. Only
    a worker on a ticket may work outside its machine. A place outside has none of the factory's tools, and a
    challenger reads its files through a server that its runner starts on the machine."""
    return scheduled or role == crew.CHALLENGER or crew.agent(settings, role)['lead']


def _has(machine: Row, words: tuple[str, ...]) -> bool:
    """Whether this machine has every need. A runner from before needs says none, so it has none."""
    return set(words) <= set(machine['report'].get('has') or [])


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
) -> tuple[list[Row], str]:
    """The one asked for, else the agent's own, the project's, or any that is on. Else why there is none.
    Only a machine that has every need of `words` counts: work never starts where a need is missing."""
    if words and not any(_has(m, words) for m in every):
        return [], f'No machine has {_said_needs(words)}: the ticket can start when one does.'
    name = wish or crew.agent(settings, role)['machine'] or settings['machine']
    if not name:
        return _any_machine(every, settings, role, scheduled, words)
    return _named_machine(every, settings, name, role, scheduled, words)


def _any_machine(
    every: list[Row], settings: Row, role: str, scheduled: bool, words: tuple[str, ...]
) -> tuple[list[Row], str]:
    """Any machine that is on, has the agent and every need. Else why there is none."""
    fit = [m for m in every if _has(m, words)]
    able = [m for m in fit if m['on'] and not _agent_on(m, settings, role, scheduled)[1]]
    if able:
        return able, ''
    agent = crew.program(settings, role)
    outside = next((m for m in fit if m['on'] and _far(m, agent)), None)
    if outside and _needs_tools(settings, role, scheduled):  # the only program is outside the machine
        return [], _no_tools(role, outside['report']['where'][agent]['place'])
    if words:
        return [], f'No machine that is on has {_said_needs(words)}: the ticket can start when one is.'
    return [], f'No machine with {agent} is on: the ticket can start when one is.'


def _named_machine(
    every: list[Row], settings: Row, name: str, role: str, scheduled: bool, words: tuple[str, ...]
) -> tuple[list[Row], str]:
    """The one machine asked for: it must exist, have every need, be on, and have the agent."""
    chosen = next((m for m in every if m['id'] == name), None)
    if chosen is None:
        return [], f'The machine {name} does not exist. Choose another one in the project settings.'
    if not _has(chosen, words):
        return [], f'{chosen["name"]} does not have {_said_needs(words)}: it can start on a machine that has.'
    if not chosen['on']:
        return [], f'{chosen["name"]} is off: the ticket can start when it is on.'
    why = _agent_on(chosen, settings, role, scheduled)[1]
    return ([], why) if why else ([chosen], '')


def _far(machine: Row, agent: str) -> bool:
    """Whether this agent works outside the machine. A runner that does not say so, as an older one, does not:
    its machine shows as it did before."""
    return bool(machine['report'].get('where', {}).get(agent, {}).get('far'))


def _agent_on(machine: Row, settings: Row, role: str, scheduled: bool = False) -> tuple[str, str]:
    """The coding agent a session of this role runs on that machine, and why it cannot, when it cannot. Work
    that needs the factory's tools (see `_needs_tools`) runs the machine's own program where the project's
    agent works only outside the machine."""
    tools = _needs_tools(settings, role, scheduled)
    agent = crew.program(settings, role)
    offered = machine['report'].get('agents', [])
    if tools and _far(machine, agent):
        agent = next((one for one in offered if not _far(machine, one)), agent)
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
    """The coding agent a session of the factory runs on its machine."""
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
    agent = _agent_on(found, projects.get(store, one['project'])['settings'], one['role'], _scheduled(one))[0]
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
            hears = hearing.waits(store, one['id'])
            # Without a message it is in the middle of its turn, and hears that it may go on.
            store.set('sessions', {'id': one['id']}, state='starting' if hears else 'working', updated=now())
            store.tell(one['project'], 'sessions')


def _check_agent(store: Store, project: str, role: str) -> None:
    """Whoever asks: an agent has no more sessions at once than the owner said."""
    settings = projects.get(store, project)['settings']
    crew.check_worker(settings, role)  # one that was a worker wakes up no more
    if full := _agent_full(store, project, settings, role):
        raise Refused(full, 409)


def _place(here: Scene, wish: Wish) -> tuple[str, Reason | None]:
    """The machine this session goes to: of those it may go to, the first with a place. Else why none."""
    return here.once(_place_for, here, wish.machine, wish.role, wish.line is not None, _needs_of(here, wish))


def _needs_of(here: Scene, wish: Wish) -> tuple[str, ...]:
    """What the machine of a session must have: the needs of its ticket. A session on a schedule has none."""
    if wish.line is not None or not wish.ticket.get('key'):
        return ()
    return tuple(needs.of(here.settings, wish.ticket))


def _place_for(
    here: Scene, wish: str, role: str, scheduled: bool, words: tuple[str, ...]
) -> tuple[str, Reason | None]:
    able, why = _able_machines(here.machines, here.settings, wish, role, scheduled, words)
    if why:
        return '', Reason('machine', why)
    takes = [m for m in able if _takes(m, here.project['repo'])]
    if not takes and not here.project['repo']:
        text = 'This project has no repository yet: the owner gives its address in the project settings.'
        return '', Reason('repo', text)
    if not takes:
        one = f'{able[0]["name"]} does not take' if len(able) == 1 else 'No machine that is on takes'
        return '', Reason('machine', f'{one} this project. The runner.toml on a machine says what it takes.')
    for place in takes:
        if not here.once(here.places_taken, place['id']):
            return place['id'], None
    if len(takes) > 1:
        return '', Reason(
            'room',
            'Every machine that is on and takes this is full: the ticket can start when a place is free.',
        )
    text = f'{takes[0]["name"]} is full: the ticket can start when a place there is free.'
    return '', Reason('room', text, here.once(here.places_taken, takes[0]['id']))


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
) -> None:
    """`lead`: it is the orchestrator. The column `lead_of` says so with an empty text, and is NULL for every
    other session."""
    store.add(
        'sessions', id=id, project=project, machine=place, role=role, name=name, state='queued', ours=1,
        branch=branch, people=list(who.people), lead_of='' if lead else None, started=now(), updated=now(),
    )  # fmt: skip


def tell_needs(store: Store) -> None:
    """One round, for each project that is not archived: the owner is asked once about each open ticket whose
    needs no machine has all of. The question is taken away when it no longer holds, such as when a machine
    gets the need, or the ticket's needs change. Told once is kept, so the same need is not asked again."""
    every = machines(store)
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        project = row['id']
        with apart(project):
            settings = projects.get(store, project)['settings']
            closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
            wanted = {}
            for ticket in store.all('SELECT * FROM tickets WHERE project = ?', project):
                words = tuple(needs.of(settings, ticket))
                if ticket['state'] not in closed and words and not any(_has(m, words) for m in every):
                    wanted[ticket['key']] = words
            for ask in store.all(
                "SELECT * FROM asks WHERE project = ? AND says = 'needs' AND answered IS NULL", project
            ):
                if wanted.get(ask['ticket']) is None or ask['question'] != _needs_question(
                    ask['ticket'], wanted[ask['ticket']]
                ):
                    store.run('DELETE FROM asks WHERE id = ?', ask['id'])
                    store.tell(project, 'asks')
            for key, words in wanted.items():
                _ask_needs(store, project, key, words)


def _needs_question(key: str, words: tuple[str, ...]) -> str:
    said = _said_needs(words)
    return f'{key} needs {said}, and no machine has all of them. Nothing starts on it until one does.'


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
            'Give a machine the program, or change what the ticket needs. Until a machine has all of them,'
            ' the ticket waits and nothing is started on it.',
            ['Seen'], key, says='needs',
        )  # fmt: skip
