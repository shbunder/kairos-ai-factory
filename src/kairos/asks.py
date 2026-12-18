"""Questions for the owner. A session asks, only the owner answers, and the answer goes back to it."""

from kairos import projects, tickets
from kairos.errors import Refused, missing
from kairos.store import Row, Store, new_id, now
from kairos.who import Who


def add(
    store: Store,
    who: Who,
    project: str,
    question: str,
    advice: str = '',
    options: list[str] | None = None,
    ticket: str | None = None,
    kind: str = 'question',
    session: str | None = None,
    says: str = 'ask',
) -> Row:
    """`says`: for a question of Kairos itself, the sentence in spoken.py the orchestrator is told it with."""
    who.may_use(project)
    projects.get(store, project)
    if ticket:
        tickets.get(store, project, ticket)
    if not question.strip():
        raise Refused('Ask something.')
    id = new_id()
    with store.change():
        store.add(
            'asks', id=id, project=project, ticket=ticket, session=who.session or session, kind=kind,
            question=question, advice=advice, options=options or [], by=who.name,
            speaker=who.kind, says=says, at=now(),
        )  # fmt: skip
        if kind == 'question':
            tickets.note(store, project, ticket, 'ask', f'Asks you: {question}', who, ask=id)
    store.tell(project, 'asks')
    return get(store, id)


def get(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM asks WHERE id = ?', id)
    if row is None:
        raise missing('That question')
    return row


def waiting(store: Store, who: Who, project: str = '') -> list[Row]:
    rows = store.all('SELECT * FROM asks WHERE answered IS NULL ORDER BY at')
    return [
        r for r in rows if (not project or r['project'] == project) and who.project in (None, r['project'])
    ]


def answer(store: Store, who: Who, id: str, text: str) -> Row:
    who.only_owner('answer')
    if not text.strip():
        raise Refused('An answer needs words.')
    with store.change():
        ask = get(store, id)
        if ask['kind'] == 'permission' and text == 'Allow' and 'Allow' not in ask['options']:
            raise Refused('This cannot be allowed: there was too much to show you.', 409)
        if not store.run(
            'UPDATE asks SET answer = ?, answered = ? WHERE id = ? AND answered IS NULL', text, now(), id
        ):
            raise Refused('That question is already answered.', 409)
        if ask['kind'] == 'question':
            told = _told(ask, text)
            tickets.note(store, ask['project'], ask['ticket'], 'decision', told, who, text, id)
        else:
            # It goes on when its machine has a place: see `let_on` in floor.py.
            store.run(
                "UPDATE sessions SET state = 'held', waiting = '', updated = ?"
                " WHERE id = ? AND state = 'waiting'",
                now(), ask['session'],
            )  # fmt: skip
            store.tell(ask['project'], 'sessions')
    store.tell(ask['project'], 'asks')
    return get(store, id)


def _told(ask: Row, text: str) -> str:
    """The answer first and whole. Only the question is cut, on the line that says whose it is."""
    asked = ' '.join(f'{ask["by"]} had asked: {ask["question"]}'.split())
    return f'The owner answered: {text}\n  {asked[:400]}'
