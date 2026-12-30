"""What a command that moves a branch is judged on: a look at the server from after it ended (KAI-384).

One way for the commands of a ticket's phase (`phases.settle`) and those of a line of the schedule
(`commands.settle_moves`). What a machine reports of its branches is no proof: it fetches only every few
minutes, so that may be from before the push. The machine of the command looks as soon as it ended, and hands
that in with its result (`server`, read by `commands.looked`). Where it could not, the machines that are on
are asked to look now, in a job of kind `see` made after the command ended, so no clock is compared.
"""

from kairos import hearing, projects
from kairos.floor.machines import ask_to_look, machine_name, machines
from kairos.store import Row, Store, now

LOOK_AGAIN = 60.0  # seconds before the machines are asked again, when none could look at the server


def differs(store: Store, row: Row, branch: str, head: str) -> list[str] | None:
    """Why the work of the command `row` is not on the branch it moved (`to`), as a machine saw the server
    after it ended; empty when it is all there; None while no machine has looked since. The work is `branch`;
    where that is '', or the server has it no more, it is the commit `head`. When the command's own machine
    could not look, each machine that is on is asked. One that sees the work there is enough. Else it waits
    for the answers of the others that are on. When none of them could look, they are asked again."""
    given = row['payload']
    to, asked = given['to'], asked_about(store, row['id'])
    saw = [
        (one['machine'], one['payload']['server'])
        for one in (row, *asked)
        if one['payload'].get('server') and _is_about(one['payload']['server'], branch, to)
    ]
    if any(looked['landed'] for _, looked in saw):
        return []
    if still_looks(store, asked):
        return None
    if saw:
        return [not_there(looked, machine_name(store, machine)) for machine, looked in saw]
    ask_again(store, given['project'], asked, {'of': row['id'], 'branches': branch, 'to': to, 'head': head})
    return None


def tip_seen(store: Store, row: Row) -> str:
    """Where the branch that the command `row` moved was on the server, as the last machine that looked after
    it ended saw it; '' when none said (a runner from before KAI-320)."""
    to = row['payload'].get('to', '')
    tips = [
        one['payload']['server']['tip']
        for one in (row, *asked_about(store, row['id']))
        if (one['payload'].get('server') or {}).get('to') == to and one['payload']['server'].get('tip')
    ]
    return tips[-1] if tips else ''


def asked_about(store: Store, of: str) -> list[Row]:
    """The looks at the server that the machines were asked for about `of`, in order."""
    return store.all(
        "SELECT * FROM jobs WHERE kind = 'see' AND json_extract(payload, '$.of') = ? ORDER BY rowid", of
    )


def still_looks(store: Store, asked: list[Row]) -> bool:
    """Whether a machine that is on has not answered yet."""
    on = {one['id'] for one in machines(store) if one['on']}
    return any(row['machine'] in on and row['state'] in (*hearing.OFFERED, *hearing.IN_HAND) for row in asked)


def ask_again(store: Store, project: str, asked: list[Row], about: Row) -> None:
    """Asks the machines that are on to look now, at most once every LOOK_AGAIN seconds."""
    if not asked or now() - asked[-1]['created'] >= LOOK_AGAIN:
        ask_to_look(store, project, about)


def _is_about(looked: Row, branch: str, to: str) -> bool:
    return looked['branch'] == branch and looked['to'] == to


def not_there(looked: Row, name: str) -> str:
    """Why the work is not on the branch, as the machine `name` saw the server (`commands.looked`)."""
    branch, to = looked['branch'], looked['to']
    saw = f'as {name} saw it after the command ended.'
    if not looked['commit']:
        return f'{branch or "The commit of the run"} is not on the server, {saw}'
    if not looked['ahead']:
        return f'There is no branch {to} on the server, {saw}'
    count = projects.counted(looked['ahead'], 'commit')
    return f'{count} of {branch or "the run"} not on {to} on the server, {saw}'
