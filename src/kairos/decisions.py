"""Decisions: what was decided, why, and by whom: the owner, an agent, or a rule of Kairos.

A session says what it would do and which kind of decision that is. Whether it may decide that itself is
said here, by the project's list (see `sorting`). What is the owner's becomes a question, in words for the
owner, and is decided when the owner answers it.
"""

from kairos import asks, crew, projects, sorting, tickets
from kairos.errors import Refused, missing
from kairos.store import Row, Store, new_id, now
from kairos.who import Who

WEEK = 7 * 86400.0


def record(
    store: Store,
    who: Who,
    project: str,
    what: str,
    why: str,
    kind: str = '',
    options: list[str] | None = None,
    ticket: str = '',
    session: str = '',
    question: str = '',
    answers: list[str] | None = None,
) -> Row:
    """`session`: for one opened by hand, so its question shows where it came from. `question` and `answers`:
    what the owner is asked, when it is theirs. Without them it goes back to the session."""
    who.may_change(project)
    settings = projects.get(store, project)['settings']
    if not what.strip() or not why.strip():
        raise Refused('Say what you would do, and why.')
    mine = store.one('SELECT * FROM sessions WHERE id = ?', who.session) if who.session else None
    ticket = ticket or tickets.of_session(store, project, who.session or session) or ''
    if ticket:
        tickets.get(store, project, ticket)
    options = [one for one in options or [] if one.strip() and one != what]
    name, sent = sorting.sort(settings, kind.strip(), f'{what}\n\n{why}')
    if sent and not (question.strip() and answers):
        raise Refused(
            f'Not decided: this is for the owner, and nobody asked them yet. They would be told: "{sent}"'
            ' Call this again with `question` and `answers`: one question, and two to four answers, first the'
            f' one you advise.{asks.HOW}'
        )
    with store.change():
        ask = None
        if sent:
            # Also the session's own words: they are what is written down, and the question may say less.
            below = f'What is written down: {what}\n\nWhy this comes to you. {sent}'
            ask = asks.ask(
                store, who, project, question, why, answers, ticket or None, session or None, below,
                advised=answers[0].strip(),  # the first answer is the one advised: the card marks it
            )['id']  # fmt: skip
        else:
            tickets.note(store, project, ticket or None, 'decided', f'Decided: {what}', who)
        id = _add(
            store, project, _maker(settings, who, mine), what=what, why=why, options=options, kind=name,
            sent=sent, ask=ask, ticket=ticket or None, session=who.session or session or None,
        )  # fmt: skip
    return get(store, id)


def from_answer(store: Store, who: Who, ask: Row) -> Row | None:
    """The owner's answer to a question is a decision of the owner, and the question's options are what the
    asker wrote. A member's answer is not the owner's, so it is written down nowhere here."""
    if not who.owner:
        return None
    asker = store.one('SELECT role FROM sessions WHERE id = ?', ask['session']) if ask['session'] else None
    settings = projects.get(store, ask['project'])['settings']
    if asks.is_kairos(ask):  # a question of Kairos itself, such as a limit that was reached
        maker = ('rule', '', ask['by'])
    elif asker:
        one = crew.agent(settings, asker['role'])
        maker = ('agent', one['id'], one['name'])
    else:  # a session somebody opened by hand: that person asked
        maker = ('agent', '', ask['by'])
    id = _add(
        store, ask['project'], maker, what=ask['question'], why=ask['advice'], options=ask['options'],
        ask=ask['id'], ticket=ask['ticket'], session=ask['session'],
    )  # fmt: skip
    return get(store, id)


def by_rule(store: Store, project: str, rule: str, name: str, what: str, why: str, ticket: str | None) -> Row:
    """Something Kairos itself decided, by a rule in its code or a number in the settings."""
    id = _add(store, project, ('rule', rule, name), what=what, why=why, ticket=ticket, options=[])
    return get(store, id)


def _add(store: Store, project: str, maker: tuple[str, str, str], **fields: object) -> str:
    id, (kind, who, name) = new_id(), maker
    store.add(
        'decisions', id=id, project=project, by_kind=kind, by_id=who, by_name=name, at=now(), **fields
    )  # fmt: skip
    store.tell(project, 'decisions')
    return id


def _maker(settings: Row, who: Who, mine: Row | None) -> tuple[str, str, str]:
    """Who decides. A session somebody opened by hand is not that person: they did not decide this."""
    if who.owner:
        return crew.OWNER['kind'], crew.OWNER['id'], crew.OWNER['name']
    if mine:
        one = crew.agent(settings, mine['role'])
        return 'agent', one['id'], one['name']
    return 'agent', '', who.name


def get(store: Store, id: str) -> Row:
    row = store.one(f'{_ALL} WHERE d.id = ?', id)
    if row is None:
        raise missing('That decision')
    return _shown(row)


# The owner's answer is kept with the question, and read from there.
_ALL = 'SELECT d.*, a.answer, a.answered FROM decisions d LEFT JOIN asks a ON a.id = d.ask'


def every(store: Store, who: Who, project: str, before: float = 0, limit: int = 200) -> list[Row]:
    """The newest first. `before`: only those older than this moment."""
    who.may_use(project)
    projects.get(store, project)
    rows = store.all(
        f'{_ALL} WHERE d.project = ? AND (? = 0 OR d.at < ?) ORDER BY d.at DESC, d.rowid DESC LIMIT ?',
        project, before, before, limit,
    )  # fmt: skip
    return [_shown(row) for row in rows]


def _shown(row: Row) -> Row:
    """`by`: who brought it. `decided_by`: who decided it; nobody yet while it waits for the owner."""
    by = {'kind': row['by_kind'], 'id': row['by_id'], 'name': row['by_name']}
    waits = row['ask'] is not None and row['answered'] is None
    decided_by = None if waits else crew.OWNER if row['ask'] or row['overturned'] else by
    keep = ('id', 'project', 'ticket', 'session', 'what', 'why', 'options', 'kind', 'sent', 'ask', 'answer')
    return {
        **{k: row[k] for k in (*keep, 'at', 'overturned', 'instead')},
        'by': by,
        'decided_by': decided_by,
        'state': 'waiting' if waits else 'overturned' if row['overturned'] else 'decided',
    }


def overturn(store: Store, who: Who, id: str, instead: str) -> Row:
    """The owner decides otherwise. The orchestrator hears it from `floor.tell_overturned`."""
    who.only_owner('overturn a decision')
    with store.change():
        one = get(store, id)
        if one['state'] == 'waiting':
            raise Refused('This still waits for your answer. Answer it instead.', 409)
        if one['decided_by']['kind'] == 'person':
            raise Refused('You decided this yourself already.', 409)
        if not instead.strip():
            raise Refused('Say what must hold instead.')
        store.set('decisions', {'id': id}, overturned=now(), instead=instead.strip())
        text = f'Overturned: {one["what"]}\nInstead: {instead.strip()}'
        tickets.note(store, one['project'], one['ticket'], 'overturned', text, who)
    store.tell(one['project'], 'decisions')
    return get(store, id)


def week(store: Store, project: str) -> Row:
    """In the last seven days: how many were sent to the owner, and how many decided without them."""
    row = store.one(
        "SELECT COUNT(CASE WHEN sent != '' THEN 1 END) AS sent,"
        " COUNT(CASE WHEN sent = '' AND by_kind != 'person' THEN 1 END) AS alone"
        ' FROM decisions WHERE project = ? AND at > ?',
        project,
        now() - WEEK,
    )
    return row or {'sent': 0, 'alone': 0}
