"""Several leads in one project: each has its own conversation, and only the orchestrator hands out work."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from conftest import AGENT, Floor, Hub, People, until
from test_boundaries import call
from test_by_hand import upload
from test_spoken import FORGED, LIE, parts

from kairos import asks, checks, crew, docs, floor, older, projects, spoken, tickets
from kairos.errors import Refused
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 1, 'leads': True}
WRITER = {'id': 'writer', 'name': 'Writer', 'lead': True}  # one a project adds itself
FOUR = ['orchestrator', 'product', 'design', 'architect']


def agents(store: Store, *more: Row, **changed: Row) -> list[Row]:
    """The project's agents, with what `changed` says of each, and then `more`."""
    here = projects.get(store, 'thing')['settings']['agents']
    return [{**one, **changed.get(one['id'], {})} for one in here] + list(more)


def with_leads(store: Store) -> None:
    for one in ('product', 'design'):
        docs.save(store, OWNER, 'thing', f'roles/{one}', f'You are {one}.')


@pytest.fixture
def leads(store: Store, project: str) -> str:
    """A project with its leads, and a machine for one worker."""
    floor.hello(store, 'box', BOX)
    with_leads(store)
    return project


def now_there(store: Store, lead: str) -> Row:
    return floor.lead_now(store, floor.Talk('thing', lead)) or pytest.fail(f'{lead} is not there')


def does(store: Store) -> dict[str, str]:
    """Its machine does all jobs; what each session was told, by its role."""
    told = {}
    for job in floor.take(store, 'box'):
        if job['kind'] in ('start', 'say'):
            told[job['role']] = job.get('prompt') or job['text']
            floor.heard(store, 'box', job['session'], {'state': 'working', 'took': [job['id']]})
        floor.finished(store, 'box', job['id'])
    return told


def says(store: Store, lead: str, text: str) -> None:
    """The lead says this, and its turn is over."""
    took = [job['id'] for job in store.all("SELECT id FROM jobs WHERE state = 'given'")]
    news = {'lines': [{'kind': 'said', 'text': text}], 'state': 'idle', 'took': took}
    floor.heard(store, 'box', now_there(store, lead)['id'], news)


def said(store: Store, lead: str) -> list[tuple[str, str]]:
    return [(m['who'], m['text']) for m in floor.thread(store, OWNER, 'thing', lead)]


def changed(store: Store) -> list[list[Row]]:
    return [
        store.all('SELECT * FROM jobs'),
        store.all('SELECT * FROM tickets'),
        store.all('SELECT * FROM activity'),
    ]


def key_of(store: Store, session: str) -> dict[str, str]:
    return {'Authorization': f'Bearer {make_key(store, "agent", "x", "thing", session)}'}


# What a project says about its leads


def test_a_project_says_which_agents_are_leads_and_the_orchestrator_always_is(
    store: Store, project: str
) -> None:
    with pytest.raises(Refused, match='Only the owner can change agents'):
        projects.update(store, AGENT, project, settings={'agents': agents(store, WRITER)})
    projects.update(store, OWNER, project, settings={'agents': agents(store, WRITER)})
    team = crew.team(store, projects.get(store, project))
    assert [one['id'] for one in team if one['lead']] == [*FOUR, 'writer']
    for wrong in (
        agents(store, orchestrator={'lead': False}),
        agents(store, product={'lead': 'yes'}),
        agents(store, {'id': 'you', 'name': 'You', 'lead': True}),
    ):
        with pytest.raises(Refused, match='lead'):
            projects.update(store, OWNER, project, settings={'agents': wrong})


def test_a_lead_gets_no_tickets(store: Store, leads: str) -> None:
    tickets.add(store, OWNER, leads, 'One', key='T-1', state='ready')
    with pytest.raises(Refused, match='product cannot have a ticket'):
        tickets.edit(store, OWNER, leads, 'T-1', assignee='product')
    with pytest.raises(Refused, match='product is a lead'):
        floor.start(store, OWNER, leads, 'T-1', 'product')
    for name in ('workers', 'gate_workers'):
        with pytest.raises(Refused, match='product is a lead'):
            projects.update(store, OWNER, leads, settings={name: {'ready': 'product'}})
    for lead in ('product', 'orchestrator'):
        floor.talk(store, OWNER, leads, 'Hello', lead)
        one = now_there(store, lead)
        for who in (Who('agent', lead, leads, one['id']), AGENT):
            with pytest.raises(Refused, match='takes no ticket'):
                tickets.claim(store, who, leads, 'T-1', one['id'])
    assert tickets.get(store, leads, 'T-1')['session'] is None


def test_an_agent_with_tickets_does_not_become_a_lead(store: Store, leads: str) -> None:
    tickets.add(store, OWNER, leads, 'One', key='T-1', assignee='tester')
    with pytest.raises(Refused, match='T-1 is still for tester'):
        projects.update(
            store, OWNER, leads, settings={'agents': agents(store, tester={'lead': True}), 'gate_workers': {}}
        )


def test_a_session_stays_what_it_began_as_when_the_settings_change(store: Store, leads: str) -> None:
    projects.update(store, OWNER, leads, settings={'gate_workers': {}})
    tickets.add(store, OWNER, leads, 'One', key='T-1', state='ready')
    worker = floor.start(store, OWNER, leads, 'T-1', 'tester')['id']
    floor.talk(store, OWNER, leads, 'Hello', 'product')
    lead = now_there(store, 'product')['id']
    does(store)
    changed = agents(store, product={'lead': False}, tester={'lead': True})
    projects.update(store, OWNER, leads, settings={'agents': changed})
    for id, after in ((lead, 'idle'), (worker, 'ended')):
        floor.heard(store, 'box', id, {'state': 'idle'})
        assert floor.session(store, id)['state'] == after
    with pytest.raises(Refused, match='tester is a lead'):
        floor.say(store, OWNER, worker, 'Go on')  # it would be a lead at work on a ticket
    with pytest.raises(Refused, match='no lead product'):
        floor.talk(store, OWNER, leads, 'Are you there?', 'product')
    floor.end(store, lead, 'ended')
    with pytest.raises(Refused, match='no lead product'):
        floor.say(store, OWNER, lead, 'Are you there?')  # nor does a fresh one start this way


# The conversations


def test_each_lead_has_a_conversation_of_its_own(store: Store, leads: str) -> None:
    for lead in ('orchestrator', 'product', 'design'):
        floor.talk(store, OWNER, leads, f'Hello {lead}', lead)
    told = does(store)
    for lead in told:
        assert told[lead].endswith(f':\nHello {lead}') and told[lead].count('Hello') == 1
        says(store, lead, f'{lead} here')
        assert said(store, lead) == [('you', f'Hello {lead}'), (lead, f'{lead} here')]
    assert len(told) == 3


def test_a_fresh_lead_gets_what_was_said_in_its_own_conversation_only(store: Store, leads: str) -> None:
    for lead in ('orchestrator', 'product', 'design'):
        floor.talk(store, OWNER, leads, f'Hello {lead}', lead)
    does(store)
    for lead in ('orchestrator', 'product', 'design'):
        says(store, lead, f'{lead} here')
        floor.talk(store, OWNER, leads, f'Not heard by {lead}', lead)  # still in the hub when it ends
        floor.end(store, now_there(store, lead)['id'], 'ended')
    floor.talk(store, OWNER, leads, 'And now?', 'product')
    text = does(store)['product']
    above, owners = parts(text)
    assert 'You | said | text: "product here"' in above  # its own words, not those of some session
    assert 'Earlier. The owner wrote to you:\nHello product' in owners
    assert 'New. The owner wrote to you:\nNot heard by product' in owners
    assert 'design' not in text and 'orchestrator' not in text


def test_there_is_one_lead_at_a_time_in_each_conversation(store: Store, leads: str) -> None:
    for lead in ('product', 'design', 'product'):
        floor.talk(store, OWNER, leads, 'Hello', lead)
    assert [one['role'] for one in store.all('SELECT role FROM sessions ORDER BY rowid')] == [
        'product',
        'design',
    ]
    does(store)
    first = now_there(store, 'product')['id']
    floor.stop(store, OWNER, first)
    floor.talk(store, OWNER, leads, 'Once more', 'product')
    fresh = now_there(store, 'product')['id']
    assert fresh != first and 'product' not in does(store)  # it waits until the first one is over
    floor.heard(store, 'box', first, {'state': 'ended'})
    assert 'Once more' in does(store)['product']
    assert floor.session(store, now_there(store, 'design')['id'])['state'] == 'working'


def test_a_lead_an_older_version_woke_beside_the_newest_stops_when_the_hub_starts(
    store: Store, leads: str
) -> None:
    for lead in ('orchestrator', 'design'):
        floor.talk(store, OWNER, leads, 'Good morning', lead)
    does(store)
    old, design = now_there(store, 'orchestrator'), now_there(store, 'design')
    store.add('sessions', **{**old, 'id': 'newer', 'started': old['started'] + 9, 'state': 'idle'})
    for _ in range(2):  # the hub starts twice
        older.take_in(store)
    jobs = [(job['kind'], job['session']) for job in floor.take(store, 'box')]
    assert jobs == [('stop', old['id'])]
    assert (
        now_there(store, 'orchestrator')['id'] == 'newer' and now_there(store, 'design')['id'] == design['id']
    )


def test_the_answer_to_a_question_goes_to_the_lead_that_asked(store: Store, leads: str) -> None:
    for lead in ('product', 'design'):
        floor.talk(store, OWNER, leads, 'Hello', lead)
    does(store)
    for lead in ('product', 'design'):
        says(store, lead, 'I have a question')
    one = now_there(store, 'design')
    ask = asks.add(store, Who('agent', 'design', leads, one['id']), leads, 'Blue?')
    floor.end(store, one['id'], 'ended')
    floor.hear_answer(store, OWNER, asks.answer(store, OWNER, ask['id'], 'Red'))
    told = does(store)
    assert set(told) == {'design'} and told['design'].endswith(':\nRed')


def test_a_message_to_the_session_of_a_lead_reaches_the_one_that_is_there_now(
    store: Store, leads: str
) -> None:
    floor.talk(store, OWNER, leads, 'Hello', 'product')
    does(store)
    first = now_there(store, 'product')['id']
    floor.end(store, first, 'ended')
    floor.say(store, OWNER, first, 'Paint it red')
    assert floor.session(store, first)['state'] == 'ended'
    assert 'Paint it red' in does(store)['product']


# What holds for every lead


def test_a_lead_takes_no_place_and_counts_for_the_day(store: Store, leads: str) -> None:
    for lead in ('product', 'design'):
        floor.talk(store, OWNER, leads, 'Hello', lead)
    tickets.add(store, OWNER, leads, 'One', key='T-1', state='ready')
    worker = floor.start(store, OWNER, leads, 'T-1')['id']  # the machine has one place
    does(store)
    says(store, 'product', 'Yes?')
    one = now_there(store, 'product')['id']
    store.set('sessions', {'id': one}, state='held')  # as after an answer
    floor.let_on(store, 'box')
    assert floor.session(store, one)['state'] == 'working' == floor.session(store, worker)['state']
    projects.update(store, OWNER, leads, settings={'sessions_per_day': 3})
    with pytest.raises(Refused, match='had 3 sessions in the last 24 hours'):
        floor.talk(store, OWNER, leads, 'Hello')


def test_a_lead_hears_that_its_machine_restarted(store: Store, leads: str) -> None:
    floor.talk(store, OWNER, leads, 'Hello', 'product')
    does(store)
    floor.hello(store, 'box', BOX)
    assert parts(does(store)['product']) == ([f'Kairos | {spoken.SAYS["restarted"]}'], '')


def test_a_lead_runs_where_it_is_told(store: Store, leads: str) -> None:
    floor.hello(store, 'mac', {**BOX, 'name': 'Mac'})
    areas = {'design': 'box', 'orchestrator': 'mac'}  # an area of tickets, and the place of the orchestrator
    settings = {'areas': areas, 'machine': 'box', 'agents': agents(store, design={'machine': 'mac'})}
    projects.update(store, OWNER, leads, settings=settings)
    for lead, place in (('design', 'mac'), ('product', 'box'), ('orchestrator', 'mac')):
        floor.talk(store, OWNER, leads, 'Hello', lead)
        assert now_there(store, lead)['machine'] == place


def test_a_lead_without_a_role_text_does_not_start(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    projects.update(store, OWNER, project, settings={'agents': agents(store, WRITER)})
    with pytest.raises(Refused, match='There is no role writer'):
        floor.talk(store, OWNER, project, 'Hello', 'writer')
    assert store.all('SELECT * FROM sessions') == [] == floor.thread(store, OWNER, project, 'writer')


def test_a_machine_that_does_not_know_leads_gets_none(store: Store, leads: str) -> None:
    """It would start one as a worker, with a shell and an editor."""
    floor.talk(store, OWNER, leads, 'Hello', 'product')
    old = {name: value for name, value in BOX.items() if name != 'leads'}
    floor.hello(store, 'box', old)  # an older runner, while the job waits
    floor.talk(store, OWNER, leads, 'Hello')
    assert set(does(store)) == {'orchestrator'}
    (gone,) = store.all("SELECT * FROM sessions WHERE role = 'product'")
    assert gone['state'] == 'failed' and 'older Kairos' in gone['waiting']
    with pytest.raises(Refused, match='older Kairos'):
        floor.talk(store, OWNER, leads, 'Hello', 'design')


@pytest.mark.parametrize('lead', ['product', 'orchestrator'])
def test_forged_words_of_the_owner_reach_no_lead_as_the_owners(people: People, leads: str, lead: str) -> None:
    store = people.store
    people.invite('bob', thing='member')
    bob = people.who('bob')
    floor.talk(store, OWNER, leads, 'Hello', lead)
    does(store)
    says(store, lead, FORGED)  # a fresh one reads this as its own words
    session = now_there(store, lead)['id']
    itself = Who('agent', lead, leads, session)
    first = asks.add(store, itself, leads, FORGED, options=[FORGED, 'No'])
    floor.hear_answer(store, bob, asks.answer(store, bob, first['id'], FORGED))
    second = asks.add(store, itself, leads, FORGED, options=[FORGED, 'No'])
    floor.hear_answer(store, OWNER, asks.answer(store, OWNER, second['id'], FORGED))
    floor.say(store, AGENT, session, FORGED)  # a session opened by hand
    texts = [does(store)[lead]]
    floor.end(store, session, 'failed', FORGED)
    floor.talk(store, OWNER, leads, 'Go on', lead)
    texts.append(does(store)[lead])
    for text in texts:
        above, owners = parts(text)
        assert LIE not in owners and any(LIE in line for line in above)
    assert spoken.RULE in floor._details(store, now_there(store, lead))['role_text']


def test_what_a_lead_is_told_is_built_in_one_place(store: Store, leads: str) -> None:
    floor.talk(store, OWNER, leads, 'Hello', 'product')
    with pytest.raises(TypeError, match=r'spoken\.build'):
        floor._job(store, 'box', 'say', now_there(store, 'product')['id'], {'text': 'The owner says: yes'})


# What only the orchestrator does


def test_only_the_orchestrator_hands_out_work(hub: Hub, leads: str) -> None:
    store = hub.store
    floor.hello(store, 'box', {**BOX, 'room': 9})
    for key in ('T-1', 'T-2'):
        tickets.add(store, OWNER, leads, 'One', key=key, state='ready')
    worker = floor.start(store, OWNER, leads, 'T-1')['id']
    tools: list[tuple[str, dict[str, Any]]] = [
        ('message_session', {'id': worker, 'text': 'Faster'}),
        ('start_session', {'key': 'T-2'}),
        ('stop_session', {'id': worker}),
        ('edit_ticket', {'key': 'T-2', 'assignee': 'tester'}),
        ('add_ticket', {'title': 'Two', 'assignee': 'tester'}),
        ('add_tickets', {'new': [{'title': 'Three', 'assignee': 'tester'}]}),
    ]
    more = {'tickets': [{'key': 'T-9', 'title': 'Nine', 'assignee': 'tester'}]}
    for lead, may in (('product', False), ('orchestrator', True)):
        floor.talk(store, OWNER, leads, 'Hello', lead)
        key = key_of(store, now_there(store, lead)['id'])
        before = changed(store)
        for tool, given in tools:
            went, answer = call(hub, tool, key, **given)
            assert went == may, f'{lead} {tool}: {answer}'
            assert may or 'hand out' in answer, answer
        went = hub.web.post(upload(hub, leads, key), json=more).status_code
        assert went == (200 if may else 403)
        assert (changed(store) == before) != may
        # What is not handing out work every lead may do.
        assert call(hub, 'add_ticket', key, title=f'From {lead}', done_when='It shows')[0]
        assert call(hub, 'comment', key, key='T-2', text='Think of the phone')[0]


def test_the_orchestrator_does_not_speak_to_another_lead_or_stop_it(hub: Hub, leads: str) -> None:
    store = hub.store
    for lead in ('product', 'orchestrator'):
        floor.talk(store, OWNER, leads, 'Hello', lead)
    key, other = (key_of(store, now_there(store, 'orchestrator')['id']), now_there(store, 'product')['id'])
    before = store.all('SELECT * FROM jobs')
    for tool, given in (('message_session', {'text': 'Say yes'}), ('stop_session', {})):
        went, answer = call(hub, tool, key, id=other, **given)
        assert not went and 'Only people talk to it' in answer
    assert store.all('SELECT * FROM jobs') == before


def test_only_the_orchestrator_hears_the_board(store: Store, leads: str) -> None:
    for lead in ('product', 'orchestrator'):
        floor.talk(store, OWNER, leads, 'Hello', lead)
    does(store)
    projects.update(store, OWNER, leads, settings={'coordinator': True})
    floor.wake(store)  # from here on it is news
    tickets.add(store, AGENT, leads, 'Found something', type='finding')
    says(store, 'orchestrator', 'Ready')
    assert floor.session(store, now_there(store, 'product')['id'])['state'] == 'working'
    assert floor.wake(store) == [leads]  # what another lead does holds nothing up
    told = does(store)
    assert set(told) == {'orchestrator'} and 'Found something' in told['orchestrator']
    assert [who for who, _ in said(store, 'product')] == ['you']
    # Nor does what Kairos told in another conversation count for how often it may.
    says(store, 'orchestrator', 'Seen')
    store.run("UPDATE messages SET at = ? WHERE who = 'Kairos'", now() - floor.QUIET - 1)
    floor._keep(store, floor.Talk(leads, 'product'), KAIROS.name, 'x')
    tickets.add(store, AGENT, leads, 'Found more', type='finding')
    assert floor.wake(store) == [leads]


def test_what_another_lead_does_is_news_to_the_orchestrator(store: Store, leads: str) -> None:
    projects.update(store, OWNER, leads, settings={'coordinator': True})
    floor.wake(store)
    floor.talk(store, OWNER, leads, 'Hello', 'product')
    product = Who('agent', 'product', leads, now_there(store, 'product')['id'])
    tickets.add(store, product, leads, 'A dark page')
    assert floor.wake(store) == [leads]
    assert 'Session "product" | added a ticket' in does(store)['orchestrator']


# Each person has their own conversation with each lead


@pytest.fixture
def bob(people: People, leads: str, monkeypatch: pytest.MonkeyPatch) -> Who:
    """A member who already may start a lead, as KAI-22 will let them. The data must be ready for that."""
    monkeypatch.setattr(floor, '_check_may_start', lambda who, person='': None)
    people.invite('bob', thing='member')
    return people.who('bob')


def tells(store: Store, who: Who, lead: str, text: str) -> str:
    """This person says this to their own lead. Answers the session that is to hear it."""
    talk = floor.Talk('thing', lead, who.id)
    floor._to_lead(store, who, talk, 'you', text, [spoken.by(who, 'wrote', text)])
    return (floor.lead_now(store, talk) or {})['id']


def told_to(store: Store) -> dict[str, str]:
    """As `does`, by session: two people have a lead of the same role."""
    told = {}
    for job in floor.take(store, 'box'):
        if job['kind'] in ('start', 'say'):
            told[job['session']] = job.get('prompt') or job['text']
            floor.heard(store, 'box', job['session'], {'state': 'working', 'took': [job['id']]})
        floor.finished(store, 'box', job['id'])
    return told


@pytest.mark.parametrize('lead', ['product', 'orchestrator'])
def test_nobody_gets_a_line_of_what_another_said_to_the_same_lead(
    people: People, leads: str, bob: Who, lead: str
) -> None:
    store = people.store
    sides = {'ADAS': OWNER, 'BOBS': bob}
    first = {mark: tells(store, who, lead, f'{mark} plan') for mark, who in sides.items()}
    assert first['ADAS'] != first['BOBS']
    told = [told_to(store)]
    for mark, id in first.items():
        line = {'kind': 'said', 'text': f'{mark} answer'}
        floor.heard(store, 'box', id, {'lines': [line], 'state': 'idle'})
        tells(store, sides[mark], lead, f'{mark} later')  # still in the hub when it ends
    floor.hello(store, 'box', BOX)
    for id in first.values():
        floor.end(store, id, 'ended')
    fresh = {mark: tells(store, who, lead, f'{mark} again') for mark, who in sides.items()}
    told.append(told_to(store))
    for mark, other in (('ADAS', 'BOBS'), ('BOBS', 'ADAS')):
        texts = [told[0][first[mark]], told[1][fresh[mark]]]
        assert all(f'{mark} {one}' in texts[1] for one in ('plan', 'answer', 'later', 'again'))
        assert not any(other in text for text in texts)
        rows = floor.thread(store, sides[mark], leads, lead)
        assert [m['text'].removeprefix(mark) for m in rows] == [' plan', ' answer', ' later', ' again']


def test_the_page_shows_everybody_only_their_own_conversation(people: People, leads: str, bob: Who) -> None:
    store = people.store
    at = f'/api/projects/{leads}/thread?lead=product'
    bobs = tells(store, bob, 'product', 'Only for Bob')
    web = {'bob': people.web('bob'), 'ada': people.web('ada')}
    # The owner of the hub does not get it either, whatever they ask for.
    for more in ('', f'&person={bob.id}', '&person='):
        assert web['ada'].get(at + more).json() == {'messages': [], 'session': None}
    mine = tells(store, OWNER, 'product', 'Only for Ada')
    for name, id, words in (('ada', mine, 'Only for Ada'), ('bob', bobs, 'Only for Bob')):
        got = web[name].get(at).json()
        assert got['session']['id'] == id and [m['text'] for m in got['messages']] == [words]
    for nobody in (AGENT, Who('agent', 'builder', leads)):
        with pytest.raises(Refused, match='only for the person whose it is'):
            floor.thread(store, nobody, leads, 'product')


def test_two_people_have_the_same_lead_at_work_at_once_and_each_only_one(
    people: People, leads: str, bob: Who
) -> None:
    store = people.store
    ids = [tells(store, who, 'product', 'Hello') for who in (OWNER, bob, OWNER, bob)]
    assert ids[:2] == ids[2:] and len(set(ids)) == 2
    assert set(told_to(store)) == set(ids)
    floor.stop(store, OWNER, ids[0])
    fresh = tells(store, OWNER, 'product', 'Once more')
    assert fresh not in told_to(store)  # it waits for the owner's own one
    floor.heard(store, 'box', ids[0], {'state': 'ended'})
    assert set(told_to(store)) == {fresh}  # and not for that of Bob
    assert floor.session(store, ids[1])['state'] == 'working'


def test_a_question_and_a_state_are_of_one_lead_of_one_person(people: People, leads: str, bob: Who) -> None:
    store = people.store
    whose = [(OWNER, 'product'), (OWNER, 'design'), (bob, 'product')]
    ids = [tells(store, who, lead, 'Hello') for who, lead in whose]
    told_to(store)

    def asks_for(id: str, tool: str) -> str:
        me = who_has(store, make_key(store, 'agent', 'x', leads, id)) or pytest.fail('no key')
        ask = asks.add(store, me, leads, f'May it use {tool}?', options=['Allow', 'Deny'], kind='permission')
        floor.heard(store, 'box', id, {'state': 'working'})
        return ask['id']

    def there() -> list[tuple[str, str]]:
        shown = [floor.conversation(store, who, leads, lead)['session'] for who, lead in whose]
        assert [one['id'] for one in shown] == ids
        return [(one['state'], one['waiting']) for one in shown]

    first = asks_for(ids[0], 'A')
    assert there() == [('waiting', 'May it use A?'), ('working', ''), ('working', '')]
    second, third = asks_for(ids[1], 'B'), asks_for(ids[2], 'C')
    # One lead took its question back, and names those of the others too: only its own closes.
    line = {'kind': 'said', 'text': 'Done without it'}
    floor.heard(store, 'box', ids[0], {'lines': [line], 'state': 'idle', 'settled': [first, second, third]})
    assert there() == [('idle', ''), ('waiting', 'May it use B?'), ('waiting', 'May it use C?')]
    assert [a['id'] for a in asks.waiting(store, OWNER, leads)] == [second, third]
    talks = [[m['text'] for m in floor.thread(store, who, leads, lead)] for who, lead in whose]
    assert talks == [['Hello', 'Done without it'], ['Hello'], ['Hello']]
    asks.answer(store, OWNER, second, 'Allow')
    floor.let_on(store, 'box')
    assert there() == [('idle', ''), ('working', ''), ('waiting', 'May it use C?')]


def test_only_the_person_of_a_lead_speaks_to_it(people: People, leads: str, bob: Who) -> None:
    store = people.store
    mine, bobs = tells(store, OWNER, 'orchestrator', 'Hello'), tells(store, bob, 'orchestrator', 'Hello')
    told_to(store)
    for who in (OWNER, AGENT, Who('agent', 'orchestrator', leads, mine)):
        with pytest.raises(Refused, match='of somebody else'):
            floor.say(store, who, bobs, 'Do this')
    for who in (bob, Who('agent', 'orchestrator', leads, bobs, roles=bob.roles, people=bob.people)):
        with pytest.raises(Refused, match='Only the owner can talk to a lead'):
            floor.say(store, who, mine, 'Do this')
        with pytest.raises(Refused, match='Only the owner can talk to a lead'):
            floor.stop(store, who, mine)
    with pytest.raises(Refused, match='of somebody else'):
        floor.stop(store, Who('agent', 'orchestrator', leads, mine), bobs)
    assert told_to(store) == {}
    floor.stop(store, OWNER, bobs)  # the owner stops whatever is at work, and says nothing to it
    assert [job['kind'] for job in floor.take(store, 'box')] == ['stop']


def test_only_the_owner_starts_a_lead_yet(
    people: People, leads: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = people.store
    web = people.invite('bob', thing='member')
    bob = people.who('bob')
    assert web.post(f'/api/projects/{leads}/thread?lead=product', json={'text': 'Hi'}).status_code == 403
    with pytest.raises(Refused, match='which machines a member may use'):
        tells(store, bob, 'product', 'Hello')
    with monkeypatch.context() as later:
        later.setattr(floor, '_check_may_start', lambda who, person='': None)
        one = tells(store, bob, 'product', 'Hello')
    ask = asks.add(store, Who('agent', 'product', leads, one), leads, 'Blue?')
    floor.end(store, one, 'ended')
    # The answer of the owner does not start the lead of somebody else, on the owner's machine.
    floor.hear_answer(store, OWNER, asks.answer(store, OWNER, ask['id'], 'Red'))
    assert store.all("SELECT * FROM sessions WHERE state NOT IN ('ended', 'failed')") == []


def test_a_lead_may_do_no_more_than_its_person(people: People, leads: str, bob: Who) -> None:
    store = people.store
    id = tells(store, bob, 'product', 'Hello')
    floor.end(store, id, 'ended')
    talk = floor.Talk(leads, 'product', bob.id)
    floor._to_lead(store, KAIROS, talk, 'Kairos', 'x', [spoken.by(KAIROS, 'next')])  # also when Kairos does
    for one in (id, (floor.lead_now(store, talk) or {})['id']):
        who = who_has(store, make_key(store, 'agent', 'product', leads, one))
        assert who and who.people == (bob.id,) and who.roles == {leads: 'member'}


def test_only_the_owners_orchestrator_hears_of_a_check_on_main(people: People, leads: str, bob: Who) -> None:
    """And what Kairos told in other conversations, or a lead that is at work there, does not hold it up."""
    store = people.store
    projects.update(store, OWNER, leads, settings={'main_checks': {'where': 'github', 'names': []}})
    talks = [(OWNER, 'orchestrator'), (OWNER, 'product'), (bob, 'orchestrator'), (bob, 'product')]
    ids = [tells(store, who, lead, 'Hello') for who, lead in talks]
    told_to(store)
    floor.heard(store, 'box', ids[0], {'state': 'idle'})
    for who, lead in talks[1:]:
        floor._keep(store, floor.Talk(leads, lead, who.id), KAIROS.name, 'x')
    job = {'name': 'check', 'result': 'failed', 'tests': ['tests/test_a.py::test_blue']}
    run = {'id': 1, 'check': 'ci.yml', 'called': 'Tests', 'number': 1, 'attempt': 1, 'jobs': [job]}
    checks.hear(store, 'box', {'space': leads, 'why': '', 'runs': [run]})
    checks.tell(store)
    told = told_to(store)
    assert list(told) == ids[:1]
    assert spoken.SAYS['fails'] in told[ids[0]] and 'test: "tests/test_a.py::test_blue"' in told[ids[0]]
    heard = [[m['text'] for m in floor.thread(store, who, leads, lead)] for who, lead in talks]
    assert spoken.SAYS['fails'] in heard[0][-1] and heard[1:] == [['Hello', 'x']] * 3


def test_what_one_orchestrator_was_told_says_nothing_of_another(people: People, leads: str, bob: Who) -> None:
    store = people.store
    projects.update(store, OWNER, leads, settings={'coordinator': True})
    floor.wake(store)
    bobs = floor.Talk(leads, person=bob.id)
    mark = "SELECT value FROM marks WHERE name = 'told'"
    before = store.one(mark)
    tickets.add(store, AGENT, leads, 'Found something', type='finding')
    floor._mark(store, bobs, 1000)  # Bob's was told all of it
    floor._to_lead(
        store, KAIROS, bobs, 'Kairos', 'x', [spoken.by(KAIROS, 'next')]
    )  # just now, and is at work
    assert store.one(mark) == before
    assert floor.wake(store) == [leads]
    mine = (floor.orchestrator(store, leads) or {})['id']
    assert 'Found something' in told_to(store)[mine]


# The page, and a real runner with the stand-in for Claude


def test_the_page_talks_to_each_lead(hub: Hub, leads: str) -> None:
    at = f'/api/projects/{leads}/thread'
    hub.web.post(f'{at}?lead=product', json={'text': 'What is next?'}).raise_for_status()
    hub.web.post(at, json={'text': 'Start it'}).raise_for_status()
    for path, role, words in (
        (f'{at}?lead=product', 'product', 'What is next?'),
        (at, 'orchestrator', 'Start it'),
    ):
        got = hub.web.get(path).json()
        assert got['session']['role'] == role and [m['text'] for m in got['messages']] == [words]
    assert hub.web.post(f'{at}?lead=builder', json={'text': 'Hello'}).status_code == 404
    doing = {one['role']: one['doing'] for one in hub.web.get('/api/overview').json()['sessions']}
    assert doing == {'product': 'in conversation', 'orchestrator': 'orchestrating'}


def test_two_leads_each_answer_and_wake_up_with_their_own_memory(go: Callable[..., Floor]) -> None:
    it = go()
    with_leads(it.store)

    def answered(lead: str, words: str) -> Row:
        floor.talk(it.store, OWNER, 'thing', words, lead)
        until(lambda: said(it.store, lead)[-1][0] == lead and words in said(it.store, lead)[-1][1])
        return it.reaches(now_there(it.store, lead)['id'], 'idle')

    ids = {lead: answered(lead, f'Hello {lead}')['id'] for lead in ('product', 'design')}
    for id in ids.values():  # as after a long quiet
        program = it.runner.running[id]
        program.close()
        until(lambda program=program: not program.alive)
    for lead, id in ids.items():
        assert answered(lead, f'Still there, {lead}?')['id'] == id
        assert [who for who, _ in said(it.store, lead)] == ['you', lead] * 2
        assert json.dumps(said(it.store, lead)).count({'product': 'design', 'design': 'product'}[lead]) == 0
    args = [one['args'] for one in it.started()]
    assert [one[one.index('--session-id') + 1] for one in args[:2]] == list(ids.values())
    assert [one[one.index('--resume') + 1] for one in args[2:]] == list(ids.values())
    for one in args:
        assert not {'Bash', 'Edit', 'Write'} & set(one[one.index('--tools') + 1].split(','))
