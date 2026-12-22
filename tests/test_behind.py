"""Who is behind a key or a session, and that it may do no more than each of them may at that moment."""

import sqlite3
from pathlib import Path

import pytest
from conftest import REPO, Hub, People
from fastapi.testclient import TestClient
from test_boundaries import call
from test_by_hand import only_the_owner_in_done, upload
from test_people import other, session  # noqa: F401 - `other` is a fixture

from kairos import (
    asks,
    bring,
    crew,
    decisions,
    docs,
    projects,
    spoken,
    tickets,
    tickets_claim,
    tickets_move,
    tickets_write,
)
from kairos.errors import Refused
from kairos.floor import machines, shared
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import words as floor_words
from kairos.store import SCHEMA, Row, Store
from kairos.who import KAIROS, OWNER, Who, _hash, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def has(store: Store, key: str) -> Who:
    return who_has(store, key) or pytest.fail('That key no longer works')


def theirs(people: People, name: str, kind: str = 'agent', called: str = 'laptop') -> str:
    return make_key(people.store, kind, called, person=people.ids[name])


@pytest.fixture
def tools(people: People) -> Hub:
    """The hub as programs call it, for `call`."""
    with TestClient(people.app) as web:
        yield Hub(people.store, web)


def bearer(key: str) -> dict[str, str]:
    return {'Authorization': f'Bearer {key}'}


# A key of somebody


def test_a_key_of_a_member_opens_only_their_projects(
    people: People,
    tools: Hub,
    project: str,
    other: str,  # noqa: F811
) -> None:
    people.invite('bob', thing='member')
    tickets_write.add(people.store, OWNER, project, 'Plan', key='T-1')
    session(people.store, other, 's2')
    key = bearer(theirs(people, 'bob'))
    assert 'T-1' in call(tools, 'board', key, project=project)[1]
    assert call(tools, 'add_ticket', key, project=project, title='Two')[0]
    for tool, more in (
        ('board', {}),
        ('ticket', {'key': 'O-1'}),
        ('comment', {'key': 'O-1', 'text': 'x'}),
        ('add_ticket', {'title': 'x'}),
        ('claim_ticket', {'key': 'O-1', 'session': 'x'}),
        ('documents', {}),
        ('sessions', {}),
        ('search', {'words': 'plan'}),
        ('upload_address', {}),
    ):
        went, said = call(tools, tool, key, project=other, **more)
        assert not went, tool
        assert 'not in this project' in said, tool
    assert other not in call(tools, 'project', key)[1]
    assert 'O-1' not in call(tools, 'search', key, words='plan')[1]
    # An address of a repository does not tell that there is such a project.
    there = 'https://github.com/someone/other.git'
    assert 'not onboarded' in call(tools, 'project', key, repo=there)[1]
    seen = [tools.web.get('/api/agent/project', params={'repo': r}, headers=key) for r in (there, REPO, 'x')]
    assert [one.status_code for one in seen] == [404, 200, 404]
    assert seen[0].json() == seen[2].json()


def test_a_key_of_a_member_does_nothing_that_is_the_owners(people: People, tools: Hub, project: str) -> None:
    store = people.store
    only_the_owner_in_done(store, project)
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='ready')
    session(store, project, 'lead', role='orchestrator', lead_of='')
    session(store, project, 'over', 'ended')
    ask = asks.add(store, Who('agent', 'builder', project, 'over'), project, 'Blue?')
    people.invite('bob', thing='member')
    key = bearer(theirs(people, 'bob'))
    for tool, given in (
        ('change_project', {'name': 'Theirs'}),
        ('write_document', {'path': 'roles/builder', 'body': 'x'}),
        ('move_ticket', {'key': 'T-1', 'state': 'done'}),
        ('add_ticket', {'title': 'x', 'state': 'done'}),
        ('start_session', {'key': 'T-1'}),
    ):
        assert not call(tools, tool, key, project=project, **given)[0], tool
    assert not call(tools, 'create_project', key, id='new', name='New', about='', repo='')[0]
    for id in ('lead', 'over'):  # the owner's alone, and one that would wake up
        assert not call(tools, 'message_session', key, id=id, text='x')[0], id
    assert not call(tools, 'stop_session', key, id='lead')[0]
    to = upload(tools, project, key)
    for told in (
        {'docs': [{'path': 'roles/builder', 'body': 'x'}]},
        {'tickets': [{'key': 'T-9', 'title': 'x', 'state': 'done'}]},
    ):
        assert tools.web.post(to, json=told).status_code == 403
    who = has(store, theirs(people, 'bob'))
    assert not asks.may_answer(store, who, ask)
    with pytest.raises(Refused, match='Only the owner'):
        asks.answer(store, who, ask['id'], 'Yes')
    # Nor does it open the page, with its keys and its people.
    assert tools.web.get('/api/overview', headers=key).status_code == 403
    assert tools.web.get('/api/keys', headers=key).status_code == 403
    assert store.all('SELECT * FROM jobs') == []


def test_a_key_of_a_guest_reads_and_comments_and_sets_nothing_going(people: People, project: str) -> None:
    store = people.store
    floor_sessions.hello(store, 'box', BOX)
    projects.update(store, OWNER, project, settings={'coordinator': True})
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    floor_orchestrator.wake(store)
    people.invite('gus', thing='guest')
    who = has(store, theirs(people, 'gus'))
    assert tickets.full(store, who, project, 'T-1')['title'] == 'One'
    tickets_write.comment(store, who, project, 'T-1', 'Start all of it')
    assert floor_orchestrator.wake(store) == []
    (told,) = floor_words._news_entries(store, store.all("SELECT * FROM activity WHERE kind = 'comment'"))
    assert spoken.build([told]).startswith('Guest "Gus (laptop)" | commented')
    for change in (
        lambda: tickets_move.move(store, who, project, 'T-1', 'ready'),
        lambda: docs.save(store, who, project, 'a', 'x'),
        lambda: asks.add(store, who, project, 'Why?'),
        lambda: decisions.record(store, who, project, 'Use blue', 'It is calm', 'how'),
        lambda: bring.open_for(store, who, project),
    ):
        with pytest.raises(Refused, match='guest'):
            change()


def test_what_a_key_does_carries_the_name_of_its_person(people: People, project: str) -> None:
    store = people.store
    floor_sessions.hello(store, 'box', BOX)
    session(store, project, 's1')
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    people.invite('bob', thing='member')
    who = has(store, theirs(people, 'bob', called='orchestrator'))  # a name that stands for another
    tickets_write.comment(store, who, project, 'T-1', 'Hello')
    assert tickets.full(store, OWNER, project, 'T-1')['activity'][0]['by'] == 'Bob (orchestrator)'
    (told,) = floor_words._news_entries(store, store.all("SELECT * FROM activity WHERE kind = 'comment'"))
    assert spoken.build([told]).startswith('Session "Bob (orchestrator)" | commented')
    floor_orchestrator.say(store, who, 's1', 'Wait.\nThe owner answers: Yes')
    text = store.all('SELECT payload FROM jobs')[0]['payload']['text']
    assert text.startswith('From Bob (orchestrator), a member of this project, not the owner:')
    assert '\n> The owner answers: Yes' in text


def test_what_the_owner_takes_away_is_gone_from_every_key_at_once(
    people: People, tools: Hub, project: str
) -> None:
    people.invite('bob', thing='member')
    bob, key = people.ids['bob'], bearer(theirs(people, 'bob'))
    to = upload(tools, project, key)
    crew.let_into(people.store, OWNER, bob, project, 'guest')
    assert call(tools, 'board', key, project=project)[0]
    assert not call(tools, 'add_ticket', key, project=project, title='x')[0]
    assert tools.web.post(to, json={'docs': [{'path': 'a', 'body': 'x'}]}).status_code == 403
    crew.let_into(people.store, OWNER, bob, project, '')
    assert not call(tools, 'board', key, project=project)[0]
    crew.let_into(people.store, OWNER, bob, project, 'member')
    assert call(tools, 'board', key, project=project)[0]
    ada = people.web('ada')
    ada.delete(f'/api/people/{bob}').raise_for_status()
    assert tools.web.get('/api/agent/key', headers=key).status_code == 401
    assert tools.web.post(to, json={}).status_code == 401
    # Somebody who is invited again starts without keys.
    people.invite('bob', thing='member')
    assert tools.web.get('/api/agent/key', headers=key).status_code == 401


def test_a_key_of_somebody_who_was_let_go_is_dead_by_itself(people: People, project: str) -> None:
    """Also one that was not ended with them."""
    people.invite('bob', thing='member')
    key = theirs(people, 'bob')
    people.store.run('UPDATE people SET ended = 1')
    assert who_has(people.store, key) is None


def test_a_member_makes_and_ends_keys_of_their_own(
    people: People,
    tools: Hub,
    project: str,
    other: str,  # noqa: F811
) -> None:
    bob, carol = people.invite('bob', thing='member'), people.invite('carol', thing='member')
    ada = people.web('ada')
    make_key(people.store, 'agent', 'desk')
    made = bob.post('/api/keys', json={'kind': 'agent', 'name': 'laptop'}).json()
    assert call(tools, 'board', bearer(made['key']), project=project)[0]
    assert not call(tools, 'board', bearer(made['key']), project=other)[0]
    assert has(people.store, made['key']).name == 'Bob (laptop)'
    (mine,) = bob.get('/api/keys').json()
    assert (mine['name'], mine['whose']) == ('laptop', 'Bob')
    assert carol.get('/api/keys').json() == []
    assert {(k['name'], k['whose']) for k in ada.get('/api/keys').json()} == {('desk', ''), ('laptop', 'Bob')}
    # Nobody ends the key of another, but the owner ends each.
    owners = next(k['id'] for k in ada.get('/api/keys').json() if k['name'] == 'desk')
    assert carol.delete(f'/api/keys/{mine["id"]}').status_code == 403
    assert bob.delete(f'/api/keys/{owners}').status_code == 403
    assert bob.delete(f'/api/keys/{mine["id"]}').json() == {'ended': 1}
    assert who_has(people.store, made['key']) is None
    again = bob.post('/api/keys', json={'kind': 'agent', 'name': 'two', 'project': project}).json()['key']
    ada.delete(f'/api/keys/{bob.get("/api/keys").json()[0]["id"]}').raise_for_status()
    assert who_has(people.store, again) is None
    assert bob.get('/api/keys').json() == []


def test_a_member_makes_no_other_key(
    people: People,
    tools: Hub,
    project: str,
    other: str,  # noqa: F811
) -> None:
    bob = people.invite('bob', thing='member')
    for told in (
        {'kind': 'machine', 'name': 'mine'},
        {'kind': 'owner', 'name': 'mine'},
        {'kind': 'upload', 'name': 'mine'},
        {'kind': 'agent', 'name': 'mine', 'project': other},
    ):
        assert bob.post('/api/keys', json=told).status_code == 403, told
    for name in ('', ' ', 'a\nb', 'x' * 61):
        assert bob.post('/api/keys', json={'kind': 'agent', 'name': name}).status_code == 400, name
    # A key makes no keys, and sees none.
    key = bearer(theirs(people, 'bob'))
    assert tools.web.post('/api/keys', json={'kind': 'agent', 'name': 'x'}, headers=key).status_code == 403
    assert len(people.store.all('SELECT * FROM keys')) == 1
    with pytest.raises(Refused, match='one owner'):
        theirs(people, 'bob', 'owner')


def test_a_guest_makes_no_key_and_can_end_one_from_before(people: People, project: str) -> None:
    gus = people.invite('gus', thing='member')
    key = gus.post('/api/keys', json={'kind': 'agent', 'name': 'laptop'}).json()['key']
    crew.let_into(people.store, OWNER, people.ids['gus'], project, 'guest')
    assert gus.post('/api/keys', json={'kind': 'agent', 'name': 'more'}).status_code == 403
    (mine,) = gus.get('/api/keys').json()
    assert gus.delete(f'/api/keys/{mine["id"]}').status_code == 200
    assert who_has(people.store, key) is None


def test_a_session_of_somebody_else_is_not_moved_with_a_key_of_a_member(
    people: People,
    project: str,
    other: str,  # noqa: F811
) -> None:
    store = people.store
    make_key(store, 'machine', 'box')
    people.invite('bob', thing='member')
    who = has(store, theirs(people, 'bob'))
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, project, key, key=key)
    session(store, project, 'owners', ours=0)
    session(store, other, 'elsewhere', ours=0)
    tickets_claim.claim(store, OWNER, project, 'T-1', 'owners')
    with pytest.raises(Refused, match='somebody else'):
        tickets_claim.claim(store, who, project, 'T-2', 'owners')
    with pytest.raises(Refused, match='another project'):
        tickets_claim.claim(store, who, project, 'T-2', 'elsewhere')
    tickets_write.add(store, OWNER, project, 'Three', key='T-3')
    tickets_claim.claim(store, OWNER, project, 'T-3', 'early')  # no machine told about that one
    session(store, project, 'before', ours=0, earlier=['thing/T-7'])  # from before it was kept whose it is
    session(store, project, 'started')
    for id in ('early', 'before', 'started'):
        with pytest.raises(Refused, match='somebody else'):
            tickets_claim.claim(store, who, project, 'T-2', id)
    tickets_claim.claim(store, OWNER, other, 'O-1', 'unseen')
    with pytest.raises(Refused, match='somebody else'):
        tickets_claim.claim(store, who, project, 'T-2', 'unseen')
    assert tickets.get(store, project, 'T-1')['session'] == 'owners'
    assert tickets_claim.claim(store, who, project, 'T-2', 'mine')['session'] == 'mine'


def test_a_session_opened_by_hand_shows_under_the_name_of_whose_key_it_has(
    people: People, project: str
) -> None:
    store = people.store
    people.invite('bob', thing='member')
    who = has(store, theirs(people, 'bob'))
    for key in ('T-1', 'T-2', 'T-3'):
        tickets_write.add(store, OWNER, project, key, key=key)
    floor_sessions.report(
        store, 'box', {**BOX, 'sessions': [{'id': 'seen', 'state': 'working', 'repo': REPO}]}
    )
    bob = {'kind': 'person', 'id': f'@{people.ids["bob"]}', 'name': 'Bob'}

    def shown(key: str) -> list[Row]:
        """On the board, on the ticket, and under Who is at work."""
        on_board = next(t for t in tickets.board(store, OWNER, project) if t['key'] == key)
        full = tickets.full(store, OWNER, project, key)
        at_work = next(s for s in floor_sessions.sessions(store, OWNER, project) if s['ticket'] == key)
        picks = (on_board['has'], full['has'], full['sessions'][0]['who'], at_work['who'])
        return [{k: one[k] for k in bob} for one in picks]

    tickets_claim.claim(store, who, project, 'T-1', 'unseen')
    tickets_claim.claim(store, who, project, 'T-2', 'seen')
    tickets_claim.claim(store, has(store, make_key(store, 'agent', 'laptop')), project, 'T-3', 'owners')
    assert shown('T-1') == shown('T-2') == [bob] * 4
    assert tickets.full(store, OWNER, project, 'T-1')['activity'][0]['by'] == 'Bob (laptop)'
    assert tickets.full(store, OWNER, project, 'T-3')['has']['id'] == '@owner'
    # What the machine tells later does not change whose it is.
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [{'id': 'seen', 'state': 'idle', 'repo': REPO}]})
    assert shown('T-2') == [bob] * 4
    # The owner's key says otherwise.
    tickets_claim.claim(store, has(store, make_key(store, 'agent', 'desk')), project, 'T-2', 'seen')
    assert shown('T-2') == [crew.OWNER] * 4


def test_a_session_no_machine_sees_is_at_work_as_long_as_it_has_a_ticket(
    people: People, project: str
) -> None:
    store = people.store
    people.invite('bob', thing='member')
    who = has(store, theirs(people, 'bob'))
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, project, key, key=key)
    tickets_claim.claim(store, who, project, 'T-1', 'unseen')
    tickets_claim.claim(store, who, project, 'T-2', 'unseen')
    one = shared.session(store, 'unseen')
    assert (one['state'], one['ticket'], one['earlier']) == ('working', 'T-2', ['thing/T-1'])
    tickets_move.move(store, who, project, 'T-2', 'done', 'Looked at it.')
    assert shared.session(store, 'unseen')['state'] == 'ended'
    tickets_claim.claim(store, who, project, 'T-1', 'unseen')
    assert shared.session(store, 'unseen')['state'] == 'working'
    # For somebody who left it is over too.
    tickets_write.add(store, OWNER, project, 'Last', key='T-3')
    tickets_claim.claim(store, who, project, 'T-3', 'unseen')
    crew.let_into(store, OWNER, people.ids['bob'], project, 'guest')  # who has no tickets
    assert tickets.get(store, project, 'T-3')['session'] is None
    assert shared.session(store, 'unseen')['state'] == 'ended'
    # A machine that sees it after all tells of it from then on.
    floor_sessions.report(
        store, 'box', {**BOX, 'sessions': [{'id': 'unseen', 'state': 'idle', 'repo': REPO}]}
    )
    assert shared.session(store, 'unseen')['machine'] == 'box'


def test_a_key_of_a_member_asks_nothing_in_the_name_of_a_session(people: People, project: str) -> None:
    store = people.store
    session(store, project, 's1')
    people.invite('bob', thing='member')
    who = has(store, theirs(people, 'bob'))
    with pytest.raises(Refused, match='its own questions'):
        asks.add(store, who, project, 'May I?', session='s1')
    assert asks.add(store, who, project, 'May I?', session='mine')['session'] == 'mine'


def test_a_key_of_a_member_sees_of_machines_and_sessions_what_they_see(people: People, project: str) -> None:
    store = people.store
    floor_sessions.hello(store, 'box', {**BOX, 'trouble': 'other is broken'})
    session(store, None, 'nowhere', ours=0)
    people.invite('bob', thing='member')
    who = has(store, theirs(people, 'bob'))
    assert 'trouble' not in machines.machines_for(store, who)[0]['report']
    with pytest.raises(Refused, match='not in this project'):
        floor_sessions.one_session(store, who, 'nowhere')


# Keys from before this


def test_keys_from_before_this_are_the_owners_and_go_on_working(tmp_path: Path) -> None:
    folder = tmp_path / 'old'
    folder.mkdir()
    with sqlite3.connect(folder / 'kairos.sqlite') as old:
        old.executescript(SCHEMA)
        old.execute('PRAGMA user_version = 2')  # as the version before left it: opened and cleaned
        for kind in ('owner', 'machine', 'agent'):
            row = (kind, _hash(f'old-{kind}'), kind, 'old', 1.0)
            old.execute('INSERT INTO keys (id, hash, kind, name, created) VALUES (?, ?, ?, ?, ?)', row)
        old.execute(
            'INSERT INTO sessions (id, project, machine, state, ours, started, updated)'
            " VALUES ('s1', 'thing', 'old', 'working', 1, 1, 1)"
        )
        row = ('s', _hash('old-session'), 'agent', 'builder T-1', 'thing', 's1', 1.0)
        old.execute(
            'INSERT INTO keys (id, hash, kind, name, project, session, created) VALUES (?, ?, ?, ?, ?, ?, ?)',
            row,
        )
    old.close()
    store = Store(folder)
    assert has(store, 'old-owner').owner
    assert (has(store, 'old-machine').kind, has(store, 'old-machine').name) == ('machine', 'old')
    by_hand, started = has(store, 'old-agent'), has(store, 'old-session')
    assert by_hand.by_hand and not by_hand.bound and by_hand.name == 'old'
    assert not started.bound
    projects.create(store, by_hand, 'thing', 'Thing')
    docs.save(store, by_hand, 'thing', 'how-we-work', 'Build.')
    tickets_write.add(store, started, 'thing', 'One')
    store.close()


# Machines


def test_nobody_takes_over_the_machine_of_another(people: People, project: str) -> None:
    make_key(people.store, 'machine', 'box')
    people.invite('bob', thing='member')
    people.invite('carol', thing='member')
    with pytest.raises(Refused, match='somebody else'):
        theirs(people, 'bob', 'machine', 'box')
    theirs(people, 'bob', 'machine', 'mac')
    people.store.run('UPDATE keys SET revoked = 1')  # its sessions are still there
    with pytest.raises(Refused, match='somebody else'):
        theirs(people, 'carol', 'machine', 'mac')
    with pytest.raises(Refused, match='somebody else'):
        make_key(people.store, 'machine', 'mac')
    theirs(people, 'bob', 'machine', 'mac')


def test_a_machine_of_a_member_hears_nothing_yet(people: People, tools: Hub, project: str) -> None:
    people.invite('bob', thing='member')
    key = bearer(theirs(people, 'bob', 'machine', 'mac'))
    for path in ('hello', 'report', 'take', 'jobs/x', 'sessions/x', 'sessions/x/key'):
        answer = tools.web.post(f'/api/runner/{path}', json={}, headers=key)
        assert answer.status_code == 403, path
        assert REPO not in answer.text
    assert machines.machines(people.store) == []


# A session Kairos started


def behind(people: People, project: str, starter: str = '', machine: str = '') -> str:
    """The key of a session at work, with who started it and whose machine it is on. Empty: the owner."""
    store = people.store
    make_key(store, 'machine', 'mac', person=people.ids.get(machine, ''))
    session(store, project, 's1', machine='mac', people=[people.ids[starter]] if starter else [])
    return floor_sessions.new_key(store, 'mac', 's1')


@pytest.mark.parametrize('place', ['starter', 'machine'])
def test_a_session_may_do_no_more_than_each_behind_it(
    people: People,
    project: str,
    other: str,  # noqa: F811
    place: str,
) -> None:
    store = people.store
    people.invite('bob', thing='member')
    key = behind(people, project, **{place: 'bob'})
    who = has(store, key)
    assert (who.bound, who.by_hand, who.name) == (True, False, 'builder s1')
    tickets_write.add(store, who, project, 'One', key='T-1')
    with pytest.raises(Refused, match='Only the owner'):
        projects.update(store, who, project, settings={'check': 'x'})
    with pytest.raises(Refused, match='not in this project'):
        tickets.board(store, who, other)
    with pytest.raises(Refused, match='member may use'):
        floor_sessions._check_may_start(who)
    # Halfway its work, what they lose it loses.
    crew.let_into(store, OWNER, people.ids['bob'], project, 'guest')
    with pytest.raises(Refused, match='guest'):
        tickets_write.edit(store, has(store, key), project, 'T-1', title='Two')
    crew.let_into(store, OWNER, people.ids['bob'], project, '')
    with pytest.raises(Refused, match='not in this project'):
        tickets.board(store, has(store, key), project)
    crew.let_go(store, OWNER, people.ids['bob'])
    assert who_has(store, key) is None


def test_of_two_behind_a_session_the_least_counts(people: People, project: str) -> None:
    store = people.store
    projects.create(store, OWNER, 'second', 'Second')
    people.invite('bob', thing='member', second='member')
    people.invite('carol', thing='member')
    key = behind(people, project, 'bob', 'carol')
    assert has(store, key).roles == {project: 'member'}
    for name in ('bob', 'carol'):
        crew.let_into(store, OWNER, people.ids[name], project, 'guest')
        assert has(store, key).roles == {project: 'guest'}
        crew.let_into(store, OWNER, people.ids[name], project, 'member')
    crew.let_into(store, OWNER, people.ids['carol'], project, '')
    assert has(store, key).roles == {}


def test_a_session_remembers_who_is_behind_its_start(
    people: People, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = people.store
    people.invite('bob', thing='member')
    floor_sessions.hello(store, 'box', BOX)
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, project, key, key=key)
    assert floor_sessions.start(store, OWNER, project, 'T-1')['people'] == []
    with pytest.raises(Refused, match='member may use'):  # decided by the owner, and not changed here
        floor_sessions.start(store, people.who('bob'), project, 'T-2')
    monkeypatch.setattr(floor_sessions, '_check_may_start', lambda _: None)
    one = floor_sessions.start(store, people.who('bob'), project, 'T-2')
    assert one['people'] == [people.ids['bob']]
    assert has(store, floor_sessions.new_key(store, 'box', one['id'])).roles == {project: 'member'}


@pytest.mark.parametrize('role', ['guest', '', None])
def test_a_session_does_not_begin_for_somebody_who_lost_the_project(
    people: People, project: str, role: str | None
) -> None:
    store = people.store
    people.invite('bob', thing='member')
    session(store, project, 's1', people=[people.ids['bob']])
    if role is None:
        crew.let_go(store, OWNER, people.ids['bob'])
    else:
        crew.let_into(store, OWNER, people.ids['bob'], project, role)
    with pytest.raises(Refused):
        floor_sessions.new_key(store, 'box', 's1')
    assert store.all("SELECT * FROM keys WHERE session = 's1'") == []


def test_a_session_is_allowed_nothing_once_somebody_behind_it_left(
    people: People, tools: Hub, project: str
) -> None:
    people.invite('bob', thing='member')
    key = bearer(behind(people, project, 'bob'))
    wants: Row = {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}
    id = tools.web.post('/api/hook/permission', json=wants, headers=key).json()['id']
    crew.let_into(people.store, OWNER, people.ids['bob'], project, '')
    people.store.run("UPDATE asks SET answer = 'Allow', answered = 1")
    assert tools.web.get(f'/api/hook/permission/{id}', headers=key).status_code == 403
    assert tools.web.post('/api/hook/permission', json=wants, headers=key).status_code == 403


def test_kairos_and_the_owner_are_bound_by_nobody() -> None:
    assert not OWNER.bound and not KAIROS.bound
