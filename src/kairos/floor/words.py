"""What is told to a session: its role text, the prompt of its ticket, and the words of others to it."""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from itertools import groupby
from typing import Any

from kairos import crew, hearing, projects, spoken, tickets, tickets_group
from kairos.errors import Refused
from kairos.floor import returned
from kairos.floor.shared import LAST, MAYBE_HEARD, MOST, ROLES, TOLD_AGAIN, UNHEARD, _cut_to, _job, is_lead
from kairos.store import Row, Store
from kairos.who import GUEST, KAIROS, MEMBER, Who


def role(store: Store, who: Who, project: str, id: str) -> Row:
    """What an agent is told. `version`: of the project's own text; 0 when it has none."""
    who.may_use(project)
    own = store.one('SELECT version FROM docs WHERE project = ? AND path = ?', project, f'roles/{id}')
    try:
        text = role_text(store, project, id)
    except Refused:  # a new agent: nobody wrote it yet
        text = ''
    return {'text': text, 'version': own['version'] if own else 0}


# The factory's roles for a project on its old rules, where the agent moves its ticket (KAI-337).
OLD_ROLES = 'old_rules'


def role_text(store: Store, project: str, role: str) -> str:
    """The project's own version of the role (a document), else the factory's: the one for its flow. A project
    on phases of steps is told that Kairos moves the ticket; one on its old rules is told to move it."""
    own = store.one('SELECT body FROM docs WHERE project = ? AND path = ?', project, f'roles/{role}')
    if own:
        return own['body']
    default = ROLES / f'{role}.md'
    old = ROLES / OLD_ROLES / f'{role}.md'
    if role.isalpha() and old.is_file() and not _on_steps(store, project):
        default = old  # only a role that says something else there: the others have one text for both flows
    if not role.isalpha() or not default.is_file():
        raise Refused(f'There is no role {role}. Write one as the document roles/{role}.')
    return default.read_text()


def _last_words(store: Store, project: str, key: str) -> str:
    """A sentence of what the last session on the ticket said: a review's words, or that it failed and said
    nothing."""
    last = store.one(
        'SELECT role, state, said FROM sessions WHERE project = ? AND ticket = ? AND ours = 1'
        ' ORDER BY started DESC, rowid DESC LIMIT 1',
        project,
        key,
    )  # fmt: skip
    if last is None:
        return ''
    said = ' '.join((last['said'] or '').split())
    if not said:
        how = 'failed' if last['state'] == 'failed' else 'ended'
        return f'Its last session, {last["role"]}, {how} and said nothing.'
    sentence = re.split(r'(?<=[.!?])\s', said, maxsplit=1)[0]
    if len(sentence) > 160:
        sentence = sentence[:157] + '...'
    return f'Its last session, {last["role"]}, said: {sentence}'


def _worker(settings: Row, ticket: Row) -> str:
    """The agent this ticket goes to by itself: the one it was given to, else the one whose turn it is. None
    when a person has it."""
    if crew.is_person(ticket['assignee']):
        return ''
    return ticket['assignee'] or crew.by_state(settings, ticket)


def _role_for(settings: Row, ticket: Row) -> str:
    """Who gets it when nobody is named: also one that a person has and hands on."""
    return _worker(settings, ticket) or crew.by_state(settings, ticket) or crew.FALLBACK


def _judges(settings: Row, ticket: Row, role: str) -> bool:
    """Whether this role is next on the ticket in a state after building: then it judges what was built, and
    builds nothing. Read from the project's own states and workers, so other names work the same."""
    builders = tickets.builder_roles(settings)
    order = [s['id'] for s in settings['states']]
    building = [i for i, id in enumerate(order) if settings['workers'].get(id, '') in builders]
    here = order.index(ticket['state']) if ticket['state'] in order else -1
    return (
        bool(role) and bool(building) and here > max(building) and role not in builders
        and role == crew.by_state(settings, ticket)
    )  # fmt: skip


def _since_hand_over(store: Store, ticket: Row) -> list[str]:
    """What stands on the ticket since its last hand-over: from its last move on, each move and comment."""
    rows = store.all(
        "SELECT * FROM activity WHERE project = ? AND ticket = ? AND kind IN ('move', 'comment')"
        ' ORDER BY id',
        ticket['project'], ticket['key'],
    )  # fmt: skip
    moves = [row['id'] for row in rows if row['kind'] == 'move']
    since = moves[-1] if moves else 0
    return [
        _cut_to(f'{row["by"]}: {row["words"] or row["text"]}', 1000)
        for row in rows if row['id'] >= since
    ]  # fmt: skip


def _judging(store: Store, ticket: Row, settings: Row) -> str:
    """The opening of a session that judges a built ticket: its own work, that building is done by somebody
    else, what stands on the ticket since the last hand-over, and the two ways it may end. On phases of steps
    it says what it found, and Kairos moves the ticket; on its old rules it lands and moves it itself."""
    states = settings['states']
    builders = tickets.builder_roles(settings)
    order = [s['id'] for s in states]
    here = order.index(ticket['state'])
    back = [
        s['title']
        for i, s in enumerate(states)
        if i < here and settings['workers'].get(s['id'], '') in builders
    ]
    done = next(s['title'] for s in states if s['column'] == 'closed')
    since = _since_hand_over(store, ticket)
    lines = '\n'.join(f'- {line}' for line in since) if since else 'Nothing stands on it since then.'
    judging = (
        f'This session judges what is on the branch for {ticket["key"]}. '
        'Another session built it: this one does not build.'
    )
    ends = (
        "It ends one of two ways. Landed: land the branch as the project's landing steps say, and move the "
        f'ticket to "{done}", with one sentence on what you checked. Sent back: comment on the ticket what '
        f'must be repaired, and move it to "{back[-1]}". Any other stop: first a comment on the ticket that '
        'says why, and the ticket is left where it stands.'
    )
    if _on_steps(store, ticket['project']):
        ends = (
            'It ends with `finish`, once: `success` when nothing must be repaired, `failed` when something'
            ' must, or when it stops for any other reason. First comment on the ticket what must be repaired,'
            ' or why it stops. It does not land the branch and does not move the ticket: Kairos moves it,'
            ' by the result.'
        )
    return '\n\n'.join([judging, f'Since its last hand-over:\n{lines}', ends])


def _on_steps(store: Store, project: str) -> bool:
    return projects.get(store, project)['flow'] == projects.STEPS_FLOW


def _lands_by_command(settings: Row) -> bool:
    """Whether a command of the project's phases moves a branch: then a reviewer is not told how to land."""
    return any(step.get('to') for spec in settings['phases'].values() for step in projects.steps_of(spec))


def _ticket_prompt(
    store: Store, ticket: Row, settings: Row, words: str, role: str = '', checks: str = '', left: str = ''
) -> str:
    """What a session on a ticket is told at its start. `checks`: who runs the whole check, and what the last
    review said (`checks.told`). `left`: that the session before it may have left work behind."""
    states = ' -> '.join(s['id'] for s in settings['states'])
    land = settings['land']
    if _judges(settings, ticket, role):
        if _on_steps(store, ticket['project']) and _lands_by_command(settings):
            land = ''
        parts = [
            _judging(store, ticket, settings),
            "What its builder was asked, as the ticket's text. The 'you' in it is that builder, not you:",
            f'Ticket {ticket["key"]}: {ticket["title"]}',
            ticket['body'],
            f'Done when: {ticket["done_when"]}' if ticket['done_when'] else '',
            f'The branch to judge is {ticket["branch"]}; the main branch is {settings["branch"]}.'
            + _starts(settings),
        ]
    else:
        # First why it came back: a step that failed, or a review that moved the ticket itself. Of the two
        # only the latest is told: such a move takes the step away (`returned.after_move`).
        review = (ticket['sent_back'] or {}).get('review')
        asked = f'The last review sent this ticket back. Repair what it asks first:\n\n{review}'
        parts = [
            returned.told(ticket, settings) or (asked if review else ''),
            f'Your ticket is {ticket["key"]}: {ticket["title"]}',
            ticket['body'],
            f'Done when: {ticket["done_when"]}' if ticket['done_when'] else '',
            f'You are on the branch {ticket["branch"]}; the main branch is {settings["branch"]}.'
            + _starts(settings),
        ]
    parts += [
        left,
        tickets_group.said(store, ticket, role),
        f'States a ticket goes through: {states}.',
        f'To make a fresh copy ready: {settings["setup"]}' if settings['setup'] else '',
        f"The project's check: {settings['check']}" if settings['check'] else '',
        checks,
        f'How finished work lands: {land}' if land else '',
        f'From whoever started you: {words}' if words else '',
    ]
    return '\n\n'.join(part for part in parts if part)


def _starts(settings: Row) -> str:
    """Where new work starts, in a project whose tickets start from another branch than the main one."""
    start = projects.start_of(settings)
    return f' New work starts from {start}.' if start != settings['branch'] else ''


def _tell(store: Store, one: Row, kind: str, text: str, said: list[Any], **more: str) -> str:
    """The one way in which words reach a session. `text`: for the orchestrator it is built here from `said`.
    What was said before and no session took goes along when the machine takes this: see `_given`. Answers
    the job."""
    if is_lead(one):
        text = spoken.build(said, _earlier(store, one) if kind == 'start' else [])
    return _job(store, one['machine'], kind, one['id'], {_field(kind): text, **more}, _kept_words(said))


def _field(kind: str) -> str:
    return 'prompt' if kind == 'start' else 'text'


def _kept_words(said: list[Any], here: bool = False) -> list[Row]:
    kept = [spoken.kept([one])[0] if isinstance(one, spoken.Entry) else one for one in said]
    return hearing.said(kept, here)


def _given(store: Store, one: Row, job: Row) -> Row:
    """What its machine gets for this job. Put together only now: by now it is known what the session before
    it did not hear."""
    payload = job['payload']
    if job['kind'] not in ('start', 'say'):
        return payload
    if job['state'] in hearing.OFFERED:  # else it has them, from the time before
        hearing.gather(store, one, job)
    again = job['state'] in (hearing.AGAIN, hearing.RETAKEN)
    if is_lead(one):
        entries = [
            replace(entry, again=(again and not item['here']) or item['maybe'])
            for item in job['entries']
            for entry in spoken.again({'entries': [item['words']]})
        ]
        text = spoken.build(entries, _earlier(store, one) if job['kind'] == 'start' else [])
        return {**payload, _field(job['kind']): text}
    parts = [TOLD_AGAIN] if again else []
    parts.append(payload[_field(job['kind'])])
    before = [item for item in job['entries'] if item['before']]
    for maybe, items in groupby(before, key=lambda item: again or item['maybe']):
        parts += [MAYBE_HEARD if maybe else UNHEARD, *(item['words'] for item in items)]
    return {**payload, _field(job['kind']): '\n\n'.join(parts)}


def _earlier(store: Store, one: Row) -> list[spoken.Entry]:
    """The last messages, for the orchestrator that starts afresh; not those it is told as new."""
    rows = store.all(
        'SELECT * FROM messages WHERE project = ?'
        ' AND job NOT IN (SELECT id FROM jobs WHERE session = ?) ORDER BY id DESC LIMIT 12',
        one['project'],
        one['id'],
    )
    return [entry for row in reversed(rows) for entry in spoken.again(row)]


def _news_entries(store: Store, news: list[Row]) -> list[spoken.Entry]:
    """An answer and the owner's words are never left out. Of the rest the last ones of each side are told, so
    nobody's many lines push out another's, and what is left out is counted."""
    sides = [[n['id'] for n in news if n['invited'] == side][-LAST:] for side in ('', MEMBER, GUEST)]
    last = {id for side in sides for id in side}
    out, gone = [], Counter()
    for one in news:
        if one['id'] in last or one['kind'] == 'decision' or (one['speaker'] == 'owner' and one['words']):
            out += _or_unknown(lambda one=one: _news_entry(store, one), one['ticket'])
        else:
            gone[_key(one['ticket']) or 'the project'] += 1
    if not gone:
        return out
    where = ', '.join(f'{ticket} ({n})' for ticket, n in gone.items())
    return [spoken.by(KAIROS, 'left_out', number=gone.total(), tickets=where[:MOST]), *out]


def _or_unknown(told: Callable[[], list[spoken.Entry]], ticket: str | None) -> list[spoken.Entry]:
    """What cannot be told is told as unknown, with its ticket: the rest, and the owner's answers, still
    arrive."""
    try:
        return told()
    except Exception as problem:
        print(f'kairos: something on {_key(ticket) or "a project"} cannot be told: {problem!r}', flush=True)
        return [spoken.instead(_key(ticket))]


def _news_entry(store: Store, one: Row) -> list[spoken.Entry]:
    ask = store.one('SELECT * FROM asks WHERE id = ?', one['ask']) if one['ask'] else None
    if ask and one['kind'] == 'decision':
        return _answer_entries(ask, _who(one), one['project'])
    return [_asked(ask, one['project'])] if ask else _entries(one)


def _who(one: Row) -> Who:
    """Who did this. Somebody who was invited is told as what they were then: a member or a guest. A Claude
    session is told as a session, also one of a member; but what came from a guest says so."""
    if one['invited'] == GUEST or (one['invited'] and one['speaker'] != 'agent'):
        return Who(one['invited'], one['by'])
    return Who(one['speaker'], one['by']) if one['speaker'] else Who('older', '')


def _entries(one: Row) -> list[spoken.Entry]:
    ticket, who = _key(one['ticket']), _who(one)
    if not one['speaker']:  # from before that was kept; of whom the owner invited it may be known
        answers = one['kind'] == 'decision'
        text = one['text'] if answers else one['text'][:MOST]
        return [spoken.by(who, 'answer' if answers and who.name else one['kind'], text, ticket=ticket)]
    words = one['words'] if who.owner else one['words'][:MOST]
    names = {label: spoken.as_text(name)[:MOST] for label, name in one['names'].items()}
    return [spoken.by(who, one['kind'], words, ticket=ticket, **names)]


def _key(ticket: str | None) -> str:
    """Only a key that looks like one: older questions were kept with any text as their ticket."""
    return ticket if ticket and tickets.is_key(ticket) else ''


def _asked(ask: Row, project: str) -> spoken.Entry:
    """`project`: of the orchestrator that is told. A question can be about another."""
    asker = Who(ask['speaker'] or 'older', ask['by'])
    about = ask['project'] if ask['project'] != project else ''
    text = '' if asker.kind == 'kairos' else ask['question'][:400]
    return spoken.by(asker, ask['says'], text, question=ask['id'], ticket=_key(ask['ticket']), project=about)


def _answer_entries(ask: Row, who: Who, project: str) -> list[spoken.Entry]:
    """The question is whoever asked it. So is the option that was chosen: they wrote it."""
    (asked,) = _or_unknown(lambda: [_asked(ask, project)], ask['ticket'])
    id, text = ask['id'], ask['answer']
    if text not in ask['options']:
        return [asked, spoken.by(who, 'answer', text, question=id)]
    number = str(ask['options'].index(text) + 1)
    asker = Who(asked.kind, asked.name)
    return [
        asked,
        spoken.by(asker, 'option', question=id, option=number, called=text),
        spoken.by(who, 'chose', question=id, option=number),
    ]
