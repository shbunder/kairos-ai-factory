"""Who runs the whole check of a ticket, and what a next review looks at (KAI-360). The whole check takes
most of a ticket's time, so it runs once in the flow and once at landing, on the merged code.

A builder whose phase has a command after it leaves the whole check to that command. A reviewer is given
what the flow's commands said of the commit it judges, and runs the whole check only when none passed on
it. From its second review on it is given the last one, with its commit. Only a project on phases of steps
is told any of this: on the old rules the agents run the check themselves, as their role texts say. That
no fourth review starts by itself is the rule of the third failure (`phases.SENT_BACK`).
"""

from kairos import pictures, projects, tickets
from kairos.floor import commands, yes
from kairos.floor.shared import _cut_to
from kairos.floor.words import _judges
from kairos.store import Row, Store

OUTPUT = 1000  # signs of a command's last output that a reviewer is given
REPORT = 4000  # signs of the last review's report that the next one is given


def told(store: Store, project: Row, ticket: Row, role: str) -> str:
    """What this role is told of the checks at its start on the ticket; '' when there is nothing to say."""
    settings = project['settings']
    if project['flow'] != projects.STEPS_FLOW:
        return ''
    if _judges(settings, ticket, role):
        parts = [_for_reviewer(store, ticket), _last_review(store, ticket, settings)]
    else:
        parts = [_for_builder(settings, ticket) if role in tickets.builder_roles(settings) else '']
    parts.append(_for_a_look(store, settings, ticket))
    return '\n\n'.join(part for part in parts if part)


def _for_a_look(store: Store, settings: Row, ticket: Row) -> str:
    """A person is asked after this agent how it looks: the question shows the pictures this one hands in."""
    step = projects.look_after(settings, ticket)
    if step is None:
        return ''
    return (
        f'After you, {yes.named(store, step["who"])} is asked how it looks. Hand in one to {pictures.MOST}'
        ' pictures of the commit you pushed, in `pictures` of `finish`: put each in first with the address of'
        ' `upload_address`. Without one your success is refused, also when that commit had pictures before.'
    )


def _for_builder(settings: Row, ticket: Row) -> str:
    spec = projects.phase_of(settings, ticket['state'])
    steps = projects.steps_of(spec) if spec else []
    agent = next((n for n, step in enumerate(steps) if step['kind'] == 'agent'), len(steps))
    after = [step['command'] for step in steps[agent + 1 :] if _judges_branch(step)]
    if not after:
        return 'The whole check is yours: no step of this phase runs it after you. Run it before you hand in.'
    return (
        f'The whole check is not yours: after you, Kairos runs {_named(after)} on the commit you pushed, and'
        ' a failure comes back to this phase. Run only the tests of what you changed, and the linter.'
    )


def _judges_branch(step: Row) -> bool:
    """A command that judges the ticket's own branch. One that moves a branch, or runs in a copy of another,
    is no check of it."""
    return step['kind'] == 'command' and step['where'] == 'ticket' and not step.get('to')


def _named(all_: list[str]) -> str:
    return ' and '.join(f'`{" ".join(command.split())}`' for command in all_)


def _for_reviewer(store: Store, ticket: Row) -> str:
    commit = commands.head_of(store, ticket['project'], ticket['branch']) if ticket['branch'] else ''
    runs = _passed_on(store, ticket, commit)
    if not runs:
        return (
            'The flow has no passing check on the commit this branch is at.'
            ' Run the whole check yourself, once.'
        )
    said = [f'{_named([run["command"]])}: {run["result"]["sentence"]}' for run in runs]
    said += [
        f'The end of what {_named([run["command"]])} said:\n{run["result"]["output"][-OUTPUT:]}'
        for run in runs
        if run['result']['output'].strip()
    ]
    return '\n\n'.join(
        [
            f'The check of the flow passed on commit {commit}. Do not run the whole check again: read the'
            ' change, and run single tests to prove a suspicion. Only when the branch is at another commit,'
            ' run the whole check yourself.',
            *said,
        ]
    )


def _passed_on(store: Store, ticket: Row, commit: str) -> list[Row]:
    """The last run of each of the flow's commands that judged this commit of the ticket's branch, in order.
    Empty when there is none, or when one of them failed: then the commit has no passing check."""
    if not commit:
        return []
    last: dict[str, Row] = {}
    for row in store.all(
        "SELECT payload FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed')"
        " AND json_extract(payload, '$.project') = ? AND json_extract(payload, '$.ticket') = ?"
        ' ORDER BY rowid',
        ticket['project'],
        ticket['key'],
    ):
        given = row['payload']
        result = given.get('result') or {}
        in_branch = given.get('ref') == ticket['branch'] and not given.get('to')
        if in_branch and result.get('commit') == commit and result['outcome'] != 'could not run':
            last[given['command']] = given
    runs = list(last.values())
    return runs if all(run['result']['outcome'] == 'success' for run in runs) else []


def _last_review(store: Store, ticket: Row, settings: Row) -> str:
    """The last review of the ticket in this state: its commit and what it said. '' at the first one. A result
    that a builder handed in here, as one woken up during a review, is no review."""
    builders = tickets.builder_roles(settings)
    rows = store.all(
        'SELECT role, outcome, summary, report, commit_sha FROM results WHERE project = ? AND ticket = ?'
        " AND state = ? AND outcome IN ('success', 'failed') ORDER BY at DESC, rowid DESC",
        ticket['project'],
        ticket['key'],
        ticket['state'],
    )
    last = next((row for row in rows if row['role'] not in builders), None)
    if last is None:
        return ''
    since = (
        f'judged commit {last["commit_sha"]}. Look only at what changed since that commit, and at whether the'
        ' problems it named are gone.'
        if last['commit_sha']
        else 'judged a commit that is not known. See whether the problems it named are gone, and read the'
        ' whole change.'
    )
    return '\n\n'.join(
        part
        for part in (
            f'This ticket was reviewed before. The last review {since}',
            f'Its result was {last["outcome"]}: {last["summary"]}',
            _cut_to(last['report'], REPORT),
        )
        if part
    )
