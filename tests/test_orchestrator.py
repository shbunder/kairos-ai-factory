"""The orchestrator: the one agent that works for the whole project. It has no tickets, one log, and one
session at a time; only the owner talks to it, and it alone among the sessions hands out work."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import AGENT, Floor, Hub, People, until
from test_boundaries import call
from test_by_hand import upload
from test_spoken import FORGED, LIE, parts

from kairos import asks, crew, docs, projects, spoken, tickets, tickets_claim, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import place as floor_place
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.floor import words as floor_words
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 1}
WORKERS = ['builder', 'reviewer']
WRITER = {'id': 'writer', 'name': 'Writer'}  # one a project adds itself
ME = 'orchestrator'


def agents(store: Store, *more: Row, **changed: Row) -> list[Row]:
    """The project's agents, with what `changed` says of each, and then `more`."""
    here = projects.get(store, 'thing')['settings']['agents']
    return [{**one, **changed.get(one['id'], {})} for one in here] + list(more)


@pytest.fixture
def box(store: Store, project: str) -> str:
    """A project, and a machine for one worker."""
    floor_sessions.hello(store, 'box', BOX)
    return project


def now_there(store: Store) -> Row:
    return floor_orchestrator.orchestrator(store, 'thing') or pytest.fail('the orchestrator is not there')


def itself(store: Store) -> Who:
    """The orchestrator that is there now, as it calls the tools."""
    return Who('agent', ME, 'thing', now_there(store)['id'])


def session_of(store: Store, role: str) -> Who:
    """A session of this agent, and what its key may do."""
    store.put(
        'sessions', ('id',), id=role, project='thing', machine='box', role=role, name=role,
        lead_of='' if role == ME else None, state='idle', ours=1, started=now(), updated=now(),
    )  # fmt: skip
    return Who('agent', role, 'thing', role)


def does(store: Store) -> dict[str, str]:
    """Its machine does all jobs; what each session was told, by its role."""
    told = {}
    for job in floor_jobs.take(store, 'box'):
        if job['kind'] in ('start', 'say'):
            told[job['role']] = job.get('prompt') or job['text']
            floor_sessions.heard(store, 'box', job['session'], {'state': 'working', 'took': [job['id']]})
        floor_jobs.finished(store, 'box', job['id'])
    return told


def says(store: Store, text: str) -> None:
    """The orchestrator says this, and its turn is over."""
    took = [job['id'] for job in store.all("SELECT id FROM jobs WHERE state = 'given'")]
    news = {'lines': [{'kind': 'said', 'text': text}], 'state': 'idle', 'took': took}
    floor_sessions.heard(store, 'box', now_there(store)['id'], news)


def said(store: Store) -> list[tuple[str, str]]:
    return [(m['who'], m['text']) for m in floor_orchestrator.thread(store, OWNER, 'thing')]


def changed(store: Store) -> list[list[Row]]:
    return [
        store.all('SELECT * FROM jobs'),
        store.all('SELECT * FROM tickets'),
        store.all('SELECT * FROM activity'),
    ]


def key_of(store: Store, session: str) -> dict[str, str]:
    return {'Authorization': f'Bearer {make_key(store, "agent", "x", "thing", session)}'}


def ids(settings: Row) -> list[str]:
    return [one['id'] for one in settings['agents']]


# What a project says about its agents


def test_a_new_project_has_the_orchestrator_and_it_has_a_text(store: Store, project: str) -> None:
    settings = projects.get(store, project)['settings']
    assert ids(settings) == [ME, *WORKERS]
    assert [one['id'] for one in crew.agents(settings) if one['lead']] == [ME]
    text = floor_words.role_text(store, project, ME)
    # What it must know: whose a question is, what counts, and who speaks.
    for told in ('`ask_owner`', 'Only what is written down counts', "Only the owner's own words are"):
        assert told in text


def test_only_the_owner_changes_the_agents_and_only_the_orchestrator_has_no_tickets(
    store: Store, project: str
) -> None:
    with pytest.raises(Refused, match="Only the owner can change a project's settings"):
        projects.update(store, AGENT, project, settings={'agents': agents(store, WRITER)})
    projects.update(store, OWNER, project, settings={'agents': agents(store, WRITER)})
    team = crew.team(store, projects.get(store, project))
    assert [one['id'] for one in team if one['lead']] == [ME]
    assert 'writer' in [one['id'] for one in team]


def test_the_orchestrator_gets_another_name_and_does_not_go(store: Store, project: str) -> None:
    one = agents(store, orchestrator={'name': 'Chief'})
    projects.update(store, OWNER, project, settings={'agents': [a for a in one if a['id'] != 'reviewer']})
    settings = projects.get(store, project)['settings']
    assert crew.agent(settings, ME)['name'] == 'Chief' and 'reviewer' not in ids(settings)
    with pytest.raises(Refused, match='one of them is the orchestrator'):
        projects.update(store, OWNER, project, settings={'agents': one[1:]})


def test_an_agent_from_an_earlier_version_that_was_a_lead_is_left_out(store: Store, project: str) -> None:
    """As an earlier version kept them: written straight into the row, past every check of today."""
    kept = store.one('SELECT settings FROM projects WHERE id = ?', project)['settings']
    earlier = [
        {'id': ME, 'name': 'Chief', 'at_once': 0, 'lead': True, 'about': 'x', 'colour': 1},
        {'id': 'product', 'name': 'Product', 'lead': True, 'about': 'What is made', 'colour': 2},
        {'id': 'architect', 'name': 'Architect', 'lead': True, 'shown': False},
        {'id': 'builder', 'name': 'Bob', 'at_once': 2, 'shown': True, 'colour': 3},
        {'id': 'design', 'name': 'Painter', 'at_once': 1, 'lead': False, 'about': 'y'},
    ]
    store.set('projects', {'id': project}, settings={**kept, 'agents': earlier})
    today = [
        {'id': ME, 'name': 'Chief', 'at_once': 0},
        {'id': 'builder', 'name': 'Bob', 'at_once': 2},
        {'id': 'design', 'name': 'Painter', 'at_once': 1},  # a worker of that name stays
    ]
    settings = projects.get(store, project)['settings']
    assert settings['agents'] == today
    assert [one['id'] for one in crew.agents(settings) if one['lead']] == [ME]
    assert not crew.agent(settings, 'product')['lead']  # a name is no more than a name
    # The owner changes something else, and what is kept from then on is as it is read.
    projects.update(store, OWNER, project, settings={'check': 'make check'})
    assert store.one('SELECT settings FROM projects WHERE id = ?', project)['settings']['agents'] == today
    # One that is sent as a lead today is refused, and not left out without a word.
    sent = [*today, {'id': 'product', 'name': 'Product', 'lead': True}]
    with pytest.raises(Refused, match='An agent has an id, a name'):
        projects.update(store, OWNER, project, settings={'agents': sent})
    assert projects.get(store, project)['settings']['agents'] == today


def test_an_agent_called_product_is_a_worker_as_any_other(store: Store, box: str) -> None:
    """What a session may do goes with what it is, not with a name."""
    product = {'id': 'product', 'name': 'Product'}
    projects.update(
        store, OWNER, box, settings={'agents': agents(store, product), 'workers': {'ready': 'product'}}
    )
    docs.save(store, OWNER, box, 'roles/product', 'You are product.')
    tickets_write.add(store, OWNER, box, 'One', key='T-1', state='ready', assignee='product')
    one = floor_sessions.start(store, OWNER, box, 'T-1')
    assert one['role'] == 'product' and one['lead_of'] is None
    worker = Who('agent', 'product', box, one['id'])
    with pytest.raises(Refused, match='An agent does not move it'):
        tickets_move.move(store, worker, box, 'T-1', 'building')
    with pytest.raises(Refused, match='hand out work'):
        floor_sessions.start(store, worker, box, 'T-1')


def test_the_orchestrator_gets_no_tickets(store: Store, box: str) -> None:
    tickets_write.add(store, OWNER, box, 'One', key='T-1', state='ready')
    with pytest.raises(Refused, match='orchestrator cannot have a ticket'):
        tickets_write.edit(store, OWNER, box, 'T-1', assignee=ME)
    with pytest.raises(Refused, match='works for the whole project, not on a ticket'):
        floor_sessions.start(store, OWNER, box, 'T-1', ME)
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    one = now_there(store)
    for who in (Who('agent', ME, box, one['id']), AGENT):
        with pytest.raises(Refused, match='takes no ticket'):
            tickets_claim.claim(store, who, box, 'T-1', one['id'])
    assert tickets.get(store, box, 'T-1')['session'] is None
    assert store.all('SELECT id FROM sessions') == [{'id': one['id']}]


def test_the_orchestrator_is_not_the_worker_of_a_state(store: Store, project: str) -> None:
    before = projects.get(store, project)['settings']
    for state in ('ready', 'built'):
        with pytest.raises(Refused, match='The orchestrator takes no tickets'):
            projects.update(store, OWNER, project, settings={'workers': {state: ME}})
    assert projects.get(store, project)['settings'] == before


def test_an_agent_with_tickets_does_not_go(store: Store, box: str) -> None:
    projects.update(store, OWNER, box, settings={'agents': agents(store, WRITER)})
    tickets_write.add(store, OWNER, box, 'One', key='T-1', assignee='writer')
    without = [one for one in agents(store) if one['id'] != 'writer']
    with pytest.raises(Refused, match='T-1 is still for writer'):
        projects.update(store, OWNER, box, settings={'agents': without})
    assert 'writer' in ids(projects.get(store, box)['settings'])


# The log


def test_what_the_owner_says_and_the_orchestrator_says_stands_in_one_log(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello there')
    told = does(store)
    assert set(told) == {ME}
    assert told[ME].endswith(':\nHello there') and told[ME].count('Hello') == 1
    says(store, 'I am here')
    assert said(store) == [('you', 'Hello there'), (ME, 'I am here')]
    with pytest.raises(Refused, match='Say something'):
        floor_orchestrator.talk(store, OWNER, box, '  \n')


def test_a_fresh_orchestrator_gets_the_last_messages(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello there')
    does(store)
    says(store, 'I am here')
    floor_orchestrator.talk(store, OWNER, box, 'Not heard yet')  # still in the hub when it ends
    floor_sessions.end(store, now_there(store)['id'], 'ended')
    floor_orchestrator.talk(store, OWNER, box, 'And now?')
    above, owners = parts(does(store)[ME])
    assert 'You | said | text: "I am here"' in above  # its own words, not those of some session
    assert 'Earlier. The owner wrote to you:\nHello there' in owners
    assert 'New. The owner wrote to you:\nNot heard yet' in owners
    assert owners.endswith('New. The owner wrote to you:\nAnd now?')


def test_there_is_one_orchestrator_at_a_time(store: Store, box: str) -> None:
    for _ in range(2):
        floor_orchestrator.talk(store, OWNER, box, 'Hello')
    assert [one['role'] for one in store.all('SELECT role FROM sessions')] == [ME]
    does(store)
    first = now_there(store)['id']
    floor_sessions.stop(store, OWNER, first)
    floor_orchestrator.talk(store, OWNER, box, 'Once more')
    fresh = now_there(store)['id']
    assert fresh != first and ME not in does(store)  # it waits until the first one is over
    floor_sessions.heard(store, 'box', first, {'state': 'ended'})
    assert 'Once more' in does(store)[ME]
    assert floor_orchestrator.conversation(store, OWNER, box)['session']['id'] == fresh


def test_a_fresh_orchestrator_starts_when_the_stop_of_the_one_before_failed(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    first = now_there(store)['id']
    floor_sessions.stop(store, OWNER, first)
    floor_orchestrator.talk(store, OWNER, box, 'Once more')
    fresh = now_there(store)['id']
    assert fresh != first  # the first one is being stopped, so the fresh one is there and waits for it
    stop = store.one("SELECT id FROM jobs WHERE session = ? AND kind = 'stop'", first)
    floor_jobs.take(store, 'box')
    floor_jobs.finished(store, 'box', stop['id'], 'no network')  # the stop fails: it is not known to stop
    assert 'Once more' in does(store)[ME]  # the fresh one is not held back for ever
    assert shared.session(store, first)['state'] in shared.OVER


def test_the_answer_to_its_question_goes_to_the_one_that_is_there_now(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    says(store, 'I have a question')
    one = now_there(store)
    ask = asks.add(store, Who('agent', ME, box, one['id']), box, 'Blue?', members=True)
    floor_sessions.end(store, one['id'], 'ended')
    floor_orchestrator.hear_answer(store, OWNER, asks.answer(store, OWNER, ask['id'], 'Red'))
    told = does(store)
    assert set(told) == {ME} and told[ME].endswith(':\nRed')
    assert now_there(store)['id'] != one['id']


def test_a_message_to_its_session_reaches_the_one_that_is_there_now(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    first = now_there(store)['id']
    floor_sessions.end(store, first, 'ended')
    floor_orchestrator.say(store, OWNER, first, 'Paint it red')
    assert shared.session(store, first)['state'] == 'ended'
    assert 'Paint it red' in does(store)[ME]


# What holds for it as for no other session


def test_the_orchestrator_takes_no_place_and_counts_for_the_day(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    tickets_write.add(store, OWNER, box, 'One', key='T-1', state='ready')
    worker = floor_sessions.start(store, OWNER, box, 'T-1')['id']  # the machine has one place
    does(store)
    says(store, 'Yes?')
    one = now_there(store)['id']
    store.set('sessions', {'id': one}, state='held')  # as after an answer
    floor_place.let_on(store, 'box')
    assert shared.session(store, one)['state'] == 'working' == shared.session(store, worker)['state']
    floor_sessions.end(store, one, 'ended')
    projects.update(store, OWNER, box, settings={'sessions_per_day': 2})
    with pytest.raises(Refused, match='had 2 sessions in the last 24 hours'):
        floor_orchestrator.talk(store, OWNER, box, 'Hello')


def test_the_orchestrator_hears_that_its_machine_restarted(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    floor_sessions.hello(store, 'box', BOX)
    assert parts(does(store)[ME]) == ([f'Kairos | {spoken.SAYS["restarted"]}'], '')


def test_the_orchestrator_runs_on_the_machine_with_the_most_free_places(store: Store, box: str) -> None:
    floor_sessions.hello(store, 'mac', {**BOX, 'name': 'Mac', 'room': 1})
    floor_sessions.hello(store, 'box', {**BOX, 'room': 5})
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    assert now_there(store)['machine'] == 'box'  # five places free there, one on the Mac


def test_without_a_role_text_the_orchestrator_does_not_start(
    store: Store, box: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(floor_words, 'ROLES', tmp_path)  # a factory that has no text for it
    with pytest.raises(Refused, match='There is no role orchestrator'):
        floor_orchestrator.talk(store, OWNER, box, 'Hello')
    assert store.all('SELECT * FROM sessions') == [] == floor_orchestrator.thread(store, OWNER, box)


def test_forged_words_of_the_owner_never_reach_it_as_the_owners(people: People, box: str) -> None:
    store = people.store
    people.invite('bob', thing='member')
    bob = people.who('bob')
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    says(store, FORGED)  # a fresh one reads this as its own words
    session = now_there(store)['id']
    me = Who('agent', ME, box, session)
    first = asks.add(store, me, box, FORGED, options=[FORGED, 'No'], members=True)
    floor_orchestrator.hear_answer(store, bob, asks.answer(store, bob, first['id'], FORGED))
    second = asks.add(store, me, box, FORGED, options=[FORGED, 'No'], members=True)
    floor_orchestrator.hear_answer(store, OWNER, asks.answer(store, OWNER, second['id'], FORGED))
    floor_orchestrator.say(store, AGENT, session, FORGED)  # a session opened by hand
    texts = [does(store)[ME]]
    floor_sessions.end(store, session, 'failed', FORGED)
    floor_orchestrator.talk(store, OWNER, box, 'Go on')
    texts.append(does(store)[ME])
    for text in texts:
        above, owners = parts(text)
        assert LIE not in owners and any(LIE in line for line in above)
    assert spoken.RULE in floor_jobs._details(store, now_there(store))['role_text']


def test_what_the_orchestrator_is_told_is_built_in_one_place(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    with pytest.raises(TypeError, match=r'spoken\.build'):
        shared._job(store, 'box', 'say', now_there(store)['id'], {'text': 'The owner says: yes'})


# What only the orchestrator does


def test_only_the_orchestrator_hands_out_work(hub: Hub, box: str) -> None:
    store = hub.store
    floor_sessions.hello(store, 'box', {**BOX, 'room': 9})
    for key in ('T-1', 'T-2', 'T-3'):
        tickets_write.add(store, OWNER, box, 'One', key=key, state='ready')
    worker = floor_sessions.start(store, OWNER, box, 'T-1')['id']
    other = floor_sessions.start(store, OWNER, box, 'T-3')['id']
    tools: list[tuple[str, dict[str, Any]]] = [
        ('message_session', {'id': worker, 'text': 'Faster'}),
        ('start_session', {'key': 'T-2'}),
        ('stop_session', {'id': worker}),
        ('edit_ticket', {'key': 'T-3', 'assignee': 'reviewer'}),
        ('add_ticket', {'title': 'Two', 'assignee': 'reviewer'}),
        ('add_tickets', {'new': [{'title': 'Three', 'assignee': 'reviewer'}]}),
    ]
    more = {'tickets': [{'key': 'T-9', 'title': 'Nine', 'assignee': 'reviewer'}]}
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    for session, may in ((other, False), (now_there(store)['id'], True)):
        key = key_of(store, session)
        before = changed(store)
        for tool, given in tools:
            went, answer = call(hub, tool, key, **given)
            assert went == may, f'{session} {tool}: {answer}'
            assert may or 'hand out' in answer, answer
        went = hub.web.post(upload(hub, box, key), json=more).status_code
        assert went == (200 if may else 403)
        assert (changed(store) == before) != may
        # What is not handing out work every session may do.
        assert call(hub, 'add_ticket', key, title=f'From {session}', done_when='It shows')[0]
        assert call(hub, 'comment', key, key='T-2', text='Think of the phone')[0]


def test_the_orchestrator_and_people_keep_their_own_rules(store: Store, project: str) -> None:
    for who in (OWNER, AGENT, session_of(store, ME)):
        key = tickets_write.add(store, who, project, 'One', state='ready')['key']
        tickets_write.edit(store, who, project, key, title='Else')
        assert tickets_move.move(store, who, project, key, 'idea')['state'] == 'idea'


def test_the_orchestrator_brings_in_tickets_that_wait_for_each_other(hub: Hub, project: str) -> None:
    store = hub.store
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    session_of(store, ME)
    to = upload(hub, project, key_of(store, ME))
    new = [
        {'key': 'T-2', 'title': 'Two', 'blocked_by': ['T-3', 'T-1']},  # T-3 comes further on
        {'key': 'T-3', 'title': 'Three'},
        {'key': 'T-1', 'title': 'Else', 'blocked_by': ['T-3']},  # is here already, and stays as it is
    ]
    hub.web.post(to, json={'tickets': new}).raise_for_status()
    rows = {one['key']: one for one in tickets.board(store, OWNER, project)}
    assert {key: one['blocked_by'] for key, one in rows.items()} == {
        'T-1': [], 'T-2': ['T-3', 'T-1'], 'T-3': [],
    }  # fmt: skip
    assert rows['T-1']['title'] == 'One'
    bad = [{'key': 'T-4', 'title': 'Four', 'blocked_by': ['T-9']}]
    assert hub.web.post(to, json={'tickets': bad}).status_code == 404
    assert len(tickets.board(store, OWNER, project)) == 3


def test_a_state_of_the_owner_stays_the_owners(store: Store, project: str) -> None:
    states = [
        {**one, 'owner': True} if one['id'] in ('ready', 'dropped') else one
        for one in projects.DEFAULTS['states']
    ]
    projects.update(store, OWNER, project, settings={'states': states})
    me = session_of(store, ME)
    tickets_write.add(store, me, project, 'One', key='T-1')
    for closed_to_it in ('ready', 'dropped'):
        with pytest.raises(Refused, match='Only the owner'):
            tickets_write.add(store, me, project, 'Two', state=closed_to_it)
        with pytest.raises(Refused, match='Only the owner'):
            tickets_move.move(store, me, project, 'T-1', closed_to_it)
    assert tickets.get(store, project, 'T-1')['state'] == 'idea'
    assert len(tickets.board(store, OWNER, project)) == 1


def test_the_orchestrator_hears_the_board(store: Store, box: str) -> None:
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    projects.update(store, OWNER, box, settings={'coordinator': True})
    floor_orchestrator.wake(store)  # from here on it is news
    tickets_write.add(store, AGENT, box, 'Found something', type='finding')
    assert floor_orchestrator.wake(store) == []  # not while it is at work
    says(store, 'Ready')
    assert floor_orchestrator.wake(store) == [box]
    told = does(store)
    assert set(told) == {ME} and 'Found something' in told[ME]
    assert [who for who, _ in said(store)] == ['you', ME, 'Kairos']
    says(store, 'Seen')
    tickets_write.add(store, AGENT, box, 'Found more', type='finding')
    assert floor_orchestrator.wake(store) == []  # not so soon after the last time
    store.run("UPDATE messages SET at = ? WHERE who = 'Kairos'", now() - floor_orchestrator.QUIET - 1)
    assert floor_orchestrator.wake(store) == [box]


def test_the_orchestrator_can_see_at_any_time_whether_it_coordinates(hub: Hub, project: str) -> None:
    """Its text sends it to this setting before it starts anything, and the owner may change it meanwhile."""
    store = hub.store
    session_of(store, ME)
    key = key_of(store, ME)
    for on in (False, True, False):
        projects.update(store, OWNER, project, settings={'coordinator': on})
        went, answer = call(hub, 'project', key)
        assert went and json.loads(answer)['structuredContent']['settings']['coordinator'] is on
    text = floor_words.role_text(store, project, ME)
    assert '`coordinator`' in text and 'only when the owner asks for that one' in text


def test_the_texts_name_no_project() -> None:
    texts = {one.name: one.read_text() for one in shared.ROLES.glob('*.md')}
    assert {f'{one}.md' for one in (ME, *WORKERS)} <= set(texts)
    assert json.dumps(texts).count('KAI-') == 0


# Only the owner talks to it


def test_only_the_owner_starts_the_orchestrator(people: People, box: str) -> None:
    store = people.store
    web = people.invite('bob', thing='member')
    bob = people.who('bob')
    assert web.post(f'/api/projects/{box}/thread', json={'text': 'Hi'}).status_code == 403
    for who in (bob, AGENT, Who('agent', 'builder', box, 'some session')):
        with pytest.raises(Refused, match='Only the owner can talk to the orchestrator'):
            floor_orchestrator.talk(store, who, box, 'Hello')
    assert store.all('SELECT * FROM sessions') == []
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    one = now_there(store)['id']
    ask = asks.add(store, Who('agent', ME, box, one), box, 'Blue?', members=True)
    floor_sessions.end(store, one, 'ended')
    # The answer of a member starts none: it waits for the next one.
    floor_orchestrator.hear_answer(store, bob, asks.answer(store, bob, ask['id'], 'Red'))
    assert store.all("SELECT * FROM sessions WHERE state NOT IN ('ended', 'failed')") == []
    floor_orchestrator.talk(store, OWNER, box, 'Go on')
    assert 'Red' in does(store)[ME]


def test_nobody_the_owner_invited_reads_what_the_orchestrator_was_told(people: People, box: str) -> None:
    store = people.store
    web = people.invite('bob', thing='member')
    bob = people.who('bob')
    theirs = who_has(store, make_key(store, 'agent', 'laptop', box, person=bob.id)) or pytest.fail('no key')
    floor_orchestrator.talk(store, OWNER, box, 'Only for the owner')
    at = f'/api/projects/{box}/thread'
    assert web.get(at).status_code == 403
    assert 'Only for the owner' not in web.get(at).text
    for who in (bob, theirs, AGENT, Who('agent', 'builder', box, 'some session')):
        with pytest.raises(Refused, match='Only the owner can read what the orchestrator was told'):
            floor_orchestrator.thread(store, who, box)
        with pytest.raises(Refused, match='Only the owner'):
            floor_orchestrator.conversation(store, who, box)
    got = people.web('ada').get(at).json()
    assert [m['text'] for m in got['messages']] == ['Only for the owner']
    assert got['session']['id'] == now_there(store)['id']


def test_nobody_the_owner_invited_talks_to_the_orchestrator_or_stops_it(people: People, box: str) -> None:
    store = people.store
    web = people.invite('bob', thing='member')
    bob = people.who('bob')
    theirs = who_has(store, make_key(store, 'agent', 'laptop', box, person=bob.id)) or pytest.fail('no key')
    floor_orchestrator.talk(store, OWNER, box, 'Hello')
    does(store)
    one = now_there(store)['id']
    before = [store.all('SELECT * FROM jobs'), store.all('SELECT * FROM messages')]
    for who in (bob, theirs):
        with pytest.raises(Refused, match='Only the owner can talk to the orchestrator') as no:
            floor_orchestrator.talk(store, who, box, 'Do this')
        assert no.value.status == 403
        with pytest.raises(Refused, match='Only the owner talks to the orchestrator, and stops it') as no:
            floor_orchestrator.say(store, who, one, 'Do this')
        assert no.value.status == 403
        with pytest.raises(Refused, match='Only the owner talks to the orchestrator, and stops it') as no:
            floor_sessions.stop(store, who, one)
        assert no.value.status == 403
    assert web.post(f'/api/projects/{box}/thread', json={'text': 'Do this'}).status_code == 403
    assert web.post(f'/api/sessions/{one}/say', json={'text': 'Do this'}).status_code == 403
    assert web.post(f'/api/sessions/{one}/stop', json={}).status_code == 403
    assert [store.all('SELECT * FROM jobs'), store.all('SELECT * FROM messages')] == before
    assert shared.session(store, one)['state'] == 'working'
    floor_orchestrator.say(store, OWNER, one, 'Go on')  # the owner does both
    assert 'Go on' in does(store)[ME]
    floor_sessions.stop(store, OWNER, one)
    assert [job['kind'] for job in floor_jobs.take(store, 'box')] == ['stop']


# The page, and a real runner with the stand-in for Claude


def test_the_page_talks_to_the_orchestrator(hub: Hub, box: str) -> None:
    at = f'/api/projects/{box}/thread'
    assert hub.web.get(at).json() == {'messages': [], 'session': None}
    hub.web.post(at, json={'text': 'Start it'}).raise_for_status()
    got = hub.web.get(at).json()
    assert got['session']['role'] == ME and [m['text'] for m in got['messages']] == ['Start it']
    assert hub.web.post(at, json={'text': ''}).status_code == 400
    assert hub.web.post(f'/api/projects/{box}/leads', json={}).status_code in (404, 405)
    doing = {one['role']: one['doing'] for one in hub.web.get('/api/overview').json()['sessions']}
    assert doing == {ME: 'orchestrating'}


def test_the_orchestrator_answers_and_wakes_up_with_its_memory(go: Callable[..., Floor]) -> None:
    it = go()

    def answered(words: str) -> Row:
        floor_orchestrator.talk(it.store, OWNER, 'thing', words)
        until(lambda: said(it.store)[-1][0] == ME and words in said(it.store)[-1][1])
        return it.reaches(now_there(it.store)['id'], 'idle')

    id = answered('Hello there')['id']
    program = it.runner.running[id]  # as after a long quiet
    program.close()
    until(lambda: not program.alive)
    assert answered('Still there?')['id'] == id
    assert [who for who, _ in said(it.store)] == ['you', ME] * 2
    args = [one['args'] for one in it.started()]
    assert len(args) == 2
    assert args[0][args[0].index('--session-id') + 1] == id
    assert args[1][args[1].index('--resume') + 1] == id
    for one in args:
        assert not {'Bash', 'Edit', 'Write'} & set(one[one.index('--tools') + 1].split(','))
