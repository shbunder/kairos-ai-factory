"""The most builder starts on one ticket, and the most sessions in one day: whoever starts them, the hub stops
there and says so. Only a builder's start counts (a wake-up of one too); a review or a landing always goes on.
A ticket at its most asks the owner once, when a builder is needed again: Go on gives it room, Stop leaves
it where it stands."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kairos import asks, projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import ceilings, rules, shared
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS, OWNER, Who, make_key

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 50}
AGENT = Who('agent', 'a laptop')


def had(
    store: Store,
    number: int,
    ticket: str | None = 'T-1',
    ours: int = 1,
    role: str = 'builder',
    ago: float = 60,
) -> None:
    """Sessions that came and went."""
    for _ in range(number):
        store.add(
            'sessions', id=new_id(), project='thing', ours=ours,
            ticket=ticket, machine='box', role=role, state='ended', started=now() - ago, updated=now(),
        )  # fmt: skip


def ready(store: Store, **settings: object) -> None:
    floor_sessions.hello(store, 'box', BOX)
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, 'thing', 'Work', key=key, state='ready')
    if settings:
        projects.update(store, OWNER, 'thing', settings=settings)


def orchestrator(store: Store) -> Who:
    store.add(
        'sessions', id='o', project='thing', machine='box', role='orchestrator', state='working', ours=1,
        lead_of='',
        started=now() - 2 * shared.DAY, updated=now(),
    )  # fmt: skip
    return Who('agent', 'orchestrator', 'thing', 'o')


def card(store: Store, key: str = 'T-1') -> Row:
    return next(t for t in tickets.board(store, OWNER, 'thing') if t['key'] == key)


def told(store: Store) -> list[Row]:
    ceilings.tell_ceilings(store)
    return asks.waiting(store, OWNER, 'thing')


def ticket_asks(store: Store) -> list[Row]:
    return [ask for ask in told(store) if ask['ticket']]


def test_the_owner_decided_six_and_twenty(store: Store, project: str) -> None:
    settings = projects.get(store, project)['settings']
    assert (settings['builder_starts_per_ticket'], settings['sessions_per_day']) == (6, 20)


def test_only_builder_starts_count_against_the_most(store: Store, project: str) -> None:
    ready(store)
    had(store, 3)
    had(store, 3, role='reviewer')  # reviews and landings do not count
    had(store, 3, ours=0)  # opened by hand: Kairos did not start these
    assert card(store)['at_ceiling'] == 0
    had(store, 3)
    assert card(store)['at_ceiling'] == 6


def test_a_builder_at_the_most_waits_whoever_starts_it(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    boss = orchestrator(store)
    with pytest.raises(Refused, match='T-1 had 6 builder starts, and at most 6 may start'):
        floor_sessions.start(store, OWNER, project, 'T-1')
    with pytest.raises(Refused, match='T-1 had 6 builder starts, and at most 6 may start'):
        floor_sessions.start(store, boss, project, 'T-1')
    with pytest.raises(Refused, match='T-1 had 6 builder starts, and at most 6 may start'):
        floor_sessions._start(store, KAIROS, project, 'T-1', '', '', '')
    assert floor_sessions.start(store, boss, project, 'T-2')['state'] == 'queued'
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_a_review_at_the_most_goes_on(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    tickets_move.move(store, OWNER, project, 'T-1', 'built')
    assert card(store)['at_ceiling'] == 0  # no builder is needed on a built ticket: nothing is held back
    assert floor_sessions.start(store, OWNER, project, 'T-1', role='reviewer')['role'] == 'reviewer'


def test_a_session_at_work_still_hears_messages_at_the_ceiling(store: Store, project: str) -> None:
    ready(store, builder_starts_per_ticket=1, sessions_per_day=1)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    floor_orchestrator.say(store, OWNER, id, 'Blue, please')
    assert shared.session(store, id)['state'] == 'starting'


def test_a_wake_up_of_a_builder_is_a_builder_start(store: Store, project: str) -> None:
    ready(store)
    had(store, 5)
    boss = orchestrator(store)
    old = store.one("SELECT id FROM sessions WHERE ticket = 'T-1' ORDER BY rowid LIMIT 1")['id']
    floor_orchestrator.say(store, boss, old, 'Look again')  # the sixth start: it wakes up and counts
    assert shared.session(store, old)['wakes'] == 1
    assert card(store)['at_ceiling'] == 0  # it is at work: nothing is held back yet
    floor_sessions.end(store, old, 'ended')
    assert card(store)['at_ceiling'] == 6
    with pytest.raises(Refused, match='T-1 had 6 builder starts'):
        floor_orchestrator.say(store, boss, old, 'And again')
    with pytest.raises(Refused, match='T-1 had 6 builder starts'):
        floor_orchestrator.say(store, OWNER, old, 'And again')


def test_a_ticket_with_a_builder_at_work_is_not_held_back_by_its_most(store: Store, project: str) -> None:
    ready(store)
    had(store, 5)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']  # the sixth start, at work now
    assert card(store)['at_ceiling'] == 0
    assert tickets.full(store, OWNER, project, 'T-1')['at_ceiling'] == 0  # the ticket view says the same
    assert told(store) == []  # no card message and no question while that builder is at work
    floor_sessions.end(store, id, 'ended')
    assert card(store)['at_ceiling'] == 6
    assert tickets.full(store, OWNER, project, 'T-1')['at_ceiling'] == 6
    assert len(ticket_asks(store)) == 1


def test_a_review_woken_at_the_most_goes_on(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    tickets_move.move(store, OWNER, project, 'T-1', 'built')
    id = floor_sessions.start(store, OWNER, project, 'T-1', role='reviewer')['id']
    floor_sessions.end(store, id, 'ended')
    floor_orchestrator.say(
        store, orchestrator(store), id, 'Check the rename again'
    )  # no Refused: a review is not counted
    assert shared.session(store, id)['wakes'] == 0
    assert shared.session(store, id)['state'] == 'starting'


def test_a_review_goes_on_on_a_ticket_whose_next_start_is_a_builders_at_the_most(
    store: Store, project: str
) -> None:
    ready(store)
    had(store, 6)
    assert card(store)['at_ceiling'] == 6
    id = floor_sessions.start(store, OWNER, project, 'T-1', role='reviewer')[
        'id'
    ]  # the builder waits; the review goes on
    floor_sessions.end(store, id, 'ended')
    floor_orchestrator.say(
        store, orchestrator(store), id, 'Check the rename again'
    )  # a review woken up goes on too
    assert shared.session(store, id)['wakes'] == 0
    assert shared.session(store, id)['state'] == 'starting'


def test_a_builder_woken_by_the_orchestrator_takes_a_stopped_ticket_up(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Stop')
    old = store.one("SELECT id FROM sessions WHERE ticket = 'T-1' ORDER BY rowid LIMIT 1")['id']
    floor_orchestrator.say(store, orchestrator(store), old, 'Look again')
    assert card(store)['stopped'] == 0
    assert shared.session(store, old)['state'] == 'starting'


def test_a_member_neither_starts_nor_wakes_a_builder_that_stop_holds(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Stop')
    member = Who('person', 'Anna', project, id='anna')
    with pytest.raises(Refused, match='until the owner or the orchestrator takes it up'):
        floor_sessions._start(store, member, project, 'T-1', '', '', '')
    old = shared.session(
        store, store.one("SELECT id FROM sessions WHERE ticket = 'T-1' ORDER BY rowid LIMIT 1")['id']
    )
    with pytest.raises(Refused, match='until the owner or the orchestrator takes it up'):
        ceilings._check_room(store, member, old)
    rules._count_wake(store, member, old)
    assert card(store)['stopped'] == 1  # the wake-up by a member lifts nothing
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_the_owner_lifts_a_stop_by_waking_a_builder(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Stop')
    old = store.one("SELECT id FROM sessions WHERE ticket = 'T-1' ORDER BY rowid LIMIT 1")['id']
    floor_orchestrator.say(store, OWNER, old, 'Look again')
    assert card(store)['stopped'] == 0
    assert shared.session(store, old)['state'] == 'starting'


def test_the_question_says_what_the_last_session_said(store: Store, project: str) -> None:
    ready(store)
    had(store, 5)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    floor_sessions.end(store, id, 'ended')
    store.set('sessions', {'id': id}, said='The rename is still wrong. Check the old name first.')
    (ask,) = ticket_asks(store)
    assert ask['advice'] == 'Its last session, builder, said: The rename is still wrong.'


def test_the_question_says_a_failure_said_nothing(store: Store, project: str) -> None:
    ready(store)
    had(store, 5)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    floor_sessions.end(store, id, 'failed')
    (ask,) = ticket_asks(store)
    assert ask['advice'] == 'Its last session, builder, failed and said nothing.'


def test_a_project_gets_twenty_sessions_in_a_day_whoever_starts_them(store: Store, project: str) -> None:
    ready(store, coordinator=True)
    floor_orchestrator.wake(store)
    had(store, 20, ticket=None)
    for who in (OWNER, orchestrator(store)):
        with pytest.raises(Refused, match='20 sessions in the last 24 hours'):
            floor_sessions.start(store, who, project, 'T-1')
    floor_sessions.end(store, 'o', 'ended')
    tickets_move.move(store, OWNER, project, 'T-1', 'idea')
    assert floor_orchestrator.wake(store) == []  # a new orchestrator would be one more
    with pytest.raises(Refused, match='20 sessions in the last 24 hours'):
        floor_orchestrator.talk(store, OWNER, project, 'Hello')
    assert floor_orchestrator.thread(store, OWNER, project) == []
    store.run('UPDATE sessions SET started = started - ?', shared.DAY)
    assert floor_orchestrator.wake(store) == [project]
    assert floor_sessions.start(store, OWNER, project, 'T-2')['state'] == 'queued'


def test_an_old_question_that_only_says_seen_is_replaced_by_the_new_one(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    tickets_move.move(store, OWNER, project, 'T-1', 'ready')
    old = 'T-1 had 6 sessions. Nothing more starts?'
    asks.add(store, KAIROS, project, old, '', ['Seen'], 'T-1', says='ticket_full')
    (ask,) = ticket_asks(store)
    assert ask['options'] == ['Go on', 'Stop']
    assert len(told(store)) == 1


def test_the_owner_is_asked_once_when_a_builder_is_needed_again(store: Store, project: str) -> None:
    ready(store)
    had(store, 5)
    assert told(store) == []
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    assert told(store) == []  # the last one is still at work
    floor_sessions.end(store, id, 'ended')
    (ask,) = ticket_asks(store)
    assert ask['ticket'] == 'T-1' and 'T-1 had 6 builder starts' in ask['question']
    assert ask['options'] == ['Go on', 'Stop'] and ask['says'] == 'ticket_full'
    assert told(store) == [ask] and told(store) == [ask]  # still one question, until the owner answers


def test_nothing_is_asked_about_a_ticket_nobody_needs_a_builder_for(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    assert told(store) == [] and card(store)['at_ceiling'] == 0
    tickets_move.move(store, OWNER, project, 'T-1', 'built')  # it waits for a review
    assert told(store) == []


def test_nothing_is_asked_about_a_ticket_that_waits_for_another(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])  # T-2 is not closed: T-1 waits
    assert told(store) == []
    assert card(store)['at_ceiling'] == 6  # still at its most, and said so on the card, with the other reason
    tickets_move.move(store, OWNER, project, 'T-2', 'done')
    (ask,) = ticket_asks(store)
    assert ask['ticket'] == 'T-1'


def test_go_on_gives_that_ticket_room_for_as_many_again_and_starts_its_builder(
    store: Store, project: str
) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Go on')
    assert card(store)['at_ceiling'] == 0
    started = tickets.get(store, project, 'T-1')['session']
    assert started is not None and shared.session(store, started)['role'] == 'builder'
    floor_sessions.end(store, started, 'ended')
    assert tickets.get(store, project, 'T-1')['room'] == 6
    assert ticket_asks(store) == []  # the ticket has room, and nothing is asked
    assert (
        floor_sessions.start(store, OWNER, project, 'T-1')['state'] == 'queued'
    )  # room for six more: not seven


def test_go_on_without_a_place_keeps_the_room_and_says_so(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    store.run('UPDATE machines SET seen = 0')  # no machine is on: the builder cannot start yet
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Go on')
    assert tickets.get(store, project, 'T-1')['room'] == 6
    assert tickets.get(store, project, 'T-1')['session'] is None
    said = [a['text'] for a in tickets.full(store, OWNER, project, 'T-1')['activity']]
    assert any(text.startswith('The owner said Go on') for text in said)
    assert any(text.startswith('Its builder does not start yet') for text in said)


def test_stop_starts_nothing_and_says_so_on_the_ticket(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Stop')
    assert card(store)['stopped'] == 1
    assert tickets.get(store, project, 'T-1')['session'] is None
    with pytest.raises(Refused, match='the owner said Stop'):
        floor_sessions._start(store, KAIROS, project, 'T-1', '', '', '')
    assert ticket_asks(store) == []  # answered: no second question
    said = [a['text'] for a in tickets.full(store, OWNER, project, 'T-1')['activity']]
    assert any(text.startswith('The owner said Stop: nothing starts on T-1') for text in said)


def test_the_owner_or_the_orchestrator_takes_up_a_stopped_ticket(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Stop')
    boss = orchestrator(store)
    taken = floor_sessions.start(store, boss, project, 'T-1')
    assert taken['state'] == 'queued'
    assert tickets.get(store, project, 'T-1')['stopped'] == 0


def test_only_the_owner_answers_the_question_and_only_with_its_answers(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    (ask,) = ticket_asks(store)
    with pytest.raises(Refused):
        floor_orchestrator.answer_card(store, orchestrator(store), ask['id'], 'Go on')
    with pytest.raises(Refused, match='Go on or Stop'):
        floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Seen')
    assert ticket_asks(store) == [ask]  # still open, and nothing changed
    assert tickets.get(store, project, 'T-1')['room'] == 0


def test_a_raised_number_takes_the_question_away(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    assert len(ticket_asks(store)) == 1
    projects.update(store, OWNER, project, settings={'builder_starts_per_ticket': 7})
    assert ticket_asks(store) == []
    assert card(store)['at_ceiling'] == 0


def test_the_owner_raising_the_number_in_the_hub_takes_the_question_away_at_once(
    store: Store, project: str, tmp_path: Path
) -> None:
    ready(store)
    had(store, 6)
    ceilings.tell_ceilings(store)
    assert len(asks.waiting(store, OWNER, project)) == 1
    hub = TestClient(
        make_hub(Settings(data=tmp_path / 'hub', address='http://testserver'), store, ticks=3600)
    )
    hub.headers['X-Kairos'] = '1'
    assert hub.post('/api/sign-in', json={'key': make_key(store, 'owner', 'owner')}).status_code == 200
    reply = hub.patch(f'/api/projects/{project}', json={'settings': {'builder_starts_per_ticket': 7}})
    assert reply.status_code == 200
    assert asks.waiting(store, OWNER, project) == []  # no call to tell_ceilings here: the hub's own


def test_a_ticket_stuck_under_the_old_count_goes_on_by_itself(store: Store, project: str) -> None:
    ready(store)
    had(store, 2)
    had(store, 4, role='reviewer')  # six sessions in all, the old count: two builder starts now
    assert card(store)['at_ceiling'] == 0
    assert floor_sessions.start(store, OWNER, project, 'T-1')['state'] == 'queued'


def test_the_number_kept_under_the_old_name_stays(store: Store, project: str) -> None:
    current = projects.get(store, project)['settings']
    old = {name: value for name, value in current.items() if name != 'builder_starts_per_ticket'}
    store.set('projects', {'id': project}, settings={**old, 'sessions_per_ticket': 3, 'sessions_per_day': 5})
    settings = projects.get(store, project)['settings']
    assert settings['builder_starts_per_ticket'] == 3
    assert settings['sessions_per_day'] == 5


def test_the_owner_is_told_once_a_day_that_the_day_is_full(store: Store, project: str) -> None:
    ready(store)
    had(store, 20, ticket=None)
    assert '20 sessions in the last 24 hours' in told(store)[0]['question']
    assert len(told(store)) == 1
    store.run('UPDATE marks SET value = value - ?', shared.DAY)
    assert len(told(store)) == 2


def test_only_the_owner_changes_a_ceiling(store: Store, project: str) -> None:
    for name in ('builder_starts_per_ticket', 'sessions_per_day'):
        with pytest.raises(Refused, match="Only the owner can change a project's settings"):
            projects.update(store, AGENT, project, settings={name: 100})
        for wrong in (0, -1, '6', True, '', 2.5):
            with pytest.raises(Refused, match=rf'{name}\) must be a whole number of 1 or more'):
                projects.update(store, OWNER, project, settings={name: wrong})


def test_an_answer_at_the_ceiling_is_taken_back_with_the_reason_and_not_kept_for_room(
    store: Store, project: str
) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    floor_sessions.end(store, id, 'ended')
    had(store, 5)  # six builder starts in all: the most
    ask = asks.add(store, Who('agent', 'builder', project, id), project, 'Ship it?', session=id)
    with pytest.raises(Refused, match='6 builder starts'):
        floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Yes')
    assert asks.get(store, ask['id'])['answer'] is None  # not kept on its way until there is room
    assert floor_orchestrator.on_its_way(store, OWNER, project) == []


@pytest.mark.parametrize('role', ['builder', 'reviewer'])
def test_an_answer_at_the_ceiling_reaches_the_session_that_has_the_ticket_now(
    store: Store, project: str, role: str
) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    ask = asks.add(store, Who('agent', 'builder', project, id), project, 'Ship it?', session=id)
    store.set('asks', {'id': ask['id']}, ticket='T-2')  # about another ticket: it does not hold T-1 (KAI-401)
    floor_sessions.end(store, id, 'ended')
    had(store, 4 if role == 'builder' else 5)
    there = floor_sessions.start(
        store, OWNER, project, 'T-1', role=role
    )  # now six builder starts in all: the most
    assert there['role'] == role and 'T-1' in tickets.at_ceiling(store, project)
    assert floor_orchestrator.answer_card(store, OWNER, ask['id'], 'Yes')['answer'] == 'Yes'
    said = store.all("SELECT payload FROM jobs WHERE session = ? AND kind = 'say'", there['id'])
    assert any('The owner answers: Yes' in str(job['payload']) for job in said)  # it hears it: no new start
    assert shared.session(store, id)['state'] == 'ended'
