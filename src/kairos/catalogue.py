"""The catalogue of upkeep jobs that come with Kairos: one text file each, in kairos/jobs.

A file begins with its facts, one `name: value` a line, then a line of three dashes, then what its session
looks for. A job names no project and no coding agent. Turned on, it is an ordinary line of the schedule
(schedule.py) that keeps the job's id: its `look` stays empty while nobody changed the text by hand, so the
text of the Kairos that runs is the one its session gets. Its other values are a proposal, copied once.
"""

from functools import cache
from pathlib import Path

from kairos import needs
from kairos.errors import Refused
from kairos.store import Row

FOLDER = Path(__file__).parent / 'jobs'
ROLE = 'sweeper'  # the role of every job, which comes with Kairos too
GROUPS = ('Tests', 'Code', 'Text', 'Safety', 'The running product', 'The factory')
# What each file says of its job, and its type. `sentence`: what the page shows. `every` to `findings`: the
# proposal for its line, as in schedule.py. `needs`: the words a machine must have (see needs.py), or empty.
FACTS = {
    'name': str, 'group': str, 'sentence': str, 'every': str, 'day': int, 'at': str,
    'minutes': int, 'cost': float, 'findings': int, 'needs': str.split,
}  # fmt: skip
# And two that a file says only when they hold. `board: yes`: a job whose material is on the board itself,
# such as the rounds of a check. Its session needs the factory's tools, so it stays on a machine. `new: yes`:
# a job that looks only at what came onto the main branch since the session before it, so it does not start
# when nothing did.
BOARD = 'board'
NEW = 'new'
PROPOSED = ('name', 'every', 'day', 'at', 'minutes', 'cost', 'findings')


def read(id: str, text: str) -> Row:
    """One file. A mistake in it is one of Kairos itself, so it is said at once and in full."""
    head, _, look = text.partition('\n---\n')
    told = {
        name.strip(): value.strip() for name, _, value in (one.partition(':') for one in head.split('\n'))
    }
    holds = {name: told.pop(name, '') for name in (BOARD, NEW)}
    wrong = set(told) != set(FACTS) or not set(holds.values()) <= {'', 'yes'}
    if wrong or told['group'] not in GROUPS or not look.strip():
        raise ValueError(f'The job {id} says exactly these, then ---, then its text: {", ".join(FACTS)}')
    facts = {name: kind(told[name]) for name, kind in FACTS.items()}
    needs.check(facts['needs'])
    return {'id': id, **facts, **{name: bool(said) for name, said in holds.items()}, 'look': look.strip()}


@cache
def _read(folder: Path) -> dict[str, Row]:
    found = [read(file.stem, file.read_text()) for file in sorted(folder.glob('*.md'))]
    return {one['id']: one for one in sorted(found, key=lambda one: GROUPS.index(one['group']))}


def jobs() -> dict[str, Row]:
    """Every job by its id, in the order of the groups."""
    return _read(FOLDER)


def get(id: str) -> Row:
    """The job of that id, else a refusal that names those there are."""
    if id not in jobs():
        raise Refused(f'The catalogue has no job {id}. It has: {", ".join(jobs())}.')
    return jobs()[id]


def proposal(id: str) -> Row:
    """The values of a new line made from this job, before anybody changes them."""
    job = get(id)
    return {**{name: job[name] for name in PROPOSED}, 'role': ROLE}


def look_of(line: Row) -> str:
    """What the session of this line looks for: the line's own text, else that of its job as it is now."""
    return line['look'] or jobs().get(line['job'], {}).get('look', '')


def is_gone(line: Row) -> bool:
    """Whether this version of Kairos no longer brings the job of this line, and nobody wrote its text."""
    return bool(line['job']) and not look_of(line)


def needs_of(line: Row) -> tuple[str, ...]:
    """What the machine of this line's session must have."""
    return tuple(jobs().get(line['job'], {}).get('needs', ()))


def may_go_outside(line: Row) -> bool:
    """Whether the session of this line can do its work without the factory's tools. Only of a job of the
    catalogue with its own text is that known: what somebody wrote by hand may ask for anything."""
    job = jobs().get(line['job'])
    return job is not None and not line['look'] and not job[BOARD]


def only_new(line: Row) -> bool:
    """Whether the session of this line looks only at what is new on the main branch. As with
    `may_go_outside`, a text written by hand may ask for anything, so it is never known of that."""
    return not line['look'] and bool(jobs().get(line['job'], {}).get(NEW))


def words() -> list[str]:
    """Every need of the catalogue: each machine is asked for them, so the page can say which it has."""
    return sorted({word for job in jobs().values() for word in job['needs']})
