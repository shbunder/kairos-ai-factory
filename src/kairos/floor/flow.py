"""The strip of a ticket's phases (KAI-317): each phase of the project's flow with its steps, what came of
each round of it (the result, its time and report), and one sentence: what runs now and what comes next.

A round is a result an agent handed in, a run of a command, or the answer of a person, by the kind of step.
Rounds of a phase stay in order, so a ticket sent back shows both its rounds. Read only: the phase's
progress is read as the phases keep it (`phases.progress_of`), and nothing here moves a ticket.
"""

from dataclasses import dataclass
from typing import Any

from kairos import projects
from kairos.floor import phases, yes
from kairos.store import Row, Store

SENTENCE = 160  # the most characters of the one sentence about a ticket
LABEL = 80  # the most characters of a command's text that the strip shows as the step's name


@dataclass(frozen=True)
class _Where:
    """What the strip reads, for one ticket: its project, its settings and its place in the flow."""

    store: Store
    project: str
    key: str
    settings: Row
    here: str  # the ticket's state
    place: dict[str, int]  # each state's place in the project's order
    progress: Row | None  # the ticket's progress in its own phase; None when that state has no phase


def of_ticket(store: Store, project: str, ticket: Row, settings: Row, why: Row | None) -> Row:
    """The phases of the project's flow in order, and the sentence about the ticket. Empty when the project
    has no phases: its ticket keeps its results as they are."""
    shown = [s for s in settings['states'] if projects.phase_of(settings, s['id'])]
    if not shown:
        return {'phases': [], 'sentence': ''}
    here = ticket['state']
    progress = (
        phases.progress_of(store, project, ticket['key'], here) if projects.phase_of(settings, here) else None
    )
    where = _Where(
        store,
        project,
        ticket['key'],
        settings,
        here,
        {s['id']: n for n, s in enumerate(settings['states'])},
        progress,
    )
    out = [_phase(where, state) for state in shown]
    return {'phases': out, 'sentence': _sentence(where, ticket, why, out)}


def _phase(where: _Where, state: Row) -> Row:
    """One phase: where the ticket stands in it, and each step with its rounds."""
    spec = projects.phase_of(where.settings, state['id'])
    names = {one['id']: one['name'] for one in where.settings['agents']}
    worker = where.settings['workers'].get(state['id'], '')
    steps = projects.steps_of(spec)
    agent_at = next((n for n, step in enumerate(steps) if step['kind'] == 'agent'), -1)
    if where.here == state['id']:
        at = 'now'
    elif where.place[where.here] > where.place[state['id']]:
        at = 'passed'
    else:
        at = 'later'
    out = []
    for n, step in enumerate(steps):
        if step['kind'] == 'agent':
            rounds = _agent_rounds(where, state['id']) if n == agent_at else []
            label = names.get(worker, worker) or 'An agent'
        elif step['kind'] == 'person':
            rounds = _answers(where, state['id'], n)
            label = _person(where, step)
        elif step['kind'] == 'wait':
            rounds, label = [], f'Until it is on {step["on"]}'
        else:
            rounds = _command_rounds(where, state['id'], n)
            label = _cut(' '.join(step['command'].split()), LABEL)
        out.append(
            {
                'index': n,
                'kind': step['kind'],
                'label': label,
                'minutes': step.get('minutes'),
                'to': step.get('to', ''),
                'status': _status(where, at, n, rounds),
                'rounds': rounds,
                # the tickets its command runs for now, beside this one (KAI-364)
                'with': _with(where, state['id'], n, step) if at == 'now' else [],
            }
        )
    return {
        'state': state['id'],
        'title': state['title'],
        'at': at,
        'back': spec.get('back', ''),
        'steps': out,
    }


def _with(where: _Where, state: str, n: int, step: Row) -> list[str]:
    if step['kind'] != 'command':
        return []
    return phases.with_now(where.store, where.project, where.key, state, n)


def _status(where: _Where, at: str, n: int, rounds: list[Row]) -> str:
    """A step is done, now, next, or failed: failed when its last round failed and the ticket is not in its
    phase now; a phase the ticket has passed is done."""
    if at == 'passed':
        return 'done'
    if at == 'later':
        return 'failed' if rounds and rounds[-1]['outcome'] != 'success' else 'next'
    done_to = where.progress['at'] if where.progress else 0
    if n < done_to:
        return 'done'
    return 'now' if n == done_to else 'next'


def _agent_rounds(where: _Where, state: str) -> list[Row]:
    """The results the agent handed in on the ticket in this state, in order: every round is kept."""
    rows = where.store.all(
        'SELECT * FROM results WHERE project = ? AND ticket = ? AND state = ? ORDER BY at, rowid',
        where.project,
        where.key,
        state,
    )
    return [
        {
            'outcome': row['outcome'],
            'summary': row['summary'],
            'report': row['report'],
            'seconds': row['seconds'],
            'at': row['at'],
            'machine': row['machine'],
            'commit': row['commit_sha'],
            'role': row['role'],
        }
        for row in rows
    ]


def _command_rounds(where: _Where, state: str, n: int) -> list[Row]:
    """The runs of the command step `n` of the ticket's phase in this state, in order."""
    rows = where.store.all(
        "SELECT * FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed')"
        " AND json_extract(payload, '$.project') = ? AND json_extract(payload, '$.ticket') = ?"
        " AND json_extract(payload, '$.state') = ? AND json_extract(payload, '$.step') = ?"
        ' ORDER BY finished, rowid',
        where.project,
        where.key,
        state,
        n,
    )
    return [_run(row) for row in rows if row['payload'].get('result')]


def _person(where: _Where, step: Row) -> str:
    name = yes.named(where.store, step['who'])
    return f'{name[:1].upper()}{name[1:]}' + (', on how it looks' if step['look'] else '')


def _answers(where: _Where, state: str, n: int) -> list[Row]:
    """What was said to the questions of this step, in order."""
    return [
        {
            'outcome': 'success' if yes.said(row)[0] == yes.YES else 'failed',
            'summary': f'{yes.who_said(row)} answered: {row["answer"]}',
            'report': '',
            'seconds': max(0.0, row['answered'] - row['at']),
            'at': row['answered'],
            'machine': '',
            'commit': row['pictures_of'],
            'role': 'person',
        }
        for row in yes.rounds(where.store, where.project, where.key, f'{state}/{n}')
    ]


def _run(row: Row) -> Row:
    """One run of a command, as a round: its sentence, its output, and its commit."""
    given: dict[str, Any] = row['payload']['result']
    finished = row['finished'] or row['created']
    return {
        'outcome': given.get('outcome', 'could not run'),
        'summary': given.get('sentence', ''),
        'report': given.get('output', ''),
        'seconds': max(0.0, finished - (row['taken'] or row['created'])),
        'at': finished,
        'machine': row['machine'],
        'commit': given.get('commit', ''),
        'role': 'command',
        'with': row['payload'].get('with', []),  # the tickets it ran for too (KAI-364)
    }


def _sentence(where: _Where, ticket: Row, why: Row | None, shown: list[Row]) -> str:
    """What runs now, and what comes next, in one sentence."""
    states = where.settings['states']
    title = {s['id']: s['title'] for s in states}
    here = where.here
    if states[where.place[here]]['column'] == 'closed':
        return _end(f'Nothing runs on it: it is {title[here]}')
    if where.progress is None:  # a state without a phase: what comes next is the first phase after it
        ahead = [p for p in shown if where.place[p['state']] > where.place[here]]
        lead = (why['text'] if why else f'Nothing runs in {title[here]}').rstrip('.')
        return _end(f'Now: {lead}' + (f'. Next: {ahead[0]["title"]}' if ahead else ''))
    if where.progress['stuck']:
        why_stuck = 'the third failure' if where.progress['how'] == phases.THIRD else 'it could not run'
        return _end(f'Now: the orchestrator chooses what comes next, after {why_stuck}')
    steps = next(p['steps'] for p in shown if p['state'] == here)
    at = min(where.progress['at'], len(steps) - 1)
    if ticket['waits_for']:
        now = f'Waits for {", ".join(ticket["waits_for"])}'
    elif why and not why.get('starts'):
        now = why['text'].rstrip('.')
    else:
        step = steps[at]
        now = f'{step["label"]} runs on it' if step['kind'] == 'command' else f'{step["label"]} works on it'
    return _end(f'Now: {now}. Next: {_next(where, steps, at)}')


def _next(where: _Where, steps: list[Row], at: int) -> str:
    """The step after the current one, or else the state after the phase."""
    if at + 1 < len(steps):
        return steps[at + 1]['label']
    after = [s for s in where.settings['states'] if where.place[s['id']] > where.place[where.here]]
    return after[0]['title'] if after else 'nothing'


def _end(text: str) -> str:
    """The sentence, with its full stop, and at most SENTENCE characters."""
    return _cut(text.rstrip('.'), SENTENCE) + '.'


def _cut(text: str, most: int) -> str:
    """The text, shortened with an ellipsis when it is longer than `most`."""
    return text if len(text) <= most else text[: most - 1].rstrip() + '…'
