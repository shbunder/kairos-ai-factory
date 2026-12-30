"""The orchestrator: the talk with it, news, challenges, questions from sessions, and its wakes.

What it never does, each held by the code named: it takes no ticket (tickets_claim); it starts or wakes no
session on a ticket that is for a person (floor/sessions.py); it changes no setting, role or `how-we-work`
(who.py, docs.py); it is not on the Horae list (schedule.py).

It is woken only when the owner turned `coordinator` on (floor/rules.py). Then a new ticket, a session that
failed or stopped without handing its ticket on, a close the hub refused, and what a person did or said. Its
news comes at most once in QUIET seconds and TOLD_AN_HOUR times an hour. Sessions opened by hand put at most
ASKS_AN_HOUR questions to it in an hour.

A challenge is asked only by the owner or by the orchestrator, for a document, and at most CHALLENGE_TO
characters of it. Its findings come to the orchestrator as words, whole and once.
"""

import hashlib
import hmac
import secrets
import uuid
from contextlib import suppress

from kairos import (
    asks,
    crew,
    decisions,
    docs,
    hearing,
    projects,
    spoken,
    tickets,
    tickets_group,
    tickets_move,
    tickets_write,
)
from kairos.errors import Refused, missing
from kairos.floor import phases
from kairos.floor.ceilings import _check_day, room_reason
from kairos.floor.machines import machines
from kairos.floor.place import _add_session, _check_agent, _pick_machine, _place
from kairos.floor.rules import _plan_holds
from kairos.floor.scene import NO_TICKET, Scene, Wish
from kairos.floor.sessions import (
    _check_may_start,
    _check_not_lead,
    _has_now,
    _left,
    _may_hand_out,
    _say,
    start,
    stop,
)
from kairos.floor.shared import AT_WORK, GO_ON, OVER, STOP, _job, _keep, apart, is_lead, leaving, session
from kairos.floor.words import _answer_entries, _kept_words, _key, _news_entries, _tell, role_text
from kairos.store import Row, Store, now
from kairos.who import GUEST, KAIROS, MEMBER, OWNER, Who

QUIET = 45.0  # the orchestrator is told what happened this long after it was last told, not sooner


TOLD_AN_HOUR = 20  # and not more often than this


# The kinds of activity that are news to the orchestrator. Each has a sentence in spoken.SAYS.
NEWS = (
    'new', 'move', 'assign', 'start', 'stop', 'end', 'left', 'trouble', 'comment', 'unproven', 'ask',
    'decision', 'nobody', 'missing', 'area_needs', 'stuck', 'on_main', 'silent', 'gone', 'silenced',
    'named',
)  # fmt: skip


def answer_to_ticket(store: Store, who: Who, ask: Row) -> None:
    """The owner's answer to a ticket at its most. Go on gives it room for as many more builder starts as the
    project's most, on this ticket alone, and starts its builder now if a place is free. Stop leaves it where
    stands, and says so on the ticket. Nothing else answers it."""
    project, key = ask['project'], ask['ticket']
    settings = projects.get(store, project)['settings']
    most = settings['builder_starts_per_ticket']
    if ask['answer'] == GO_ON:
        room = tickets.get(store, project, key)['room'] + most
        store.set('tickets', {'project': project, 'key': key}, room=room)
        said = f'The owner said Go on: {key} may have {most} more builder starts.'
        tickets.note(store, project, key, 'ceiling', said, who)
        try:
            start(store, who, project, tickets_group.follows(tickets.get(store, project, key)) or key)
        except Refused as no:
            tickets.note(store, project, key, 'ceiling', f'Its builder does not start yet: {no.said}', KAIROS)
    elif ask['answer'] == STOP:
        store.set('tickets', {'project': project, 'key': key}, stopped=1)
        tickets.note(
            store, project, key, 'ceiling',
            f'The owner said Stop: nothing starts on {key} until the owner or the orchestrator takes it up.',
            who,
        )  # fmt: skip
    else:
        raise Refused(f'Answer {GO_ON} or {STOP}: the question gives those two.', 409)


def say(store: Store, who: Who, id: str, text: str) -> None:
    """A message to a session Kairos runs. One that stopped wakes up and goes on; what is for the
    orchestrator goes to the one that is there now."""
    one = session(store, id)
    if one['project'] is None or not one['ours']:
        raise Refused('Kairos did not start that session, so it cannot send it a message.', 409)
    _may_hand_out(store, who, one['project'])
    _check_not_lead(store, who, one)
    if not text.strip():
        raise Refused('Say something.')
    if one['ticket'] and one['state'] == 'waiting':  # its ticket may have been taken from it meanwhile
        ticket = tickets.get(store, one['project'], one['ticket'])
        tickets_write.check_for_a_person(store, who, one['project'], ticket, id)
    told = ''
    theirs = who.bound and who.person  # also when it comes with a key of theirs
    if theirs:  # each line is marked, so none can look like somebody else's
        lines = '\n'.join(f'> {line}' for line in text.splitlines())
        told = f'From {who.name}, a member of this project, not the owner:\n\n{lines}'
    by = 'you' if who.owner or theirs else 'orchestrator'
    if is_lead(one):
        _tell_orchestrator(store, who, one['project'], by, text, [spoken.by(who, 'wrote', text)])
    else:
        _say(store, who, one, text, by, [told or text], told)


CHOICES = ('again', 'send_back', 'change', 'owner', 'give_up')  # what the orchestrator may choose (KAI-334)


def choose_after_failure(store: Store, who: Who, project: str, key: str, choice: str, note: str = '') -> Row:
    """The orchestrator's choice for a ticket whose phase failed the third time (KAI-334). Each choice
    does what its name says, and none passes a failed step:
    `again`: the phase runs again from its first step; an agent's step is started now.
    `send_back`: the ticket goes back to the state the phase names, with the note as a comment, and the commit
    that failed is not judged again: the repair comes first. Needs a note.
    `change`: as `again`, but the failures of the phase count from zero, and only once the ticket was edited
    since it failed (`edit_ticket`).
    `owner`: the owner is asked the note, and the ticket waits for the answer. Needs a note.
    `give_up`: the ticket moves to the state given up, with the note as the reason. Needs a note.
    """
    one = session(store, who.session) if who.kind == 'agent' and who.session else None
    if one is None or one['lead_of'] != '' or one['project'] != project or one['role'] != crew.ORCHESTRATOR:
        raise Refused('Only the orchestrator of this project chooses after a failure.', 403)
    if choice not in CHOICES:
        raise Refused(f'Choose one of: {", ".join(CHOICES)}.')
    note = ' '.join(note.split())
    if choice in ('send_back', 'owner', 'give_up') and not note:
        raise Refused(f'{choice} needs a note: one plain sentence on what it does and why.')
    with store.change():
        progress = phases.stuck_in(store, project, key)
        if progress is None:
            raise Refused(f'{key} has no failure to choose for: its phase did not fail the third time.', 409)
        settings = projects.get(store, project)['settings']
        state = tickets.get(store, project, key)['state']
        if choice == 'owner':
            why = progress['why'] or 'no reason was given'
            phases.ask_owner(store, who, project, key, note, f'Its last failure: {why}')
        elif choice == 'give_up':
            phases.unstick(store, project, key, state)
            tickets_move.move(store, who, project, key, _given_up(settings), note)
        elif choice == 'send_back':
            _send_back(store, who, project, key, state, note, settings)
        else:
            _again(store, who, project, key, state, note, choice, progress, settings)
    return tickets.get(store, project, key)


def _send_back(store: Store, who: Who, project: str, key: str, state: str, note: str, settings: Row) -> None:
    """Back to the state the phase names. The commit that failed is not judged again until a new one comes."""
    back = projects.phase_of(settings, state)['back']
    phases.unstick(store, project, key, state, hold=True, note=note)
    tickets.note(store, project, key, 'comment', note, who)
    tickets_move.by_phase(store, project, key, state, back, 'The orchestrator sent it back.')


def _again(
    store: Store, who: Who, project: str, key: str, state: str, note: str, choice: str, progress: Row,
    settings: Row,
) -> None:  # fmt: skip
    """The phase runs again from its first step, and an agent's step is started now: nothing else starts
    it. For `change` the ticket must have been edited since it failed, and its failures count from zero."""
    change = choice == 'change'
    if change and not _edited_since(store, project, key, progress['since']):
        raise Refused(
            f'Change {key} first, with edit_ticket: its phase is judged afresh only once its words have'
            ' changed since it failed.',
            409,
        )
    phases.unstick(store, project, key, state, reset=change)
    said = 'The orchestrator chose to change it, and its phase starts again.' if change else (
        'The orchestrator chose to try it again.'
    )  # fmt: skip
    tickets.note(store, project, key, 'comment', f'{said} {note}'.strip(), who)
    if projects.steps_of(projects.phase_of(settings, state))[0]['kind'] == 'agent':
        start(store, who, project, key)


def _given_up(settings: Row) -> str:
    """The state a ticket goes to when it is given up: the last closed one, after the state that is done."""
    closed = [s['id'] for s in settings['states'] if s['column'] == 'closed']
    if len(closed) < 2:
        raise Refused('This project has no state for what is given up.')
    return closed[-1]


def _edited_since(store: Store, project: str, key: str, since: float) -> bool:
    """Whether somebody edited the ticket after it failed: what it says changed."""
    return (
        store.one(
            "SELECT 1 FROM activity WHERE project = ? AND ticket = ? AND kind = 'edit' AND at > ?",
            project,
            key,
            since,
        )
        is not None
    )


class Taken(Exception):
    """An answer nobody can ever hear. It is taken back, and the question opens again with the reason."""


def never_hears(store: Store, ask: Row) -> str:
    """Why nobody can ever hear this answer; '' when a session or the orchestrator can still hear it. Only a
    session that is over is such, when it was on a schedule (the next one of its line is another session, and
    gets no answers) or its ticket is closed (no next one starts), or one whose machine left the factory. A
    session at work hears it, also when its ticket is closed already."""
    if ask['session'] is None:
        return ''
    one = store.one('SELECT * FROM sessions WHERE id = ? AND ours = 1', ask['session'])
    if one is None or is_lead(one):
        return ''  # nobody waits for it, or the orchestrator hears it in its conversation
    if one['away'] and _left(store, one['machine']):
        return 'Its machine no longer works for the factory, so no session hears it.'
    over = one['state'] in OVER and _has_now(store, one) is None
    if over and one['schedule'] is not None:
        return 'The session that asked is on a schedule and is over: its next one comes at its time.'
    if over and ask['ticket'] in tickets.closed_keys(store, ask['project']):
        return 'The ticket is closed and its session is over, so no session hears this answer.'
    return ''


def _off(store: Store, one: Row) -> bool:
    return not one['away'] and not any(m['id'] == one['machine'] and m['on'] for m in machines(store))


def _why_waits(store: Store, one: Row) -> str:
    if one['state'] == 'held':
        return 'it waits for a place on its machine'
    if _off(store, one):
        return 'it waits for its machine to be on'
    return 'it waits for its session to take it'


def hear_answer(store: Store, who: Who, ask: Row) -> str:
    """The answer goes to the session that asked, when Kairos runs it: to the orchestrator that is there now,
    or to the session that has the ticket now. Where it can reach none, it waits for the next one. A member
    wakes up none that is over. Returns 'told', 'kept' (on its way: `asks.waits` says for what) or
    'nobody'."""
    if ask['kind'] != 'question':
        return 'nobody'
    one = store.one('SELECT * FROM sessions WHERE id = ? AND ours = 1', ask['session'])
    if one is None:  # Kairos asked, or somebody at work by hand: nobody waits for it
        _keep_for_nobody(store, ask)
        return 'nobody'
    name, words = 'The owner', ask['answer']
    if who.invited:  # on one line, so no part of it can look like the owner's
        name, words = f'{who.name}, a member of this project,', ' '.join(words.split())
    answered = f'{ask["question"]}\n{name} answers: {words}'
    text, for_next = f'You asked: {answered}', f'{one["name"]} asked: {answered}'
    entries = _answer_entries(ask, who, one['project']) if is_lead(one) else [for_next]

    def give() -> str:
        if is_lead(one):
            return _tell_orchestrator(store, who, one['project'], 'you', text, entries)
        to = _has_now(store, one) or session(store, one['id'])
        job = _say(store, who, to, text if to['id'] == one['id'] else for_next, 'you', entries)
        if to['id'] != one['id'] and one['state'] == 'waiting':  # it waited for this, and its ticket is gone
            stop(store, KAIROS, one['id'])
        return job

    with suppress(Refused), store.change():
        # Once, also when the round of the clock comes by at the same time.
        if store.run('UPDATE asks SET told = 1 WHERE id = ? AND told = 0', ask['id']):
            job = give()
            store.set('asks', {'id': ask['id']}, job=job)
        return 'told'
    if is_lead(one) and not who.invited:
        return 'kept'  # no machine is on, or the day is full: the next round tries again
    with store.change():
        if store.run('UPDATE asks SET told = 1 WHERE id = ? AND told = 0', ask['id']):
            job = _job(store, one['machine'], 'kept', one['id'], {}, _kept_words(entries), hearing.MISSED)
            store.set('asks', {'id': ask['id']}, job=job)
    return 'kept'


def _keep_for_nobody(store: Store, ask: Row) -> None:
    """An answer Kairos brings to no session. Where the one that asked is over and no next one comes, a job
    that nobody takes keeps it, so that its card says so. One still at work by hand reads it by itself."""
    with store.change():
        store.set('asks', {'id': ask['id']}, told=1)
        one = store.one('SELECT * FROM sessions WHERE id = ?', ask['session'])
        if one and one['state'] in OVER and _no_next(ask, one):
            job = _job(store, one['machine'], 'kept', one['id'], {}, state=hearing.MISSED)
            store.set('asks', {'id': ask['id']}, job=job)


def answer_card(store: Store, who: Who, id: str, text: str) -> Row:
    """One click on a question's card. It is one step of the database: whether anybody can ever hear the
    answer is looked at first, and only then the answer, the owner's decision, its line in what happened and
    the job that tells the session are kept, all together. Where nobody can hear it, nothing is kept at all:
    the card stays open, and says why."""
    try:
        with store.change():
            ask = asks.answer(store, who, id, text)
            if ask['kind'] == 'question':
                decisions.from_answer(store, who, ask)
                if ask['says'] == 'ticket_full':
                    answer_to_ticket(store, who, ask)
                _reach(store, who, ask)  # looks first: where nobody can hear it, the step is undone
    except Taken as nobody:  # the answer is not kept; the card opens again, and says why
        store.set('asks', {'id': id}, refused=str(nobody))
        store.tell(asks.get(store, id)['project'], 'asks')
        raise Refused(str(nobody), 409) from None
    return ask


def _reach(store: Store, who: Who, ask: Row) -> None:
    """Gives an answer to the session that asked, or keeps it for the next one. First whether anybody can ever
    hear it: if not, `Taken`, and what the caller did in its step is undone with it. One that is kept already
    is only looked at: its job goes on."""
    if why := never_hears(store, ask):
        raise Taken(why)
    if ask['told']:
        return
    one = store.one('SELECT * FROM sessions WHERE id = ? AND ours = 1', ask['session'])
    # Over, and no other session has the ticket now to hear it: then the one that asked would be woken up.
    wakes = one if one and one['state'] in OVER and _has_now(store, one) is None else None
    if wakes and (why := room_reason(store, who, wakes)):
        raise Taken(why)  # it would start a builder past its most: not kept to wait for room (KAI-31)
    try:
        hear_answer(store, who, ask)
    except Refused as failed:  # waking it really failed
        raise Taken(str(failed)) from failed


def on_its_way(store: Store, who: Who, project: str = '') -> list[Row]:
    """The answers on their way that the card shows, each with what it waits for now: read from its job and
    its session as they are, so that it never says what has changed already. `nobody`: no session waits for it
    any more, and none comes that hears it; it is kept all the same."""
    out = []
    for ask in asks.on_its_way(store, who, project):
        job = store.one('SELECT * FROM jobs WHERE id = ?', ask['job']) if ask['job'] else None
        one = store.one('SELECT * FROM sessions WHERE id = ?', ask['session']) if ask['session'] else None
        nobody = _missed(job) and one is not None and _no_next(ask, one)
        out.append({**ask, 'nobody': nobody, 'waits': '' if nobody else _waits(store, ask, job, one)})
    return out


def put_away(store: Store, who: Who, id: str) -> None:
    """The owner takes a card away whose answer no session waits for (KAI-347): only the card. The question
    and its answer stay in the project's history. One that is still open, or on its way, stays where it is."""
    who.only_owner('put a question away')
    with store.change():
        ask = asks.get(store, id)
        if ask['answered'] is None:
            raise Refused('That question still waits for an answer.', 409)
        if not any(one['id'] == id and one['nobody'] for one in on_its_way(store, who, ask['project'])):
            raise Refused('A session still hears that answer: its card goes by itself then.', 409)
        store.set('asks', {'id': id}, job='')
    store.tell(ask['project'], 'asks')


def _missed(job: Row | None) -> bool:
    """Its session is over, and did not surely hear it."""
    return job is not None and job['state'] in (hearing.MISSED, hearing.MAYBE)


def _no_next(ask: Row, one: Row) -> bool:
    """Whether no session comes after this one to hear what it missed: it has no ticket, and is not the
    orchestrator. See `gather` in hearing.py."""
    return not ask['ticket'] and not one['ticket'] and not is_lead(one)


def _waits(store: Store, ask: Row, job: Row | None, one: Row | None) -> str:
    if _missed(job):
        who = (
            f'the next session on {ask["ticket"]} hears it'
            if ask['ticket']
            else 'the next session in its conversation hears it'
        )
        if one is not None and one['state'] in OVER and _has_now(store, one) is None:
            return f'nobody is there to hear it now: {who} when it starts'
        return who
    return _why_waits(store, one) if one is not None else 'it waits for its session to take it'


def tell_answers(store: Store) -> None:
    """One round, for answers that no session has heard yet: one not on its way, such as one for an
    orchestrator that could not start, and one whose job is still waiting. One that nobody can hear after
    all, or whose waking fails, is taken back in one step, with the reason."""
    for ask in store.all(
        'SELECT a.* FROM asks a JOIN projects p ON p.id = a.project LEFT JOIN jobs j ON j.id = a.job'
        " WHERE a.kind = 'question' AND a.answered IS NOT NULL AND p.archived = 0"
        " AND (a.told = 0 OR (j.id IS NOT NULL AND j.state != 'heard'))"
        ' ORDER BY a.answered'
    ):
        with apart(ask['project']):
            roles = {ask['project']: ask['invited']}
            who = Who('person', ask['answered_by'], roles=roles) if ask['invited'] else OWNER
            try:
                with store.change():
                    _reach(store, who, ask)
            except Taken as nobody:
                asks.untake(store, ask['id'], str(nobody))


def conversation(store: Store, who: Who, project: str) -> Row:
    """What the owner said to the orchestrator and heard from it, and the session that is there now."""
    return {'messages': thread(store, who, project), 'session': orchestrator(store, project)}


def thread(store: Store, who: Who, project: str) -> list[Row]:
    """The one log of what the orchestrator was told and said. It is the owner's to read."""
    who.only_owner('read what the orchestrator was told')
    return store.all(
        'SELECT id, project, who, text, at FROM'
        ' (SELECT * FROM messages WHERE project = ? ORDER BY id DESC LIMIT 200) ORDER BY id',
        project,
    )


def orchestrator(store: Store, project: str) -> Row | None:
    """The one that hears what is said now. One that is being stopped does not."""
    rows = store.all(
        "SELECT * FROM sessions WHERE project = ? AND role = ? AND lead_of = ''"
        " AND state NOT IN ('ended', 'failed') ORDER BY started DESC",
        project,
        crew.ORCHESTRATOR,
    )
    return next((one for one in rows if not leaving(store, one['id'])), None)


def talk(store: Store, who: Who, project: str, text: str) -> None:
    """The owner says something to the orchestrator of the project, which starts when it is not there."""
    who.only_owner('talk to the orchestrator')
    projects.get(store, project)
    if not text.strip():
        raise Refused('Say something.')
    _to_lead(store, who, project, 'you', text, [spoken.by(who, 'wrote', text)])


def _to_lead(store: Store, who: Who, project: str, by: str, text: str, entries: list[spoken.Entry]) -> None:
    """Also kept in the log. `text`: as the page shows it. `entries`: what the orchestrator is told."""
    with store.change():
        job = _tell_orchestrator(store, who, project, by, text, entries)
        _keep(store, project, by, text, spoken.kept(entries), job)


def in_the_chat(store: Store, who: Who, ask: Row) -> None:
    """A question the orchestrator asks the owner also stands in its chat, with its number, as its own
    words: there the owner asks about it. Whose it is, is read from the key that asked, never from the
    session a caller names: so not a question of another session, and not one of Kairos itself."""
    one = store.one('SELECT project, role, lead_of FROM sessions WHERE id = ?', who.session or '')
    if one is None or (one['project'], one['role'], one['lead_of']) != (
        ask['project'],
        crew.ORCHESTRATOR,
        '',
    ):
        return
    answers = [
        f'{n}. **{label}**' + (f': {ask["explains"][n - 1]}' if n <= len(ask['explains']) else '')
        for n, label in enumerate(ask['options'], 1)
    ]
    parts = [f'**Question {ask["number"]}.** {ask["question"]}', ask['advice'], '\n'.join(answers)]
    _keep(store, ask['project'], crew.ORCHESTRATOR, '\n\n'.join(part for part in parts if part))


def _tell_orchestrator(
    store: Store, who: Who, project: str, by: str, text: str, entries: list[spoken.Entry]
) -> str:
    """To the orchestrator that is there now; without one, a fresh one starts. Never to one that is over:
    that one stays so. Answers the job."""
    with store.change():
        if one := orchestrator(store, project):
            job = _say(store, who, one, text, by, entries)
        else:
            job = _start_lead(store, who, project, entries)
            store.tell(project, 'sessions')
    return job


def _start_lead(store: Store, who: Who, project: str, entries: list[spoken.Entry]) -> str:
    lead = crew.ORCHESTRATOR
    settings = projects.get(store, project)['settings']
    _check_may_start(who)
    if why := _plan_holds(Scene(store, project), Wish(NO_TICKET, who, lead)):
        raise Refused(why.text, 409)  # a start waits for the plan, as a ticket's does
    role_text(store, project, lead)  # one that nobody wrote yet does not start
    _check_day(store, project)
    place = _pick_machine(store, settings, '', lead)
    id = str(uuid.uuid4())
    _add_session(store, who, id, project, place, lead, lead, '', lead=True)
    return _tell(store, session(store, id), 'start', '', entries, branch='', folder='')


CHALLENGE_TO = 20000  # characters of the document a challenger is given; more is refused


def challenge(store: Store, who: Who, project: str, document: str, question: str) -> Row:
    """The owner, or the orchestrator, asks for a challenge of a document of the project. The challenger is a
    worker with no ticket and no branch: it is given the document and `question`, and nothing of the
    conversation. It changes nothing (see `who.READ_ONLY`). Its findings come to the orchestrator's log once
    (see `_tell_waiting`). It takes a place and counts for the limits, as any session does."""
    _may_challenge(store, who, project)
    question = question.strip()
    if not question:
        raise Refused('Say what the challenge is to look at.')
    if len(question) > TO_LEAD:
        raise Refused(f'The question has {len(question)} characters; {TO_LEAD} is the most.')
    body = docs.get(store, who, project, document)['body']
    if len(body) > CHALLENGE_TO:
        raise Refused(
            f'The document has {len(body)} characters; {CHALLENGE_TO} is the most a challenge gets.'
        )
    role, id = crew.CHALLENGER, str(uuid.uuid4())
    with store.change():
        _check_may_start(who)
        role_text(store, project, role)  # one that nobody wrote yet does not start
        here = Scene(store, project)
        wish = Wish(NO_TICKET, who, role)
        if why := _plan_holds(here, wish):
            raise Refused(why.text, 409)
        _check_agent(store, project, role)
        _check_day(store, project)
        place, why, _ = _place(here, wish)
        if why:
            raise Refused(why.text, 409)
        _add_session(store, who, id, project, place, role, role, '')
        _tell(store, session(store, id), 'start', _challenge_prompt(document, body, question), [],
              branch='', folder='')  # fmt: skip
    store.tell(project, 'sessions')
    return session(store, id)


def _may_challenge(store: Store, who: Who, project: str) -> None:
    """Only the owner and the orchestrator. Not a worker, nor a member, nor a session opened by hand."""
    who.may_change(project)
    if who.owner and who.session is None:
        return
    if who.kind == 'agent' and who.session and session(store, who.session)['role'] == crew.ORCHESTRATOR:
        return
    raise Refused('Only the owner and the orchestrator ask for a challenge.', 403)


def _challenge_prompt(document: str, body: str, question: str) -> str:
    return f'Challenge this. The question: {question}\n\nThe document {document}:\n\n{body}'


def _deliver_finding(store: Store, project: str, row: Row) -> None:
    """To the orchestrator that is there now, or woken now where Kairos may: as a waiting question is."""
    current = orchestrator(store, project)
    at_work = bool(current and current['state'] in AT_WORK)
    if not at_work and _wake_block(store, project):
        return
    with suppress(Refused):  # the plan holds, or the day is full: the next round tries again
        _tell_finding(store, project, row, woke=not at_work)


def _tell_finding(store: Store, project: str, row: Row, woke: bool) -> None:
    """The findings are put to the orchestrator once, in its log with the name of the challenger."""
    with store.change():
        if store.run(
            'UPDATE findings SET told = ?, woke = ? WHERE id = ? AND told IS NULL',
            now(),
            int(woke),
            row['id'],
        ):
            words = row['words']
            _to_lead(
                store,
                KAIROS,
                project,
                row['challenger'],
                words,
                [spoken.by(Who('agent', row['challenger']), row['kind'], words)],
            )


ASKS_AN_HOUR = 20  # questions that sessions opened by hand put to the orchestrator of a project, in an hour


TO_LEAD = 1500  # characters of one question to the orchestrator


WAIT = 30.0  # seconds `ask_orchestrator` waits for the answer; `orchestrator_reply` gives it later


def ask_orchestrator(store: Store, who: Who, project: str, question: str) -> Row:
    """A session the owner opened by hand asks the orchestrator of the project, or tells it something. The
    words stand in the orchestrator's log with who asked, and the orchestrator is told them as that
    session's words, never as the owner's, with a number to answer by: see `answer_question`. The answer is
    read with `orchestrator_reply`, and the session gets the read number back here: nobody else gets it.
    A session Kairos started keeps `ask_owner`; a member's session writes a comment on a ticket.
    An orchestrator that may not be woken now keeps the question, and it is told once when it may be:
    `waits` says why, and is empty when it has it already. See `_tell_waiting`."""
    if not who.by_hand:
        raise Refused(
            'Only a session the owner opened by hand asks the orchestrator. A session Kairos started keeps'
            ' ask_owner, and anybody else writes a comment on a ticket.',
            403,
        )
    who.may_change(project)
    projects.get(store, project)
    question = question.strip()
    if not question:
        raise Refused('Ask something.')
    if len(question) > TO_LEAD:
        raise Refused(f'The question has {len(question)} characters; {TO_LEAD} is the most.')
    id, read = str(uuid.uuid4()), secrets.token_urlsafe(24)
    with store.change():
        _check_asks(store, project)
        current = orchestrator(store, project)
        at_work = bool(current and current['state'] in AT_WORK)  # a question to one at work is no wake
        waits = '' if at_work else _wake_block(store, project)  # to one not at work it may be
        store.add(
            'lead_questions', id=id, project=project, asker=who.name, question=question,
            read_hash=_digest(read), woke=0, told=None, at=now(),
        )  # fmt: skip
        if not waits:
            _tell_question(store, who, project, id, who.name, question, woke=not at_work)
    return {'id': id, 'read': read, 'waits': waits}


def _tell_question(
    store: Store, who: Who, project: str, id: str, asker: str, question: str, woke: bool
) -> None:
    """The question is put to the orchestrator, once, in its log with the name of who asked. It counts as a
    wake when it woke the orchestrator, and the time it is told is the time of that wake."""
    with store.change():
        if store.run(
            'UPDATE lead_questions SET told = ?, woke = ? WHERE id = ? AND told IS NULL', now(), int(woke), id
        ):
            _to_lead(
                store,
                who,
                project,
                asker,
                question,
                [spoken.by(Who('agent', asker), 'asked', question, number=id)],
            )


def _digest(secret: str) -> str:
    """The read number is kept only as this: the hub never holds it."""
    return hashlib.sha256(secret.encode()).hexdigest()


def _check_asks(store: Store, project: str) -> None:
    """Not too many in an hour."""
    asked = store.one(
        'SELECT COUNT(*) AS n FROM lead_questions WHERE project = ? AND at > ?', project, now() - 3600
    )
    if asked['n'] >= ASKS_AN_HOUR:
        raise Refused(
            f'Sessions put {ASKS_AN_HOUR} questions to the orchestrator in the last hour. Try again later,'
            ' or ask the owner.',
            409,
        )


def answer_question(store: Store, who: Who, id: str, answer: str) -> Row:
    """The orchestrator gives its answer to a question it was asked, with the question's number, once. Only
    the orchestrator of that project may. The answer stands in its log, with who asked. Its words are
    advice, not the owner's yes. What it says otherwise is never handed to the asker."""
    who.may_change(who.project or '')  # a session on a schedule changes nothing but findings and comments
    row = store.one('SELECT * FROM lead_questions WHERE id = ?', id)
    if row is None:
        raise missing('That question')
    who.may_use(row['project'])
    one = session(store, who.session) if who.kind == 'agent' and who.session else None
    if (
        one is None
        or one['lead_of'] != ''
        or one['project'] != row['project']
        or one['role'] != crew.ORCHESTRATOR
    ):
        raise Refused('Only the orchestrator this question was asked of answers it.', 403)
    answer = answer.strip()
    if not answer:
        raise Refused('Give an answer.')
    if len(answer) > TO_LEAD:
        raise Refused(f'The answer has {len(answer)} characters; {TO_LEAD} is the most.')
    with store.change():
        if not store.run('UPDATE lead_questions SET answer = ?, answered = ? WHERE id = ? AND answer IS NULL',
                         answer, now(), id):  # fmt: skip
            raise Refused('That question has its answer already.', 409)
        _keep(store, row['project'], crew.ORCHESTRATOR, f'To {row["asker"]}: {answer}')
    return {'id': id, 'answered': True}


def orchestrator_reply(store: Store, who: Who, id: str, read: str) -> Row:
    """What the orchestrator answered to a question of `ask_orchestrator`. `answer` is None while it has not
    answered with `answer_question`; what it says otherwise is not an answer. It is read only with the read
    number that `ask_orchestrator` gave to the session that asked."""
    row = store.one('SELECT * FROM lead_questions WHERE id = ?', id)
    if row is None:
        raise missing('That question')
    who.may_use(row['project'])
    if not (who.by_hand and read and hmac.compare_digest(_digest(read), row['read_hash'])):
        raise Refused('That is not your question.', 403)
    return {'id': id, 'question': row['question'], 'answer': row['answer']}


def tell_overturned(store: Store) -> None:
    """One round: the orchestrator hears which decisions the owner overturned, each one once. When no
    machine is on, or the day is full, the next round tries again."""
    for row in store.all(
        'SELECT d.id, d.project FROM decisions d JOIN projects p ON p.id = d.project'
        ' WHERE d.overturned IS NOT NULL AND d.told = 0 AND p.archived = 0 ORDER BY d.overturned'
    ):
        with apart(row['project']):
            one = decisions.get(store, row['id'])
            where = f' on {one["ticket"]}' if one['ticket'] else ''
            # Not the words of the decision: an agent wrote those, and the page shows this as the owner's.
            text = (
                f'I overturned the decision {one["id"]} by {one["by"]["name"]}{where}.'
                f' Instead: {one["instead"]}\n\n'
                'The tool `decisions` shows what it was. See what was built on it, and let the work follow'
                ' this.'
            )
            ticket = _key(one['ticket'])
            entries = [
                spoken.by(KAIROS, 'decided', decision=one['id'], by=one['by']['name'], ticket=ticket),
                spoken.by(OWNER, 'overturned', one['instead'], decision=one['id']),
                spoken.by(KAIROS, 'look_back', decision=one['id']),
            ]
            try:
                with store.change():
                    if store.run('UPDATE decisions SET told = 1 WHERE id = ? AND told = 0', one['id']):
                        _to_lead(store, OWNER, one['project'], 'you', text, entries)
            except Refused:
                continue


def wake(store: Store) -> list[str]:
    """One round: for projects that want it, tells the orchestrator what happened on the board since it
    was last told, when something in it needs the orchestrator (`_wakes`)."""
    told = []
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        project = row['id']
        with apart(project):
            if projects.get(store, project)['settings']['coordinator']:
                if _tell_news(store, project):
                    told.append(project)
            else:
                store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, TOLD)
        # After the news, so that the news may wake it and a waiting question is then told to it in the
        # same round, at no wake of its own. Told whatever the owner's settings say, also with no news.
        with apart(project):
            _tell_waiting(store, project)
    return told


def _tell_news(store: Store, project: str) -> bool:
    """What happened on the board since the orchestrator was last told, when that is news that wakes it.
    True when it was told."""
    last = store.one('SELECT MAX(id) AS n FROM activity WHERE project = ?', project)
    newest = (last or {})['n'] or 0
    mark = store.one('SELECT value FROM marks WHERE project = ? AND name = ?', project, TOLD)
    if mark is None:  # switched on just now: what was before is not news
        _mark(store, project, newest)
        return False
    news = _news(store, project, int(mark['value']))
    if not (any(_wakes(one) for one in news) and _may_wake(store, project)):
        return False
    entries = [
        spoken.by(KAIROS, 'news'),
        *_news_entries(store, news),
        spoken.by(KAIROS, 'next'),
    ]
    try:
        _to_lead(store, KAIROS, project, 'Kairos', spoken.build(entries), entries)
    except Refused:
        return False  # no machine is on, or the day is full: the next round tries again
    _mark(store, project, newest)
    return True


def _tell_waiting(store: Store, project: str) -> None:
    """The questions of sessions that waited for the orchestrator are told once: when it is at work for
    another reason, or may be woken now. Until then they keep waiting, and a restart of the hub loses none."""
    for row in store.all(
        'SELECT * FROM lead_questions WHERE project = ? AND told IS NULL ORDER BY at', project
    ):
        current = orchestrator(store, project)
        at_work = bool(current and current['state'] in AT_WORK)
        if not at_work and _wake_block(store, project):
            continue
        try:
            _tell_question(store, KAIROS, project, row['id'], row['asker'], row['question'], woke=not at_work)
        except Refused:
            continue  # no machine is on, or the day is full: the next round tries again
    for row in store.all('SELECT * FROM findings WHERE project = ? AND told IS NULL ORDER BY at', project):
        _deliver_finding(store, project, row)


TOLD = 'told'  # the name of the mark up to where the orchestrator was told what happened


def _mark(store: Store, project: str, value: float) -> None:
    store.put('marks', ('project', 'name'), project=project, name=TOLD, value=value)


def _news(store: Store, project: str, after: int) -> list[Row]:
    marks = ', '.join('?' * len(NEWS))
    return store.all(
        f'SELECT * FROM activity WHERE project = ? AND id > ? AND kind IN ({marks})'  # noqa: S608 - only marks
        " AND by != 'orchestrator' ORDER BY id",
        project, after, *NEWS,
    )  # fmt: skip


# What needs the orchestrator, whoever did it.
WAKES = (
    'new', 'left', 'trouble', 'unproven', 'nobody', 'area_needs', 'stuck', 'on_main', 'silent', 'gone',
    'named',
)  # fmt: skip


COURSE = ('start', 'stop', 'end')  # of a session: no news that wakes, whoever started or stopped it


def _wakes(one: Row) -> bool:
    """Kairos hands out the work, so the ordinary course of it wakes nobody: a session that moves a ticket,
    starts, ends, comments or asks the owner. The orchestrator hears that with the next news that does wake
    it: a new ticket, a session that failed or did not hand its ticket on, a close that Kairos refused, and
    what a person did with a ticket or said, a member also through their own Claude session. A session a
    person starts or stops is no such news.
    A guest sets nothing going. All a guest can do is comment, so this is the one place for that rule. What
    Kairos itself tells the owner wakes nobody either."""
    if one['invited'] == GUEST or (one['kind'] == 'ask' and asks.is_kairos(one)):
        return False
    by_a_person = one['speaker'] not in ('agent', KAIROS.kind) or one['invited'] == MEMBER
    return one['kind'] in WAKES or (by_a_person and one['kind'] not in COURSE)


def _may_wake(store: Store, project: str) -> bool:
    """Not while it is at work, and not where `_wake_block` says no."""
    one = orchestrator(store, project)
    if one and one['state'] in ('queued', 'starting', 'working'):
        return False
    return _wake_block(store, project) == ''


def _wake_block(store: Store, project: str) -> str:
    """Why an orchestrator that is not at work may not be woken up now, in words for the session that asks;
    '' when it may be. Not when the plan is nearly used up, not too often in an hour, and not within QUIET of
    the last wake."""
    if why := _plan_holds(Scene(store, project), None):
        return (
            'the reserve the owner keeps on the Claude plan is reached'
            if why.rule == 'reserve'
            else 'the Claude plan is nearly used up'
        )
    # Woken by news, or by a question of a session: both are wakes, and count the same. A question counts from
    # the time it was told, which is the time it woke the orchestrator.
    before = store.all(
        "SELECT at FROM messages WHERE project = ? AND who = 'Kairos' AND at > ?"
        ' UNION ALL SELECT told AS at FROM lead_questions WHERE project = ? AND woke = 1 AND told > ?'
        ' UNION ALL SELECT told AS at FROM findings WHERE project = ? AND woke = 1 AND told > ?'
        ' ORDER BY at',
        project, now() - 3600,
        project, now() - 3600,
        project, now() - 3600,
    )  # fmt: skip
    if len(before) >= TOLD_AN_HOUR:
        return 'it was woken too often in the last hour'
    if before and now() - before[-1]['at'] < QUIET:
        return 'it was woken a moment ago'
    return ''
