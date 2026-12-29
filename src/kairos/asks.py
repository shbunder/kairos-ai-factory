"""Questions a session asks. The owner answers, and the answer goes back to it. Each has a number in its
project, which the owner names it by in the chat with the orchestrator.

A member of the project may answer only a question whose asker said so, or one of a step of the flow that
names them (`asked`, floor/yes.py). Never: whether a session may do what Claude Code does not allow by itself,
and what Kairos itself tells the owner, such as a limit that was reached.
"""

import re

from kairos import clock, crew, hearing, pictures, projects, tickets
from kairos.address import TOOK
from kairos.errors import Refused, missing
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS, MEMBER, Who

# A permission question that the agent took back. This is no answer to the agent.
ELSEWHERE = 'The session no longer asks'

# What a question of a session holds at most, in characters, so that it can be read and answered at a glance.
QUESTION, ADVICE, ANSWER = 200, 400, 80
# An answer with a sentence under it: a label of a few words, and what happens when it is picked.
LABEL, EXPLAINS = 40, 140
OPTION = {'label': str, 'description': str}  # what the tool takes for one answer
# How a look is answered: it is good, or what has to change, in words.
GOOD, CHANGE = 'Looks good', 'Change something'
LOOK = {GOOD: 'It goes on as it is.', CHANGE: 'It goes back with your words.'}
NUMBER = 'question'  # the mark that holds the last number given out in a project
STEPS = 1500  # of what the owner does by hand for one answer: the machine, and each command on a line
# Names from the code say nothing to whoever has not opened it: a_name, a call(), a file.py, `anything`.
# Looked for only in text that passed its limits, so it is short.
CODE = re.compile(r'`[^`]*`?|\b[A-Za-z]+_[A-Za-z]\w*|\b\w+\(\)|\b\w+\.(?:py|toml)\b')
# Words the owner types that only say they cannot do it now (KAI-362) are no answer: the question stays open.
# They are read clause by clause, and every clause must say only that: that they cannot now, why, or when they
# will. One clause that says anything else makes it an answer, as a lost answer is worse than a question that
# closes too early.
_NOW = (
    r'(?:right now|just now|now|at the moment|today|tonight'
    r'|nu even|nu|op dit moment|vandaag|vanavond|momenteel)'
)
_CANNOT = r"(?:can't|cant|cannot|can not|am unable to|am not able to|won't be able to)"
_IT = r'(?:it|this|that|these|those)'
# What somebody does to give an answer. "I can't approve this now" or "We can't go live now" may well be one.
_LOOK = r'(?:access|answer|check|decide|judge|look|reach|read|reply|respond|test|think|log in|sign in|get to)'
_WHEN = (
    r'(?:later(?: today| tonight| this week)?|tomorrow|tonight|next week|this (?:evening|afternoon|weekend)'
    r'|(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|in an? (?:minute|hour|few hours|day|few days)'
    r'|straks|morgen|vanavond|volgende week)'
)
NOT_NOW = tuple(
    re.compile(one)
    for one in (
        rf'(?:{_NOW} )?(?:i )?{_CANNOT}(?: really| just)?(?: (?:do|see|say|help|open|{_LOOK})(?: {_IT})?'
        rf'| {_LOOK}(?: [\w\']+){{1,8}}?)?(?: {_NOW})?',
        rf'(?:i have |i\'ve )?(?:got )?no time(?: for {_IT})?(?: {_NOW})?',
        rf'(?:{_NOW} )?(?:ik )?kan(?: (?:er|het|dit|dat|hier|daar|even))*(?: {_NOW})?(?: (?:er|het|dit|dat))?'
        r' niet(?: (?:bij|naar|op))?(?: (?:kijken|antwoorden|beantwoorden|beslissen|doen|testen|openen))?',
        rf'(?:ik )?heb(?: (?:er|hier))?(?: {_NOW})?(?: even)? geen tijd(?: {_NOW})?',
    )
)
PUT_OFF = tuple(
    re.compile(one)
    for one in (
        rf'(?:maybe |perhaps |misschien )?(?:(?:ask|try|remind|tell)(?: me)?(?: again)? )?{_WHEN}',
        rf"(?:i'll|i will|ik zal)(?: (?:do|look|answer|check|decide|test|read))(?: at)?(?: {_IT})? {_WHEN}",
        r"(?:i'm|i am|ik ben|ik zit)(?: still| nog)?"
        r' (?:away|out|busy|abroad|travelling|traveling|driving|ill|sick'
        r'|weg|bezig|onderweg|ziek|op vakantie|niet thuis|not (?:at )?home'
        r'|(?:on|in|at)(?: an?| the| my)?'
        r' (?:holiday|vacation|leave|road|train|plane|car|phone|meeting|work|bed))'
        rf'(?: {_NOW}| {_WHEN}| (?:until|till|tot) {_WHEN})?',
    )
)
POLITE = re.compile(r'(?:(?:oh|sorry|helaas|unfortunately|please)\b ?)+')
CLAUSES = re.compile(r'[.,;:!?()\n\u2013\u2014]+| - |\b(?:but|so|and|because|since|maar|dus|en|want)\b')
NOT_AN_ANSWER = (
    'That says you cannot answer now, which is no answer: the question stays open and waits for you.'
    ' Answer it when you can.'
)
HOW = (
    ' Write for somebody who has not opened the ticket or the code: what happens now, and what each answer'
    ' changes for them.'
)


def _check_look(options: list[str] | None, shown: list[Row] | None) -> None:
    if options:
        raise Refused(f'A question about a look has its own answers, {GOOD} and {CHANGE}: give no `options`.')
    if not shown:
        raise Refused(
            'A question about a look has at least one picture, so that the owner need not open anything else'
            ' to answer it. Put it in with `upload_address` and name it in `pictures`.'
        )


def ask(
    store: Store,
    who: Who,
    project: str,
    question: str,
    advice: str,
    options: list[str] | None,
    ticket: str | None = None,
    session: str | None = None,
    below: str = '',
    advised: str = '',
    explains: list[str] | None = None,
    members: bool = False,
    steps: list[str] | None = None,
    look: bool = False,
    shown: list[Row] | None = None,
    commit: str = '',
    seen: str = '',
) -> Row:
    """A question of a session. What is no question, or has no answers to pick from, goes back to it.
    `below`: what Kairos itself adds under the advice. `advised`: the one of `options` the asker advises.
    `explains`: for each option, what happens when it is picked; the options are then short labels.
    `members`: a member of the project may answer it too. `steps`: for each option, what the owner does by
    hand when they pick it, or '' where they do nothing. `look`: it asks how something looks, so it has
    pictures, and its answers are always the same two. `shown`: its pictures, `commit`: what they show, and
    `seen`: the commit the machines name for the ticket's branch now: see pictures.py."""
    who.may_change(project)
    if look:
        _check_look(options, shown)
        options, explains, steps, advised = list(LOOK), list(LOOK.values()), None, ''
    question, options = question.strip(), [one.strip() for one in options or []]
    explains = [one.strip() for one in explains] if explains is not None else None
    if not question.endswith('?') or len(question.splitlines()) != 1 or len(question) > QUESTION:
        raise Refused(
            f'Ask one question, on one line, of at most {QUESTION} characters, that ends with a question'
            f' mark. What else they need to know goes in the advice.{HOW}'
        )
    if not 2 <= len(options) <= 4 or len({one.lower() for one in options}) != len(options):
        raise Refused(f'Give two to four different answers to pick from, first the one you advise.{HOW}')
    most = ANSWER if explains is None else LABEL
    if not all(options) or any(len(one.splitlines()) > 1 or len(one) > most for one in options):
        raise Refused(f'Each answer to pick from is one line of at most {most} characters.{HOW}')
    if explains is not None and (
        len(explains) != len(options)
        or not all(explains)
        or any(len(one.splitlines()) > 1 or len(one) > EXPLAINS for one in explains)
    ):
        raise Refused(
            f'Each answer has a description: one sentence of at most {EXPLAINS} characters that says what'
            f' happens when it is picked.{HOW}'
        )
    if len(advice) > ADVICE:
        raise Refused(
            f'The advice is {len(advice)} characters; {ADVICE} is the most. Keep what decides it.{HOW}'
        )
    steps = [one.strip() for one in steps] if steps is not None else None
    if steps is not None and (len(steps) != len(options) or any(len(one) > STEPS for one in steps)):
        raise Refused(
            f'The steps of an answer are at most {STEPS} characters: on which machine, and each command on'
            ' a line of its own. An answer the owner only picks has none.'
        )
    if code := CODE.search(' '.join([question, *options, *(explains or [])])):
        raise Refused(
            f'"{code[0]}" is a name from the code. Say in ordinary words what it is or does for them.{HOW}'
        )
    advice = '\n\n'.join(part for part in (advice.strip(), below) if part)
    ticket = ticket or tickets.of_session(store, project, who.session or session)
    kept = pictures.check(store, project, shown or [], ticket, commit)
    with store.change():
        asked = add(
            store, who, project, question, advice, options, ticket,
            session=session, advised=advised, explains=explains, members=members, steps=steps,
            worded=CHANGE if look else '',
        )  # fmt: skip
        about = {'pictures': kept, 'pictures_of': commit, 'pictures_seen': seen} if kept else {}
        store.set('asks', {'id': asked['id']}, look=int(look), **about)
        if look and ticket:  # whoever goes on with it has to ask again: not where no session can
            store.set('tickets', {'project': project, 'key': ticket}, look=1)
    return get(store, asked['id'])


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
    advised: str = '',
    explains: list[str] | None = None,
    members: bool = False,
    steps: list[str] | None = None,
    worded: str = '',
) -> Row:
    """`says`: for a question of Kairos itself, the sentence in spoken.py the orchestrator is told it with.
    `advised`: the one of `options` that the asker advises; the card marks it.
    `worded`: the one that is an answer only with words behind it: see `_with_words`."""
    # Also a session on a schedule waits for the owner before it does what it may not decide itself.
    (who.may_add if kind == 'permission' else who.may_change)(project)
    projects.get(store, project)
    if advised and advised not in (options or []):
        raise Refused('The advised option must be one of the options.')
    ticket = ticket or tickets.of_session(store, project, who.session or session)
    if ticket:
        tickets.get(store, project, ticket)
    if session and who.bound and store.one('SELECT 1 FROM sessions WHERE id = ? AND ours = 1', session):
        raise Refused('That session asks its own questions.', 403)  # the answer would go there
    if not question.strip():
        raise Refused('Ask something.')
    id = new_id()
    with store.change():
        number = 0
        if kind == 'question':  # what a session may do is no message: nobody talks that over
            # Counted apart from the questions themselves: Kairos takes one of its own away when it no
            # longer holds, and its number is not given out again.
            last = store.one('SELECT value FROM marks WHERE project = ? AND name = ?', project, NUMBER)
            number = int(last['value'] if last else 0) + 1
            store.put('marks', ('project', 'name'), project=project, name=NUMBER, value=number)
        store.add(
            'asks', id=id, project=project, ticket=ticket, session=who.session or session, kind=kind,
            question=question, advice=advice, options=options or [], by=who.name, advised=advised,
            explains=explains or [], members=int(members), speaker=who.kind, says=says, at=now(),
            number=number, steps=steps or [], worded=worded,
        )  # fmt: skip
        if kind == 'question':
            tickets.note(store, project, ticket, 'ask', f'Asks you: {question}', who, ask=id)
    store.tell(project, 'asks')
    return get(store, id)


def tell_sign_ins(store: Store) -> None:
    """Tells the owner where an address held a password or token. Once: the mark goes with the telling."""
    for mark in store.all('SELECT * FROM marks WHERE substr(name, 1, ?) = ?', len(TOOK), TOOK):
        project = projects.get(store, mark['project'])
        with store.change():
            if not store.run('DELETE FROM marks WHERE project = ? AND name = ?', project['id'], mark['name']):
                continue
            add(
                store, KAIROS, project['id'],
                f'A sign-in stood in the address of the repository of {project["name"]}. Kairos took it out.'
                ' Others may have seen it: end that password or'
                " token at the repository's server.",
                'Until you end it there, it still works for whoever has it, also from an older copy of the'
                " data. See in the project's settings that the address is still right.",
                ['Seen'], says='sign_in',
            )  # fmt: skip


def get(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM asks WHERE id = ?', id)
    if row is None:
        raise missing('That question')
    return row


def numbered(store: Store, project: str, number: int) -> Row:
    """The question the owner names by its number. One of Kairos that was taken away is gone."""
    row = store.one(
        "SELECT * FROM asks WHERE project = ? AND number = ? AND kind = 'question'", project, number
    )
    if row is None or number < 1:
        raise missing(f'Question {number}')
    return row


def waiting(store: Store, who: Who, project: str = '') -> list[Row]:
    if who.reads_only:  # a challenger sees no question: those are the owner's, and the orchestrator's words
        return []
    rows = store.all('SELECT * FROM asks WHERE answered IS NULL ORDER BY at')
    return [r for r in rows if (not project or r['project'] == project) and who.sees(r['project'])]


def is_kairos(one: Row) -> bool:
    """Whether Kairos itself asked or did this. By its name only where the kind of key was not kept yet: a key
    can have that name too."""
    return (one['speaker'] or one['by']) == (KAIROS.kind if one['speaker'] else KAIROS.name)


def owners_alone(ask: Row) -> bool:
    """Only the owner answers it: a permission, a question of Kairos itself, and every question of a session
    that did not say a member may answer it too."""
    return ask['kind'] != 'question' or is_kairos(ask) or not ask['members']


def may_answer(store: Store, who: Who, ask: Row) -> bool:
    if who.owner:
        return True
    named = bool(who.id) and ask['asked'] == f'{crew.PERSON}{who.id}'
    return who.invited and who.roles.get(ask['project']) == MEMBER and (named or not owners_alone(ask))


def answer(store: Store, who: Who, id: str, text: str) -> Row:
    if not who.owner:
        if not who.invited:
            who.only_owner('answer')
        ask = get(store, id)
        who.may_change(ask['project'])
        if not may_answer(store, who, ask):
            who.only_owner('answer this one')
    if not text.strip():
        raise Refused('An answer needs words.')
    with store.change():
        ask = get(store, id)
        if ask['worded']:
            text = _with_words(ask, text)
        # An option counts always, whatever it is called, also when its words are typed.
        picked = text.strip().lower() in [one.strip().lower() for one in ask['options']]
        if ask['kind'] == 'question' and not picked and not_now(text):
            raise Refused(NOT_AN_ANSWER)
        if ask['kind'] == 'permission' and text == 'Allow' and 'Allow' not in ask['options']:
            raise Refused('This cannot be allowed: there was too much to show you.', 409)
        if not store.run(
            "UPDATE asks SET answer = ?, answered = ?, answered_by = ?, invited = ?, told = 0, refused = ''"
            ' WHERE id = ? AND answered IS NULL',
            text, now(), who.name, who.roles.get(ask['project'], ''), id,
        ):  # fmt: skip
            raise Refused('That question is already answered.', 409)
        if ask['kind'] == 'question':
            told = _told(who, ask, text)
            tickets.note(store, ask['project'], ask['ticket'], 'decision', told, who, text, id)
        else:
            # It goes on when its machine has a place: see `let_on` in floor/place.py. With another such
            # question
            # open it still waits.
            clock.around(
                store,
                'id = ?',
                (ask['session'],),
                lambda: store.run(
                    "UPDATE sessions SET state = 'held', waiting = '', updated = ?"
                    " WHERE id = ? AND state = 'waiting' AND NOT EXISTS (SELECT 1 FROM asks"
                    " WHERE session = sessions.id AND kind = 'permission' AND answered IS NULL)",
                    now(),
                    ask['session'],
                ),
            )
            store.tell(ask['project'], 'sessions')
    store.tell(ask['project'], 'asks')
    return get(store, id)


def _with_words(ask: Row, text: str) -> str:
    """The answer to a question with an option that needs words, such as a no: one of the others as it is, or
    that one with the words behind it, `Change something: the title is too small`. Whoever goes on with the
    work has nothing to go on with otherwise."""
    worded = ask['worded']
    others = [one for one in ask['options'] if one != worded]
    if plain := next((one for one in others if one.lower() == text.strip().lower()), ''):
        return plain
    head, _, words = text.partition(':')
    if head.strip().lower() != worded.lower():
        raise Refused(f'Answer {" or ".join(others)}, or {worded} with your words.')
    if not words.strip():
        raise Refused(f'Say in a few words why: "{worded}" goes back with them.')
    if not_now(words):
        raise Refused(NOT_AN_ANSWER)
    return f'{worded}: {words.strip()}'


def words_of(ask: Row) -> str:
    """The words behind the option that needs them; '' when another one was picked, or none yet."""
    head, _, words = (ask['answer'] or '').partition(': ')
    return words if ask['worded'] and head == ask['worded'] else ''


def not_now(text: str) -> bool:
    """Whether typed words only say that the owner cannot answer now, such as "Can't access that session now"
    or "I can't now, maybe later". One clause at least says so with a word of time, and no clause says
    anything else. "Not now" says so only when it is all there is: "Not now, tomorrow" may well be a choice.
    Where it is not clear it is an answer."""
    if re.fullmatch(r'\W*(?:not now|niet nu)\W*', text.lower()):
        return True
    said = False
    for part in CLAUSES.split(text.lower().replace('\u2019', "'")):
        clause = ' '.join(part.split())
        if polite := POLITE.match(clause):
            clause = clause[polite.end() :]
        clause = re.sub(r' (?:sorry|please|helaas)$', '', clause)
        if not clause or any(one.fullmatch(clause) for one in PUT_OFF):
            continue
        if not any(one.fullmatch(clause) for one in NOT_NOW) or not re.search(rf'\b{_NOW}\b', clause):
            return False
        said = True
    return said


def unheard(store: Store, id: str) -> list[Row]:
    """The owner's answers to permission questions of this session that its program never took. The hub gives
    an answer to the hook of the program once the session is not held, and marks it then (`handed`). So what
    is still unmarked was never handed over, and a restart ends the hook that waits for it."""
    return store.all(
        "SELECT * FROM asks WHERE session = ? AND kind = 'permission' AND answered IS NOT NULL"
        " AND answered_by != '' AND told = 0 ORDER BY answered",
        id,
    )


def on_its_way(store: Store, who: Who, project: str = '') -> list[Row]:
    """Answered questions that nobody has heard yet. They are no question for the owner any more: they only
    say where the answer is. It stays until a session heard it, or it is taken back. `on_its_way` in
    floor/orchestrator.py says
    for what each one waits."""
    rows = store.all(
        "SELECT * FROM asks WHERE kind = 'question' AND answered IS NOT NULL AND (told = 0 OR job != '')"
        ' ORDER BY answered'
    )
    out = []
    for row in rows:
        if not (not project or row['project'] == project) or not who.sees(row['project']):
            continue
        job = store.one('SELECT state FROM jobs WHERE id = ?', row['job']) if row['job'] else None
        if row['told'] == 0 or (job is not None and job['state'] != hearing.HEARD):
            out.append(row)
    return out


def untake(store: Store, id: str, why: str) -> None:
    """Takes an answer back, in one step, as if it had not been given: the owner's decision and its line in
    what happened are gone, and so is the job that still holds the words, if no machine has it yet. The
    question is open again, and the card says why. Called when nobody can hear the answer after all."""
    ask = get(store, id)
    with store.change():
        store.run('DELETE FROM decisions WHERE ask = ?', id)
        store.run("DELETE FROM activity WHERE ask = ? AND kind = 'decision'", id)
        if ask['job']:
            store.run(
                'DELETE FROM jobs WHERE id = ? AND state IN (?, ?, ?)',
                ask['job'], hearing.WAITING, hearing.MISSED, hearing.MAYBE,
            )  # fmt: skip
        store.set(
            'asks', {'id': id}, answer=None, answered=None, answered_by='', invited='', told=0, job='',
            refused=why,
        )  # fmt: skip
    store.tell(ask['project'], 'asks')
    store.tell(ask['project'], 'decisions')


def by_owner(ask: Row) -> bool:
    """Whether the owner gave this answer. A permission nobody could answer any more was closed by Kairos."""
    closed = ask['kind'] == 'permission' and not ask['answered_by']
    return ask['answered'] is not None and not ask['invited'] and not closed


def _told(who: Who, ask: Row, text: str) -> str:
    """The answer first and whole. Only the question is cut, on the line that says whose it is."""
    asked = ' '.join(f'{ask["by"]} had asked: {ask["question"]}'.split())
    if who.invited:  # not the owner's words, and no line of them can look like it
        return f'{who.name}, a member of this project, answered: {" ".join(text.split())}\n  {asked[:400]}'
    return f'The owner answered: {text}\n  {asked[:400]}'
