"""Projects: what the factory works on. The codebase itself holds nothing about the factory."""

import re
from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import Any

from kairos import needs, shares
from kairos.address import TOOK, bare, had_sign_in, is_plain, repo_key
from kairos.errors import Refused, missing
from kairos.given import Shape
from kairos.store import Row, Store, now
from kairos.who import Who

# What may be said about a project that is there.
NEW: Shape = {'id': str, 'name': str, 'about': str, 'repo': str, 'settings': dict}
CHANGE: Shape = {
    'name': str, 'about': str, 'repo': str, 'archived': bool, 'settings': dict,
}  # fmt: skip
COLUMNS = ('backlog', 'active', 'closed')
ORCHESTRATOR = 'orchestrator'  # the one agent that works for the whole project: it says what goes first

DEFAULTS: Row = {
    'prefix': '',
    'states': [
        {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
        {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
        {'id': 'building', 'title': 'Building', 'column': 'active'},
        {'id': 'built', 'title': 'Built', 'column': 'active'},
        {'id': 'done', 'title': 'Done', 'column': 'closed'},
        {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
    ],
    'at_most': {'building': 4},
    # The most Kairos starts: builder starts on one ticket (a wake-up counts too; a review or a landing does
    # not), and sessions in any 24 hours.
    'builder_starts_per_ticket': 6,
    'sessions_per_day': 20,
    # The owner's reserve on each window of the Claude plan, in percent: while less is left than this, nothing
    # starts by itself or by the orchestrator. It shrinks to nothing at the reset. 0 is off.
    'reserve': 0,
    'branch': 'main',
    'setup': '',
    'check': '',
    'land': '',
    # Which coding agent does the work. Each machine says which ones it has.
    'agent': 'claude-code',
    # Who works here. The id is the role: its text is the document roles/<id>, or the factory's own.
    # `at_once`: 0 is as many as there is room for. `model`: which model it thinks with; none is what the
    # machine uses. `runs`: the coding agent it works with, if not the project's. Kairos picks the machine
    # by itself (see floor/place.py). The orchestrator has no tickets; all others are workers.
    'agents': [
        {'id': ORCHESTRATOR, 'name': 'Orchestrator', 'at_once': 0},
        {'id': 'builder', 'name': 'Builder', 'at_once': 0},
        {'id': 'reviewer', 'name': 'Reviewer', 'at_once': 0},
    ],
    'permission_mode': 'auto',
    # Which role works on a ticket that stands here. A state with no agent is kept as ''; one that is missing
    # from an old project gets the default below, see `get`.
    'workers': {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'},
    # Kairos hands out the work by itself, and tells the orchestrator what needs it.
    'coordinator': False,
    # What the orchestrator, and a session the owner opened, may put on the schedule: so many lines in all,
    # that together cost at most so many dollars a day. 0 lines: only the owner changes the schedule.
    'schedule_lines': 0,
    'schedule_dollars': 0,
    # The needs of each area of the project, by its name: its tickets take them over (see kairos/needs.py).
    'areas': {},
}

CEILINGS = {
    'builder_starts_per_ticket': 'Most builder starts on one ticket',
    'sessions_per_day': 'Most sessions in 24 hours',
}


def check_states(states: Any) -> None:
    if not isinstance(states, list) or not all(
        isinstance(s, dict)
        and all(isinstance(s.get(name), str) and s[name].strip() for name in ('id', 'title'))
        and s.get('column') in COLUMNS
        for s in states
    ):
        raise Refused(
            'Each state needs an id, a title and a column: backlog, active or closed. The id and the title'
            ' are text.'
        )
    if len({s['id'] for s in states}) != len(states):
        raise Refused('Two states have the same id.')
    if {s['column'] for s in states} != set(COLUMNS):
        raise Refused('A project needs at least one state in each column: backlog, active and closed.')


def an_address(repo: str) -> str:
    """As Kairos keeps it: without a password or token, because a machine has its own sign-in."""
    if repo != repo.strip():
        raise Refused('Take the spaces off the start and the end of the repository address, then save again.')
    if not is_plain(repo):
        raise Refused(
            'Write the repository address plainly: https://host/path, git@host:path, ssh://git@host/path or a'
            ' folder. It has no .., ?, #, %, backslash or space, a port is a number, and no password or token'
            ' stands in it.'
        )
    return bare(repo)


def _note_sign_in(store: Store, id: str, given: str) -> None:
    """Beside the change itself, so the owner surely hears it: see asks.tell_sign_ins."""
    if had_sign_in(given):
        store.put('marks', ('project', 'name'), project=id, name=TOOK, value=now())


def allowed(repo: str, patterns: Iterable[str]) -> bool:
    """Whether a machine that may work on these, like github.com/me/*, may work on this repository. Its
    runner keeps to it, and the hub tells by it beforehand."""
    key = repo_key(repo)
    return bool(key) and is_plain(repo) and any(fnmatchcase(key, one.lower()) for one in patterns)


def repo_line(repo: str) -> str:
    """The line to put in a machine's `repos` for this repository, as the settings page shows it: the short
    form that `allowed` compares with. Empty when no line can allow it: a `*`, `?` or `[` would be read as a
    pattern, and an address that is not plain is not compared at all."""
    line = repo_key(repo)
    if not line or re.search(r'[*?\[]', line) or not allowed(repo, [line]):
        return ''
    return line


def _check_kinds(given: Row) -> None:
    for name, called in CEILINGS.items():
        if type(given.get(name, 1)) is not int or given.get(name, 1) < 1:
            raise Refused(f'{called} ({name}) must be a whole number of 1 or more.')
    for name, value in given.items():
        if type(value) is not type(DEFAULTS[name]):
            raise Refused(f'The setting {name} is like {DEFAULTS[name]!r}.')
    if not 0 <= given.get('reserve', 0) <= 100:
        raise Refused('The setting reserve is a percentage from 0 to 100. 0 is off.')
    if not all(0 <= given.get(name, 0) <= 1000 for name in ('schedule_lines', 'schedule_dollars')):
        raise Refused('The settings schedule_lines and schedule_dollars are whole numbers from 0 to 1000.')
    numbers = given.get('at_most', {}).values()
    if any(type(number) is not int or number < 0 for number in numbers):
        raise Refused('The setting at_most holds whole numbers.')
    if 'areas' in given:
        needs.check_areas(given['areas'])
    if not all(isinstance(value, str) for value in given.get('workers', {}).values()):
        raise Refused('The setting workers holds names.')


def _check_how_it_works(one: Row) -> None:
    if not isinstance(one.get('model', ''), str) or not re.fullmatch(
        r'[\w.:\[\]-]{0,60}', one.get('model', '')
    ):
        raise Refused('The model of an agent is one word, or nothing for what the machine uses.')
    if not isinstance(one.get('runs', ''), str) or not re.fullmatch(r'[a-z0-9-]{0,40}', one.get('runs', '')):
        raise Refused("What an agent runs is the name of a coding agent, or nothing for the project's.")


KNOWN = {'id', 'name', 'at_once', 'model', 'runs'}
GONE = {'shown', 'lead', 'about', 'colour', 'machine'}  # what an earlier version kept with an agent


def _check_agents(agents: list[Row]) -> None:
    if not all(
        isinstance(one, dict) and all(isinstance(one.get(k, ''), str) for k in ('id', 'name'))
        for one in agents
    ):
        raise Refused('The setting agents is a list, each with an id and a name, which are text.')
    ids = [one.get('id', '') for one in agents]
    if len(set(ids)) != len(ids) or ORCHESTRATOR not in ids:
        raise Refused('Each agent has an id of its own, and one of them is the orchestrator.')
    for one in agents:
        if set(one) - KNOWN:
            raise Refused('An agent has an id, a name, how many it does at_once, a model and runs.')
        _check_how_it_works(one)
        if not re.fullmatch(r'[a-z][a-z0-9-]{0,29}', one.get('id', '')):
            raise Refused('The id of an agent is small letters, digits and dashes, and starts with a letter.')
        if not one.get('name', '').strip():
            raise Refused('An agent needs a name.')
        if type(one.get('at_once', 0)) is not int or one.get('at_once', 0) < 0:
            raise Refused('How many an agent does at_once is a whole number; 0 is any.')


def _check_workers(settings: Row) -> None:
    for state, agent in settings['workers'].items():
        if agent == ORCHESTRATOR:
            raise Refused(f'The orchestrator takes no tickets. Choose another agent for {state}.')


def _owners_rules(who: Who, before: Row, after: Row, new: bool = False) -> None:
    """How free sessions are is the owner's to say: no other key widens it."""
    rules = (
        'coordinator', 'permission_mode', 'builder_starts_per_ticket', 'sessions_per_day',
        'agents', 'agent', 'reserve', 'schedule_lines', 'schedule_dollars',
    )  # fmt: skip
    for rule in rules:
        if before[rule] != after[rule]:
            who.only_owner(f'change {rule}')
    if new:  # a project that is added has no work at a limit yet: it may start stricter than the standard
        for state, most in before['at_most'].items():
            if after['at_most'].get(state, most + 1) > most:
                who.only_owner(f'set {state} above the standard at_most')
    elif before['at_most'] != after['at_most']:
        who.only_owner('change at_most')
    if {s['id'] for s in before['states'] if s.get('owner')} != {
        s['id'] for s in after['states'] if s.get('owner')
    }:
        who.only_owner('say which states only the owner moves tickets to')


def _settings(who: Who, given: Row, before: Row, new: bool = False) -> Row:
    unknown = set(given) - set(DEFAULTS)
    if unknown:
        raise Refused(f'Unknown settings: {", ".join(sorted(unknown))}. Known: {", ".join(DEFAULTS)}.')
    _check_kinds(given)
    merged = {**before, **given}
    check_states(merged['states'])
    _check_agents(merged['agents'])
    _check_workers(merged)
    if merged['permission_mode'] not in ('auto', 'acceptEdits', 'manual', 'plan', 'dontAsk'):
        raise Refused(
            'permission_mode is auto, acceptEdits, manual, plan or dontAsk. Kairos never skips them all.'
        )
    _owners_rules(who, before, merged, new)
    return merged


def create(
    store: Store, who: Who, id: str, name: str, about: str = '', repo: str = '', settings: Row | None = None
) -> Row:
    if who.bound:
        who.only_owner('add a project')
    if who.kind == 'machine' or who.project is not None:
        raise Refused('This key cannot add projects.', 403)
    if not re.fullmatch(r'[a-z][a-z0-9-]{1,39}', id):
        raise Refused('A project id is 2 to 40 small letters, digits and dashes, and starts with a letter.')
    if store.one('SELECT id FROM projects WHERE id = ?', id):
        raise Refused(f'There already is a project {id}.', 409)
    given, repo = repo, an_address(repo)
    if repo and (other := by_repo(store, repo)):
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    prefix = re.sub(r'[^A-Z]', '', name.upper())[:4] or id[:3].upper()
    chosen = _settings(who, settings or {}, {**DEFAULTS, 'prefix': prefix}, new=True)
    with store.change():
        store.add('projects', id=id, name=name, about=about, repo=repo, settings=chosen, created=now())
        shares.give(store, id, shares.TOTAL / len(shares.of(store)))  # an equal part of the pie
        _note_sign_in(store, id, given)
        store.add(
            'activity', project=id, kind='project', text=f'{name} joined the factory', by=who.name, at=now()
        )
    store.tell('', 'projects')
    return get(store, id)


def set_area(store: Store, who: Who, id: str, area: str, words: list[str]) -> Row:
    """What the tickets of one area need, such as ['xcodebuild']; each ticket takes it over unless it has
    needs of its own. The owner sets it, and the orchestrator too, since it keeps the needs up to date.
    Nothing else of the settings changes here."""
    who.may_use(id)
    lead = store.one('SELECT role FROM sessions WHERE id = ?', who.session) if who.session else None
    if who.bound or not (who.owner or (lead and lead['role'] == ORCHESTRATOR)):
        raise Refused('Only the owner and the orchestrator set what an area needs.', 403)
    if type(area) is not str or not area.strip():
        raise Refused('An area is a name, such as ios.')
    needs.check_areas({area: words})
    settings = get(store, id)['settings']
    areas = {**(settings.get('areas') or {}), area: list(words)}
    with store.change():
        store.set('projects', {'id': id}, settings={**settings, 'areas': areas})
    store.tell('', 'projects')
    return get(store, id)


def update(store: Store, who: Who, id: str, **changes: Any) -> Row:
    who.may_use(id)
    if who.bound:  # limits, commands, where work runs: all of it is the owner's
        who.only_owner("change a project's settings")
    if who.session is not None:
        raise Refused('A session does not change the rules it works under. The owner does.', 403)
    if changes.get('settings'):  # also not a session the owner opened by hand: it works under them too
        who.only_owner("change a project's settings")
    project = get(store, id)
    fields = {
        k: v for k, v in changes.items() if k in ('name', 'about', 'repo', 'archived') and v is not None
    }
    if changes.get('settings'):
        fields['settings'] = _settings(who, changes['settings'], project['settings'])
        _states_in_use(store, id, fields['settings']['states'])
        _agents_in_use(store, id, fields['settings'])
    if 'repo' in fields:
        who.only_owner('move a project to another repository')
        fields['repo'] = an_address(fields['repo'])
    if 'archived' in fields:
        who.only_owner('archive a project')
    if fields.get('repo') and (other := by_repo(store, fields['repo'])) and other['id'] != id:
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    if fields:
        with store.change():
            _move_share(store, id, project, fields)
            store.set('projects', {'id': id}, **fields)
            _note_sign_in(store, id, changes.get('repo') or '')
            _note_main(store, who, id, project['settings'], fields.get('settings', project['settings']))
        store.tell('', 'projects')
    return get(store, id)


def _move_share(store: Store, id: str, project: Row, fields: Row) -> None:
    """Archiving gives the project's part back to the others. Unarchiving gives it an equal part,
    as a new one has."""
    if 'archived' not in fields or fields['archived'] == bool(project['archived']):
        return
    if fields['archived']:
        shares.give(store, id, 0.0)
    else:
        shares.give(store, id, shares.TOTAL / (len(shares.of(store)) + 1))


def _note_main(store: Store, who: Who, id: str, before: Row, after: Row) -> None:
    """What counts as finished is measured against the main branch, so a change of it is in the history."""
    if before['branch'] != after['branch']:
        text = f'The main branch is now {after["branch"]}. It was {before["branch"]}'
        store.add('activity', project=id, kind='project', text=text, by=who.name, speaker=who.kind, at=now())
        store.tell(id, 'activity')


def _states_in_use(store: Store, id: str, states: list[Row]) -> None:
    used = {row['state'] for row in store.all('SELECT DISTINCT state FROM tickets WHERE project = ?', id)}
    if lost := used - {s['id'] for s in states}:
        raise Refused(f'Tickets still stand in: {", ".join(sorted(lost))}. Move them first.', 409)


def _agents_in_use(store: Store, id: str, settings: Row) -> None:
    """An agent that still has tickets stays, and stays a worker. `@`: people are not in this list."""
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    there = {one['id'] for one in settings['agents'] if one['id'] != ORCHESTRATOR}
    there |= {*settings['workers'].values()}
    for row in store.all('SELECT key, state, assignee FROM tickets WHERE project = ?', id):
        given = row['assignee']
        if given and not given.startswith('@') and given not in there and row['state'] not in closed:
            raise Refused(f'{row["key"]} is still for {given}. Give it to somebody else first.', 409)


def get(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM projects WHERE id = ?', id)
    if row is None:
        raise missing(f'The project {id}')
    # A setting that Kairos no longer has may still be kept with a project: it is left out. So are the places
    # the owner chose before Kairos picked them itself: `machine`, of the project and of each agent.
    kept = {k: v for k, v in dict(row['settings']).items() if k != 'machine'}
    # The name before builder starts: the number a project has stays as it is.
    if 'sessions_per_ticket' in kept:
        kept.setdefault('builder_starts_per_ticket', kept['sessions_per_ticket'])
    # An old project with no agent for the state after building gets the reviewer, as a new one has. Nobody on
    # purpose is '' and stays so.
    workers = dict(kept.get('workers', DEFAULTS['workers']))
    workers.setdefault('built', DEFAULTS['workers']['built'])
    settings = {**DEFAULTS, **kept, 'workers': workers}
    settings['agents'] = _agents_now(settings['agents'])
    return {**row, 'settings': {name: settings[name] for name in DEFAULTS}}


def _agents_now(agents: list[Any]) -> list[Any]:
    """The agents as Kairos has them today. An earlier version had more agents to talk to beside the
    orchestrator, marked `lead`: those are left out, with what it kept about them."""
    return [
        {k: v for k, v in one.items() if k not in GONE} if isinstance(one, dict) else one
        for one in agents
        if not (isinstance(one, dict) and one.get('lead') and one.get('id') != ORCHESTRATOR)
    ]


def by_repo(store: Store, url: str) -> Row | None:
    """The project this repository belongs to. What stands before an @ in the address (a password or a token)
    is taken off first, so nothing after this line sees it."""
    wanted = repo_key(bare(url))
    rows = store.all("SELECT id, repo FROM projects WHERE repo != ''") if wanted else []
    found = next((row['id'] for row in rows if repo_key(row['repo']) == wanted), None)
    return get(store, found) if found else None


def counted(n: int, what: str) -> str:
    """A number of things as people say it: 1 session, 2 sessions."""
    return f'{n} {what}{"" if n == 1 else "s"}'


def overview(store: Store, who: Who) -> list[Row]:
    """Every project this key may see, with how many tickets stand where and how many questions wait."""
    out = []
    # The place of each project in the order they were made, from 0: the page gives it a colour by that, and
    # keeps it, whatever is archived or renamed.
    made = {
        row['id']: n for n, row in enumerate(store.all('SELECT id FROM projects ORDER BY created, rowid'))
    }
    for row in store.all('SELECT * FROM projects WHERE archived = 0 ORDER BY name'):
        if not who.sees(row['id']):
            continue
        project = get(store, row['id'])
        column = {s['id']: s['column'] for s in project['settings']['states']}
        counts = dict.fromkeys(COLUMNS, 0)
        stands = {}
        for line in store.all(
            'SELECT state, COUNT(*) AS n FROM tickets WHERE project = ? GROUP BY state', row['id']
        ):
            counts[column.get(line['state'], 'backlog')] += line['n']
            stands[line['state']] = line['n']
        active = [
            {'id': s['id'], 'title': s['title'], 'n': stands[s['id']]}
            for s in project['settings']['states']
            if s['column'] == 'active' and stands.get(s['id'])
        ]
        waiting = store.one(
            'SELECT COUNT(*) AS n FROM asks WHERE project = ? AND answered IS NULL', row['id']
        )
        busy = store.one(
            'SELECT COUNT(*) AS n FROM sessions WHERE project = ?'
            " AND state IN ('queued', 'starting', 'working')",
            row['id'],
        )
        out.append(
            {
                **project,
                'number': made[row['id']],
                'counts': counts,
                'active': active,
                'asks': (waiting or {})['n'],
                'busy': (busy or {})['n'],
                'repo_line': repo_line(project['repo']),
            }
        )
    return out
