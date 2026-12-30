"""Machines: what each one reports (its plan, versions, repositories and branches), and what the hub keeps."""

from collections.abc import Callable
from typing import Any

from kairos import PROTOCOL, __version__, catalogue, clock, landed, needs, projects, tickets
from kairos.errors import Refused, missing
from kairos.floor import finished
from kairos.floor.shared import MANY, NAME, ON, WHY, _fits, _job, _short, _sized
from kairos.store import Row, Store, now
from kairos.who import Who

BEFORE = 30.0  # a runner that does not say when it looked did so at most this many seconds ago


LINES = 8000  # signs of the plan, of the windows of the Claude plan and of what the agents offer, as JSON


ACCOUNT = 64  # signs of the mark of a Claude account a machine gives: a hash, in hex


SETUP = 20000  # signs of what a machine says of the setup of its repositories, as JSON


def machines(store: Store) -> list[Row]:
    """What a machine reported in a wrong type before that was refused counts as not reported."""
    rows = store.all('SELECT * FROM machines ORDER BY id')
    rows = [{**row, 'report': _fitting(row['report'])} for row in rows]
    return [
        {
            **row,
            'on': now() - row['seen'] < ON,
            'installing': holding(row['report']),
            'name': row['report'].get('name') or row['id'],
            'kind': row['report'].get('kind') or 'server',
            'refused': refusal(row['report']),
        }
        for row in rows
    ]


def could_call(store: Store) -> bool:
    """Whether the hub has been at work long enough for each machine that is on to have called in. Before
    that, a machine not seen for long may be on: it was the hub that was away."""
    return clock.up_for(store) >= ON


def seen_again(store: Store, name: str) -> None:
    """Just before `seen` of a machine is written, wherever that is. When the machine was off, as a laptop
    that slept is, the silence of its sessions at work counts from now (`at_work`, for `stuck` in
    floor/sessions.py): nothing could be heard of them meanwhile. The stretch it was off is kept, for At
    work."""
    row = store.one('SELECT seen FROM machines WHERE id = ?', name)
    if row and now() - row['seen'] >= ON:
        if row['seen']:  # one never seen before was not off: it was not there (At work's line of places)
            store.add('machine_off', machine=name, start=row['seen'], end=now())
        store.set('sessions', {'machine': name, 'ours': 1, 'state': 'working'}, at_work=now())


def ask_words(store: Store, name: str) -> list[str]:
    """The needs in use and those of the catalogue of jobs, for the answer to a machine's report. The machine
    looks for them and says in its next report which it has. What it is asked is kept, so that this next
    report counts as its answer to them."""
    own = catalogue.words()
    words = sorted({*own, *needs.in_use(store)[: needs.TOTAL - len(own)]})
    row = store.one('SELECT words_asked FROM machines WHERE id = ?', name)
    if row and row['words_asked'] != words:
        store.set('machines', {'id': name}, words_asked=words)
    return words


def has_answered(machine: Row, words: tuple[str, ...]) -> bool:
    """Whether this machine said, one way or the other, whether it has these needs. A runner from before needs
    says nothing of them and never will: that is its answer."""
    told = machine['report'].get('has')
    return told is None or set(words) <= {*machine['words_answered'], *told}


def _is_hold(value: Any) -> bool:
    """What an install holding a machine tells: its start and its lease, and nothing else of any size."""
    return (
        type(value) is dict
        and len(value) <= 2
        and all(type(value.get(k)) in (int, float) for k in ('since', 'lease'))
    )


def holding(report: Row) -> Row | None:
    """The install that holds this machine now, as its runner reports it: nothing new starts there while its
    lease is in time. None when no install holds it, or when the lease has run out (a killed install)."""
    told = report.get('installing')
    if type(told) is not dict or type(told.get('lease')) not in (int, float) or told['lease'] <= now():
        return None
    return {'since': told.get('since'), 'lease': told['lease']}


def is_installing(store: Store, name: str) -> bool:
    """Whether an install holds this machine now: no new program starts on it, nor words go to one."""
    return any(m['id'] == name and m['installing'] for m in machines(store))


def _allows(one: Row, repos: list[Row], sees: Callable[[str], bool]) -> Row:
    """The projects, of those somebody sees, that this machine's runner.toml allows, by the repositories it
    reports. A runner that reports none says nothing of them, so there is no key."""
    told = one['report'].get('repos')
    if told is None:
        return {}
    return {'allows': [row['id'] for row in repos if sees(row['id']) and projects.allowed(row['repo'], told)]}


def _together(every: list[Row]) -> dict[str, list[str]]:
    """Each machine that gives a mark of a Claude account, by id: the ids of the machines that give the same
    mark, the machine itself among them. A machine that gives none is with nobody, so it is not here."""
    by_mark: dict[str, list[str]] = {}
    for one in every:
        if mark := one['report'].get('account'):
            by_mark.setdefault(mark, []).append(one['id'])
    return {
        one['id']: sorted(by_mark[one['report']['account']]) for one in every if one['report'].get('account')
    }


def _told_of(report: Row, who: Who) -> Row:
    """What of a machine's report this viewer may be told: the mark of its Claude account is the owner's."""
    return _run_as_for({k: v for k, v in report.items() if k != 'account' or who.owner}, who)


def machines_for(store: Store, who: Who) -> list[Row]:
    """What somebody sees of them. The machines are the owner's: others see which are there and on, how full
    the plan is, which machines share a plan, and what is set up for their own projects. Only the owner is
    told the mark of a Claude account."""
    every = machines(store)
    repos = store.all("SELECT id, repo FROM projects WHERE repo != ''")
    together = _together(every)
    if not who.bound:
        return [
            {
                **{k: v for k, v in one.items() if k not in ('words_asked', 'words_answered')},
                'report': {**_told_of(one['report'], who), **_allows(one, repos, lambda _: True)},
                'together': together.get(one['id'], []),
            }
            for one in every
        ]
    if not who.roles:
        return []
    out = []
    for one in every:
        report = _run_as_for(
            {k: v for k, v in one['report'].items() if k in ('agents', 'plan', 'runner', 'run_as')}, who
        )
        setup = one['report'].get('setup') or {}
        report['setup'] = {k: v for k, v in setup.items() if who.sees(k)}
        report.update(_allows(one, repos, who.sees))
        out.append({
            **{k: one[k] for k in ('id', 'name', 'kind', 'on', 'seen')},
            'report': report,
            'together': together.get(one['id'], []),
        })  # fmt: skip
    return out


def plans_of(machines_: list[Row]) -> list[Row]:
    """The Claude plans, each shown once: the machines that share an account are named together, and show the
    numbers of the newest reading among those that are on. With none on, the newest there is, and `from` says
    when it was read; an off machine never brings older numbers forward. A machine that gives no mark stands
    by itself, and a plan that no machine has read is not shown."""
    groups: dict[tuple[str, ...], list[Row]] = {}
    for one in machines_:
        groups.setdefault(tuple(one.get('together') or [one['id']]), []).append(one)
    out = []
    for members in groups.values():
        readable = [one for one in members if one['report'].get('plan')]
        on = [one for one in readable if one['on']]
        pool = on or readable
        if not pool:
            continue
        best = max(pool, key=_read_at)
        out.append({
            'machines': [{'id': one['id'], 'name': one['name'], 'on': one['on']} for one in members],
            'plan': best['report']['plan'],
            'from': None if on else _read_at(best),
        })  # fmt: skip
    return out


def _read_at(one: Row) -> float:
    """When the plan of a machine was read: the time its runner gives for the numbers, else its report's."""
    return max((line.get('seen') or 0 for line in one['report'].get('plan') or []), default=0) or one['seen']


def one_machine(store: Store, name: str) -> Row:
    found = next((m for m in machines(store) if m['id'] == name), None)
    if found is None:
        raise missing(f'The machine {name}')
    return found


def machine_name(store: Store, id: str) -> str:
    """The name of a machine; its id when it is gone."""
    return next((m['name'] for m in machines(store) if m['id'] == id), id)


def _same_version(has: str, want: str) -> bool:
    """Whether a runner has the version of the factory. Both say their commit: then it must be the same
    commit. A runner from before the commit was in the version says only the count, which is then all
    there is to compare, so it keeps working as it did."""
    if '+' in has and '+' in want:
        return has == want
    return has.split('+')[0] == want.split('+')[0]


# What `refusal` asks of a machine, in words for a sentence that lists what a machine must have.
WORKS_WITH = "have a Kairos that works with the factory's"


def refusal(report: Row) -> str:
    """Why a runner with this report may not work for the factory, in one sentence that names the side that is
    behind; '' when it may. A runner that says its protocol works with any commit of the same number. One that
    says none is held to the same version, as it was before the number."""
    told = report.get('protocol')
    if type(told) is not int:
        has = report.get('runner', '')
        if _same_version(has, __version__):
            return ''
        return (
            f'This machine has Kairos {has or "of a version it does not say"}, and the factory has'
            f' {__version__}. Bring the same one here: `uv tool upgrade kairos`, and start the runner again.'
        )
    if told == PROTOCOL:
        return ''
    if told < PROTOCOL:  # the machine is behind: the command is run there
        return (
            f'This machine speaks protocol {told} of Kairos, and Kairos speaks {PROTOCOL}. Upgrade Kairos on'
            ' this machine: `uv tool upgrade kairos`, and start the runner again.'
        )
    return (  # the factory is behind: nothing is run on a machine
        f'This machine speaks protocol {told} of Kairos, and the factory speaks {PROTOCOL}: the factory is'
        ' behind. Put the newer Kairos on the factory, then restart it.'
    )


def refused_by(store: Store, name: str) -> str:
    """Why the machine's last report refuses it work, as `check_version` says it; '' when it may take work.
    A machine that never reported is refused too."""
    row = store.one('SELECT report FROM machines WHERE id = ?', name)
    return refusal(_fitting(row['report']) if row else {})


def check_version(store: Store, name: str, told: Row | None = None) -> None:
    """A runner works for the factory only when it speaks the same protocol (see `refusal`): so each knows all
    the other says. `told`: what the runner says of itself when it starts. It is kept, so the page shows which
    version that machine has and why it is refused, but the machine does not count as on."""
    with store.change():
        row = store.one('SELECT seen, report FROM machines WHERE id = ?', name)
        if told is not None:
            row = {'seen': row['seen'] if row else 0, 'report': _kept(told)}
            store.put('machines', ('id',), id=name, **row)
    said = refusal(_fitting(row['report']) if row else {})
    if said:
        raise Refused(said, 409)


def _is_plan(value: Any) -> bool:
    """Each line: its percent, its reset in unix seconds or none, and when it was read (`seen`, unix seconds).
    A runner that does not say when is an older one, and then the time of its report counts."""
    return type(value) is list and all(
        type(line) is dict
        and type(line.get('percent', 0)) in (int, float)
        and type(line.get('reset_at')) in (int, float, type(None))
        and type(line.get('seen', 0)) is int
        for line in value
    )


def _is_windows(value: Any) -> bool:
    """Plain numbers and words only: which window and what it is called, how long it lasts in seconds, percent
    used, and the reset and read times in unix seconds. A line without a length is from an older runner: it
    holds nothing, and it is no error."""
    return type(value) is list and all(
        type(one) is dict
        and type(one.get('window')) is str
        and type(one.get('label', '')) is str
        and ('length' not in one or (type(one['length']) in (int, float) and one['length'] > 0))
        and type(one.get('used')) in (int, float)
        and type(one.get('resets')) is int
        and type(one.get('seen')) is int
        for one in value
    )


def _is_names(value: Any) -> bool:
    return _shape_names(value) and len(value) <= MANY and all(_fits(one, NAME) for one in value)


def _shape_names(value: Any) -> bool:
    return type(value) is list and all(type(one) is str for one in value)


def _shape_where(value: Any) -> bool:
    """Per coding agent: whether it works outside the machine (`far`), and what that place is (`place`)."""
    return type(value) is dict and all(
        type(k) is str
        and type(v) is dict
        and set(v) == {'far', 'place'}
        and type(v['far']) is bool
        and type(v['place']) is str
        for k, v in value.items()
    )


def _is_where(value: Any) -> bool:
    return (
        _shape_where(value)
        and len(value) <= MANY
        and all(_fits(k, NAME) and _fits(v['place'], NAME) for k, v in value.items())
    )


def _shape_far_has(value: Any) -> bool:
    """Per coding agent that works outside the machine: the needs that place has, as plain words."""
    return type(value) is dict and all(type(k) is str and _shape_names(v) for k, v in value.items())


def _is_far_has(value: Any) -> bool:
    return (
        _shape_far_has(value)
        and len(value) <= MANY
        and all(
            _fits(k, NAME) and len(v) <= needs.MOST and all(_fits(w, NAME) for w in v)
            for k, v in value.items()
        )
    )


def _is_offers(value: Any) -> bool:
    """Per coding agent, what the owner can choose for it: the models, each as its program takes it (`id`)
    and as people call it (`name`), and which of the words of projects.EFFORTS it takes."""
    return type(value) is dict and all(
        type(agent) is str
        and type(one) is dict
        and set(one) == {'models', 'efforts'}
        and _shape_names(one['efforts'])
        and type(one['models']) is list
        and all(
            type(model) is dict and set(model) == {'id', 'name'} and _shape_names([*model.values()])
            for model in one['models']
        )
        for agent, one in value.items()
    )


# As whom a machine's sessions run. Any other word is no answer: it is left out, and the page says
# that it is not known. The owner is told the word the runner said. Anybody else is told the word of their own
# (`person`), so that "you" is never said to someone who is not the owner.
RUN_AS = ('owner', 'user')


_TOLD_OTHERS = {'owner': 'person', 'user': 'user'}


def _run_as_for(report: Row, who: Who) -> Row:
    """The field as this viewer may be told it: in words true for them, and nothing more."""
    if report.get('run_as') not in RUN_AS or who.owner:
        return report
    return {**report, 'run_as': _TOLD_OTHERS[report['run_as']]}


# What a machine says about itself, and what each thing must be. Every project's round reads this.
_REPORT: dict[str, Callable[[Any], bool]] = {
    **dict.fromkeys(('name', 'kind', 'version', 'system', 'runner', 'model'), lambda v: _fits(v, NAME)),
    'protocol': lambda v: type(v) is int,
    'trouble': lambda v: _fits(v, WHY),  # cut before it is checked: see _kept
    'agents': _is_names,
    'has': lambda v: _shape_names(v) and len(v) <= needs.TOTAL and all(_fits(w, NAME) for w in v),
    'where': _is_where,
    'far_has': _is_far_has,
    'offers': _sized(_is_offers, LINES),
    'room': lambda v: type(v) is int,
    'horae': lambda v: type(v) is int,
    'plan': _sized(_is_plan, LINES),
    'windows': _sized(_is_windows, LINES),
    'signed_in_until': lambda v: type(v) in (int, float),
    'setup': _sized(lambda v: type(v) is dict, SETUP),
    'repos': _is_names,
    'installing': _is_hold,  # an install holds this machine: see runner/installing.py
    'run_as': lambda v: type(v) is str,  # a word of RUN_AS, or not known: see _kept
    'account': lambda v: _fits(v, ACCOUNT),  # the mark of the Claude account: owner only, see machines_for
}


def _fitting(told: Row) -> Row:
    return {name: told[name] for name, fits in _REPORT.items() if name in told and fits(told[name])}


# What each field is, whatever its size: a value that is this and is too large is refused as too large.
_SHAPE: dict[str, Callable[[Any], bool]] = {
    **dict.fromkeys(
        ('name', 'kind', 'version', 'system', 'runner', 'model', 'trouble'), lambda v: type(v) is str
    ),
    'protocol': lambda v: type(v) is int,
    'agents': _shape_names,
    'has': _shape_names,
    'where': _shape_where,
    'far_has': _shape_far_has,
    'offers': _is_offers,
    'room': lambda v: type(v) is int,
    'horae': lambda v: type(v) is int,
    'plan': _is_plan,
    'windows': _is_windows,
    'signed_in_until': lambda v: type(v) in (int, float),
    'setup': lambda v: type(v) is dict,
    'repos': _shape_names,
    'installing': _is_hold,
    'account': lambda v: type(v) is str,
}


def _kept(told: Row) -> Row:
    """A field that is empty (null) counts as not given. An unknown word for `run_as` counts as not known, and
    is left out without refusing the rest of the report. A `trouble` too long is cut, and says so. Any other
    field of the wrong type, or too large, refuses the report, and says which."""
    if type(told.get('trouble')) is str:
        told = {**told, 'trouble': _short(told['trouble'])}
    out = _fitting(told)
    if out.get('run_as') not in RUN_AS:
        out.pop('run_as', None)
    left = [name for name in _REPORT if told.get(name) is not None and name not in out and name != 'run_as']
    wrong = [name for name in left if not _SHAPE[name](told[name])]
    large = [name for name in left if name not in wrong]
    problems = []
    if wrong:
        problems.append(f'has the wrong type: {", ".join(wrong)}.')
    if large:
        problems.append(f'is too large: {", ".join(large)}.')
    if problems:
        raise Refused(f'What this machine says about itself {" and ".join(problems)}')
    return out


def _see_branches(store: Store, name: str, project: str, found: list[Row]) -> None:
    if store.one('SELECT id FROM projects WHERE id = ?', project) is None:
        return
    here = store.all('SELECT name, data FROM branches WHERE project = ? AND machine = ?', project, name)
    before = {r['name']: r['data'] for r in here}
    after = {b['name']: b for b in found}
    finished.see(store, project, before, after)
    # A server may delete a branch once it is merged. That this machine saw it on the main branch is kept.
    after |= {n: {**b, 'gone': True} for n, b in before.items() if n not in after and landed.stays_known(b)}
    if before == after:
        return
    for gone in before:
        store.run('DELETE FROM branches WHERE project = ? AND machine = ? AND name = ?', project, name, gone)
    for shown, branch in after.items():
        store.add('branches', project=project, machine=name, name=shown, data=branch, seen=now())
    store.tell(project, 'branches')


def branches(store: Store, who: Who, project: str) -> list[Row]:
    """One line per branch, with every machine it is on and the ticket it is for."""
    who.may_use(project)
    rows = tickets.board(store, who, project)
    by_branch = {t['branch']: t['key'] for t in rows if t['branch']}
    out: dict[str, Row] = {}
    for row in store.all('SELECT * FROM branches WHERE project = ? ORDER BY name', project):
        data = row['data']
        if data.get('gone'):
            continue
        line = out.setdefault(
            row['name'],
            {
                'name': row['name'],
                'ticket': by_branch.get(row['name']),
                'places': [],
                'ahead': 0,
                'behind': 0,
                'at': 0,
            },
        )
        line['places'].append(
            {'machine': row['machine'], **{k: data.get(k) for k in ('folder', 'dirty', 'remote')}}
        )
        if data.get('at', 0) >= line['at']:
            line.update({k: data.get(k) for k in ('ahead', 'behind', 'at', 'subject', 'files')})
    return sorted(out.values(), key=lambda b: -b['at'])


def ask_to_look(store: Store, project: str, about: Row | None = None) -> bool:
    """Leaves a job for each machine that is on and works with this project: fetch now, and tell what you
    see. Says whether there is one. A job that still waits there is enough. `about`: what else it is asked,
    such as whether the work of a landing is on its branch (`looks.differs`)."""
    asked, wanted = False, {'project': project, **(about or {})}
    for one in machines(store):
        if not one['on'] or project not in (one['report'].get('setup') or {}):
            continue
        asked = True
        waiting = store.all(
            "SELECT payload FROM jobs WHERE machine = ? AND kind = 'see' AND state = 'waiting'", one['id']
        )
        if wanted not in [job['payload'] for job in waiting]:
            _job(store, one['id'], 'see', '', wanted)
    return asked
