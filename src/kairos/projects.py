"""Projects: what the factory works on. The codebase itself holds nothing about the factory."""

import re
from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import Any

from kairos import sorting
from kairos.errors import Refused, missing
from kairos.given import Shape
from kairos.store import Row, Store, now
from kairos.who import Who

# What may be said about a project that is there.
NEW: Shape = {'id': str, 'name': str, 'about': str, 'repo': str, 'settings': dict}
CHANGE: Shape = {
    'name': str, 'about': str, 'repo': str, 'repos': [dict], 'archived': bool, 'settings': dict,
}  # fmt: skip
COLUMNS = ('backlog', 'active', 'closed')

# The leads a project starts with, beside the orchestrator. One from before gets them when its owner asks:
# see `crew.add_leads`.
LEADS: list[Row] = [
    {'id': 'product', 'name': 'Product', 'machine': '', 'at_once': 0, 'lead': True},
    {'id': 'design', 'name': 'Design', 'machine': '', 'at_once': 0, 'lead': True},
    {'id': 'architect', 'name': 'Architect', 'machine': '', 'at_once': 0, 'lead': True},
]

DEFAULTS: Row = {
    'prefix': '',
    'states': [
        {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
        {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
        {'id': 'building', 'title': 'Building', 'column': 'active'},
        {'id': 'built', 'title': 'Built', 'column': 'active'},
        {'id': 'landed', 'title': 'On main', 'column': 'active'},
        {'id': 'done', 'title': 'Done', 'column': 'closed'},
        {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
    ],
    'at_most': {'building': 4},
    # The most sessions Kairos starts: on one ticket, all roles together, and in any 24 hours.
    'sessions_per_ticket': 6,
    'sessions_per_day': 20,
    'branch': 'main',
    'setup': '',
    'check': '',
    'land': '',
    'machine': '',
    # Which coding agent does the work. Each machine says which ones it has.
    'agent': 'claude-code',
    'areas': {},
    # Who works here. The id is the role: its text is the document roles/<id>, or the factory's own.
    # `machine`: where it runs, if not where the project does. `at_once`: 0 is as many as there is room for.
    # `model`: which model it thinks with; none is what the machine uses. `shown`: its sessions are also
    # seen in the coding agent's own app; left out, only those of the leads are. `runs`: the coding
    # agent it works with, if not the project's. `lead`: people talk to it, and it has no tickets; the
    # orchestrator always is one, and the others are workers unless this says so. `about`: what people go to
    # a lead for, in one line; left out, the known leads have one (`crew.ABOUT`).
    'agents': [
        {'id': 'orchestrator', 'name': 'Orchestrator', 'machine': '', 'at_once': 0},
        *LEADS,
        {'id': 'builder', 'name': 'Builder', 'machine': '', 'at_once': 0},
        {'id': 'reviewer', 'name': 'Reviewer', 'machine': '', 'at_once': 0},
        {'id': 'tester', 'name': 'QA', 'machine': '', 'at_once': 0},
        {'id': 'lander', 'name': 'Lander', 'machine': '', 'at_once': 0},
    ],
    'permission_mode': 'auto',
    'models': {},
    # Which role works on a ticket that stands here, and whether sessions start by themselves.
    'workers': {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'},
    # The same for a gate: a ticket over other tickets, worked on once they all came as far as it stands.
    'gate_workers': {'landed': 'tester'},
    'auto': False,
    # When a ticket is free of the one it waits for: `done`, or `landed`: as soon as that one is on main.
    'free_when': 'done',
    # The orchestrator hears what happens on the board and hands out the work itself.
    'coordinator': False,
    # The kinds of decision here, and which are the owner's. Those that always are stand in sorting.py.
    'decision_kinds': sorting.KINDS,
    # The checks on the main branch. `where`: how a machine reads them, such as github; empty is not at all.
    # `names`: only these, by name or file; none is all of them. See checks.py.
    'main_checks': {'where': '', 'names': []},
}

CEILINGS = {
    'sessions_per_ticket': 'Most sessions on one ticket',
    'sessions_per_day': 'Most sessions in 24 hours',
}


def repo_key(url: str) -> str:
    """One spelling for a repository's address: git@github.com:a/b.git and https://github.com/a/b are one."""
    short = re.sub(r'^(https?://|ssh://|git://)?([^@/]+@)?', '', url.strip()).replace(':', '/', 1)
    return re.sub(r'(\.git)?/*$', '', short).lower()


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


def check_address(repo: str) -> None:
    """Only a plain address: no other one can hide in it, and git reads it the way `repo_key` does."""
    if not is_plain(repo):
        raise Refused('A repository address has no .., ?, #, %, backslash or space.')


def is_plain(repo: str) -> bool:
    return not re.search(r'\.\.|[?#%\\\s\x00-\x1f]', repo)


def allowed(repo: str, patterns: Iterable[str]) -> bool:
    """Whether a machine that may work on these, like github.com/me/*, may work on this repository. Its
    runner keeps to it, and the hub tells by it beforehand.

    A line that is a whole address, as the settings page shows it, is read as git reads it: the same
    repository, host, port and path, and a `*` in its path. Any other line means what it always meant: it is
    matched against `repo_key`, as before. A whole address that cannot be read for certain allows nothing."""
    key = repo_key(repo)
    if not (key and is_plain(repo)):
        return False
    here = read_whole(repo)
    for one in patterns:
        if not is_whole(one):
            if fnmatchcase(key, one.lower()):
                return True
            continue
        there = read_whole(one, pattern=True)
        if here and there and here[:2] == there[:2] and fnmatchcase(here[2], there[2]):
            return True
    return False


WHOLE_START = re.compile(r'(?:https?|ssh|git)://|[^@/:\s]+@[^/:]+:')  # where a whole address begins
SCHEME_FORM = re.compile(r'(?:https?|ssh|git)://(?:[^@/]*@)?([A-Za-z0-9.-]+)(?::([0-9]+))?/(.*)')
SCP_FORM = re.compile(r'[^@/:\s]+@([A-Za-z0-9.-]+):(.+)')


def is_whole(line: str) -> bool:
    """Whether a line is written as a whole address, such as https://host/a/b or git@host:a/b. Only the colon
    of the second form separates the host from the path: a port in the first is not a piece of the path."""
    return bool(WHOLE_START.match(line))


def read_whole(line: str, pattern: bool = False) -> tuple[str, str, str] | None:
    """(host, port, path) of a whole address, all in small letters, the path as `repo_key` ends it. None when
    it cannot be read for certain. A pattern may have `*`, `?` and `[` in its path; an address may not."""
    if not is_plain(line):
        return None
    scheme, scp = SCHEME_FORM.fullmatch(line), SCP_FORM.fullmatch(line)
    if scheme:
        host, port, path = scheme.group(1), scheme.group(2) or '', scheme.group(3)
    elif scp:  # the colon is the only separator: no port here
        host, port, path = scp.group(1), '', scp.group(2)
    else:
        return None
    path = re.sub(r'(\.git)?/*$', '', path).lower()
    if not path or (not pattern and re.search(r'[*?\[\]]', path)):
        return None
    return host.lower(), port, path


def _check_kinds(given: Row) -> None:
    for name, called in CEILINGS.items():
        if type(given.get(name, 1)) is not int or given.get(name, 1) < 1:
            raise Refused(f'{called} ({name}) must be a whole number of 1 or more.')
    for name, value in given.items():
        if type(value) is not type(DEFAULTS[name]):
            raise Refused(f'The setting {name} is like {DEFAULTS[name]!r}.')
    numbers = given.get('at_most', {}).values()
    if any(type(number) is not int or number < 0 for number in numbers):
        raise Refused('The setting at_most holds whole numbers.')
    for name in ('areas', 'models', 'workers', 'gate_workers'):
        if not all(isinstance(value, str) for value in given.get(name, {}).values()):
            raise Refused(f'The setting {name} holds names.')
    _check_main_checks(given.get('main_checks', {}))


def _check_main_checks(chosen: Row) -> None:
    names = chosen.get('names', [])
    if (
        set(chosen) - {'where', 'names'}
        or not isinstance(chosen.get('where', ''), str)
        or not re.fullmatch(r'[a-z0-9-]{0,40}', chosen.get('where', ''))
        or not isinstance(names, list)
        or not all(isinstance(one, str) and one.strip() for one in names)
    ):
        raise Refused(
            'The setting main_checks says `where` the checks are read, such as github, or nothing for not at'
            ' all, and the `names` of the checks, or none for all of them.'
        )


def _check_how_it_works(one: Row) -> None:
    if not isinstance(one.get('model', ''), str) or not re.fullmatch(
        r'[\w.:\[\]-]{0,60}', one.get('model', '')
    ):
        raise Refused('The model of an agent is one word, or nothing for what the machine uses.')
    if not isinstance(one.get('runs', ''), str) or not re.fullmatch(r'[a-z0-9-]{0,40}', one.get('runs', '')):
        raise Refused("What an agent runs is the name of a coding agent, or nothing for the project's.")
    if type(one.get('shown', False)) is not bool:
        raise Refused('Whether the sessions of an agent are shown is yes or no.')
    if type(one.get('lead', False)) is not bool:
        raise Refused('Whether an agent is a lead is yes or no.')
    about = one.get('about', '')
    if not isinstance(about, str) or len(about) > 80 or not about.isprintable():
        raise Refused('What people go to a lead for is one line of at most 80 characters.')
    if one.get('id') == 'orchestrator' and not one.get('lead', True):
        raise Refused('The orchestrator is always a lead.')
    if one.get('id') == 'you' and one.get('lead'):  # in a conversation that is the person
        raise Refused('A lead has another id than `you`.')


def _check_agents(agents: list[Row]) -> None:
    if not all(
        isinstance(one, dict) and all(isinstance(one.get(k, ''), str) for k in ('id', 'name'))
        for one in agents
    ):
        raise Refused('The setting agents is a list, each with an id and a name, which are text.')
    ids = [one.get('id', '') for one in agents]
    if len(set(ids)) != len(ids) or 'orchestrator' not in ids:
        raise Refused('Each agent has an id of its own, and one of them is the orchestrator.')
    for one in agents:
        if set(one) - {'id', 'name', 'machine', 'at_once', 'model', 'shown', 'runs', 'lead', 'about'}:
            raise Refused(
                'An agent has an id, a name, a machine, how many it does at_once, a model, shown, runs, lead'
                ' and about.'
            )
        _check_how_it_works(one)
        if not re.fullmatch(r'[a-z][a-z0-9-]{0,29}', one.get('id', '')):
            raise Refused('The id of an agent is small letters, digits and dashes, and starts with a letter.')
        if not one.get('name', '').strip() or not isinstance(one.get('machine', ''), str):
            raise Refused('An agent needs a name, and its machine is a name too.')
        if type(one.get('at_once', 0)) is not int or one.get('at_once', 0) < 0:
            raise Refused('How many an agent does at_once is a whole number; 0 is any.')


def _check_workers(settings: Row) -> None:
    leads = {one['id'] for one in settings['agents'] if one.get('lead')}
    for name in ('workers', 'gate_workers'):
        for state, agent in settings[name].items():
            if agent in leads:
                raise Refused(f'{agent} is a lead, and takes no tickets. Choose another agent for {state}.')


def _runs(settings: Row, agent: str | None) -> str:
    """The coding agent that does this agent's work. It also says where that work goes."""
    own = next((one.get('runs') for one in settings['agents'] if one['id'] == agent), '')
    return own or settings['agent']


def _owners_rules(who: Who, before: Row, after: Row) -> None:
    """How free sessions are is the owner's to say: no other key widens it."""
    rules = (
        'auto', 'coordinator', 'permission_mode', 'sessions_per_ticket', 'sessions_per_day', 'agents',
        'decision_kinds', 'agent', 'free_when',
    )  # fmt: skip
    for rule in rules:
        if before[rule] != after[rule]:
            who.only_owner(f'change {rule}')
    for name in ('workers', 'gate_workers'):
        for state in {*before[name], *after[name]}:
            if _runs(before, before[name].get(state)) != _runs(after, after[name].get(state)):
                who.only_owner(f'give the work in {state} to an agent that works with another program')
    if {s['id'] for s in before['states'] if s.get('owner')} != {
        s['id'] for s in after['states'] if s.get('owner')
    }:
        who.only_owner('say which states only the owner moves tickets to')


def _settings(who: Who, given: Row, before: Row) -> Row:
    unknown = set(given) - set(DEFAULTS)
    if unknown:
        raise Refused(f'Unknown settings: {", ".join(sorted(unknown))}. Known: {", ".join(DEFAULTS)}.')
    _check_kinds(given)
    merged = {**before, **given}
    check_states(merged['states'])
    _check_agents(merged['agents'])
    _check_workers(merged)
    sorting.check(merged['decision_kinds'])
    if merged['permission_mode'] not in ('auto', 'acceptEdits', 'manual', 'plan', 'dontAsk'):
        raise Refused(
            'permission_mode is auto, acceptEdits, manual, plan or dontAsk. Kairos never skips them all.'
        )
    if merged['free_when'] not in ('done', 'landed'):
        raise Refused('free_when is done or landed.')
    if merged['free_when'] == 'landed' and not any(
        s['id'] == 'landed' and s['column'] == 'active' for s in merged['states']
    ):
        raise Refused('With free_when landed, the project needs a state landed, in progress.')
    _owners_rules(who, before, merged)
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
    check_address(repo)
    if repo and (other := by_repo(store, repo)):
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    prefix = re.sub(r'[^A-Z]', '', name.upper())[:4] or id[:3].upper()
    chosen = _settings(who, settings or {}, {**DEFAULTS, 'prefix': prefix})
    with store.change():
        store.add('projects', id=id, name=name, about=about, repo=repo, settings=chosen, created=now())
        store.add(
            'activity', project=id, kind='project', text=f'{name} joined the factory', by=who.name, at=now()
        )
    store.tell('', 'projects')
    return get(store, id)


def update(store: Store, who: Who, id: str, **changes: Any) -> Row:
    who.may_use(id)
    if who.bound:  # limits, commands, where work runs: all of it is the owner's
        who.only_owner("change a project's settings")
    if who.session is not None:
        raise Refused('A session does not change the rules it works under. The owner does.', 403)
    project = get(store, id)
    fields = {
        k: v
        for k, v in changes.items()
        if k in ('name', 'about', 'repo', 'repos', 'archived') and v is not None
    }
    if changes.get('settings'):
        fields['settings'] = _settings(who, changes['settings'], project['settings'])
        _states_in_use(store, id, fields['settings']['states'])
        _agents_in_use(store, id, fields['settings'])
    if 'repo' in fields:
        who.only_owner('move a project to another repository')
        check_address(fields['repo'])
    if 'archived' in fields:
        who.only_owner('archive a project')
    if 'repos' in fields and fields['repos'] != project['repos']:
        who.only_owner("change a project's repositories")
        _check_repos(store, id, fields.get('repo', project['repo']), fields['repos'])
    if fields.get('repo') and (other := by_repo(store, fields['repo'])) and other['id'] != id:
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    if fields:
        with store.change():
            store.set('projects', {'id': id}, **fields)
            _note_main(store, who, id, project['settings'], fields.get('settings', project['settings']))
        store.tell('', 'projects')
    return get(store, id)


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
    there = {one['id'] for one in settings['agents'] if not one.get('lead')}
    there |= {*settings['workers'].values(), *settings['gate_workers'].values()}
    for row in store.all('SELECT key, state, assignee FROM tickets WHERE project = ?', id):
        given = row['assignee']
        if given and not given.startswith('@') and given not in there and row['state'] not in closed:
            raise Refused(f'{row["key"]} is still for {given}. Give it to somebody else first.', 409)


def get(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM projects WHERE id = ?', id)
    if row is None:
        raise missing(f'The project {id}')
    return {**row, 'settings': {**DEFAULTS, **row['settings']}}


def by_repo(store: Store, url: str) -> Row | None:
    """The project this repository belongs to, as its first one or as one more."""
    wanted = repo_key(url)
    rows = store.all('SELECT id, repo, repos FROM projects') if wanted else []
    found = next((row['id'] for row in rows if wanted in _keys(row)), None)
    return get(store, found) if found else None


def _keys(row: Row) -> set[str]:
    return {repo_key(one) for one in [row['repo']] + [r['address'] for r in row['repos']] if one}


def _check_repos(store: Store, id: str, first: str, more: Any) -> None:
    """More repositories of one project: each with a short name of its own and a plain address."""
    if not isinstance(more, list) or not all(isinstance(one, dict) for one in more):
        raise Refused('More repositories are a list, each with a name and an address.')
    names = [str(one.get('name', '')) for one in more]
    if len(set(names)) != len(names) or not all(re.fullmatch(r'[a-z][a-z0-9-]{0,29}', n) for n in names):
        raise Refused('Each further repository needs a short name of its own: small letters, digits, dashes.')
    for one in more:
        if set(one) - {'name', 'address', 'branch'} or not one.get('address'):
            raise Refused('A further repository has a name, an address, and a main branch if it differs.')
        check_address(one['address'])
        other = by_repo(store, one['address'])
        if repo_key(one['address']) == repo_key(first) or (other and other['id'] != id):
            raise Refused(f'The repository {one["address"]} is already in use.', 409)


def places(project: Row) -> list[Row]:
    """Each repository of a project: its name ('' for the first), address and main branch, and `space`:
    what its folders go by on a machine."""
    base = project['settings']['branch']
    first = {'name': '', 'address': project['repo'], 'branch': base, 'space': project['id']}
    return [first] + [
        {
            'name': one['name'],
            'address': one['address'],
            'branch': one.get('branch') or base,
            'space': f'{project["id"]}.{one["name"]}',
        }
        for one in project['repos']
    ]


def counted(n: int, what: str) -> str:
    """A number of things as people say it: 1 session, 2 sessions."""
    return f'{n} {what}{"" if n == 1 else "s"}'


def shown_as(repo: str, branch: str) -> str:
    """A branch of a further repository carries that repository's name, so two never look like one."""
    return f'{repo}:{branch}' if repo else branch


def place(store: Store, id: str, name: str) -> Row:
    found = next((one for one in places(get(store, id)) if one['name'] == name), None)
    if found is None:
        raise Refused(f'This project has no repository called {name}.')
    return found


def overview(store: Store, who: Who) -> list[Row]:
    """Every project this key may see, with how many tickets stand where and how many questions wait."""
    out = []
    for row in store.all('SELECT * FROM projects WHERE archived = 0 ORDER BY name'):
        if not who.sees(row['id']):
            continue
        project = get(store, row['id'])
        column = {s['id']: s['column'] for s in project['settings']['states']}
        counts = dict.fromkeys(COLUMNS, 0)
        for line in store.all(
            'SELECT state, COUNT(*) AS n FROM tickets WHERE project = ? GROUP BY state', row['id']
        ):
            counts[column.get(line['state'], 'backlog')] += line['n']
        waiting = store.one(
            'SELECT COUNT(*) AS n FROM asks WHERE project = ? AND answered IS NULL', row['id']
        )
        busy = store.one(
            'SELECT COUNT(*) AS n FROM sessions WHERE project = ?'
            " AND state IN ('queued', 'starting', 'working')",
            row['id'],
        )
        out.append({**project, 'counts': counts, 'asks': (waiting or {})['n'], 'busy': (busy or {})['n']})
    return out
