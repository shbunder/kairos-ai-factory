"""A question to the owner may show pictures, and one about a look must (KAI-373). It is answered with *Looks
good*, or with words on what has to change. The cards come up in one order, and an answer that no session
waits for can be put away (KAI-347). What the page does with them is in test_question_page.py."""

from typing import Any

import pytest
from conftest import Hub, People, opts
from test_boundaries import BOX, as_session, call, work
from test_cloud_first import _ticket, _where, floor  # noqa: F401 (floor is a fixture)

from kairos import asks, bring, decisions, pictures, projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import cards
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who, make_key

AGENT = Who('agent', 'a session')
ONE, TWO = 'a' * 40, 'b' * 40  # two commits
QUESTION = 'Is this how the new card should look?'


def shot(store: Store, project: str, size: int = 10, **more: Any) -> Row:
    id = bring.picture(store, AGENT, project, 'a.png', 'image/png', b'x' * size)
    return {'file': id, 'name': 'New', 'words': 'The card with its two answers.', **more}


def branch_at(store: Store, project: str, commit: str, key: str = 'T-1') -> None:
    store.put(
        'branches', ('project', 'machine', 'name'), project=project, machine='box', name=f'story/{key}',
        data={'commit': commit, 'at': 1}, seen=now(),
    )  # fmt: skip


def builder(store: Store, project: str, key: str = 'T-1') -> Who:
    one = work(store, project, key)
    store.set('tickets', {'project': project, 'key': key}, branch=f'story/{key}')
    return as_session(one)


def look(store: Store, who: Who, project: str, shown: list[Row], **more: Any) -> Row:
    return asks.ask(
        store, who, project, QUESTION, 'I would.', None, look=True, shown=shown, **{'commit': ONE, **more}
    )


# The pictures


def test_a_question_about_a_look_without_a_picture_is_refused(store: Store, project: str) -> None:
    who = builder(store, project)
    with pytest.raises(Refused, match='at least one picture'):
        look(store, who, project, [])
    asked = look(store, who, project, [shot(store, project)])
    assert asked['options'] == ['Looks good', 'Change something'] and len(asked['explains']) == 2
    assert [one['name'] for one in asked['pictures']] == ['New']
    with pytest.raises(Refused, match='its own answers'):
        asks.ask(store, who, project, QUESTION, '', ['Yes', 'No'], look=True, shown=[shot(store, project)])


@pytest.mark.parametrize(
    ('wrong', 'why'),
    [
        ({'size': pictures.LARGEST + 1}, '1 MB is the most'),
        ({'words': ' '}, 'no `words`'),
        ({'words': 'x' * 201}, 'no `words`'),
        ({'name': ''}, '`name`'),
        ({'name': 'x' * 41}, '`name`'),
        ({'file': 'nothing'}, 'not in this project'),
    ],
)
def test_a_picture_that_does_not_fit_is_refused(
    store: Store, project: str, wrong: dict[str, Any], why: str
) -> None:
    who = builder(store, project)
    with pytest.raises(Refused, match=why):
        look(store, who, project, [shot(store, project, **wrong)])
    assert store.all('SELECT id FROM asks') == []


def test_the_largest_picture_and_four_of_them_pass_and_a_fifth_does_not(store: Store, project: str) -> None:
    who = builder(store, project)
    four = [shot(store, project, pictures.LARGEST), *(shot(store, project) for _ in range(3))]
    assert len(look(store, who, project, four)['pictures']) == 4
    with pytest.raises(Refused, match='at most 4 pictures'):
        look(store, who, project, [*four, shot(store, project)])


def test_a_picture_of_another_project_is_refused(store: Store, project: str) -> None:
    who, other = builder(store, project), projects.create(store, OWNER, 'other', 'Other')['id']
    with pytest.raises(Refused, match='not in this project'):
        look(store, who, project, [shot(store, other)])


def test_the_pictures_are_called_old_once_the_branch_has_a_new_commit(store: Store, project: str) -> None:
    who = builder(store, project)
    branch_at(store, project, ONE)
    with pytest.raises(Refused, match='which commit'):
        look(store, who, project, [shot(store, project)], commit='')
    look(store, who, project, [shot(store, project)], commit=ONE[:7], seen=ONE)
    assert [one['pictures_old'] for one in cards.waiting(store, OWNER)] == [False]
    branch_at(store, project, TWO)
    assert [one['pictures_old'] for one in cards.waiting(store, OWNER)] == [True]


def test_a_push_the_machines_have_not_named_yet_does_not_make_new_pictures_old(
    store: Store, project: str
) -> None:
    who = builder(store, project)
    branch_at(store, project, ONE)
    asked = look(store, who, project, [shot(store, project)], commit=TWO, seen=ONE)
    assert [one['pictures_old'] for one in cards.waiting(store, OWNER)] == [False]
    store.set('asks', {'id': asked['id']}, at=now() - cards.SETTLES - 1)  # they had the time to name it
    assert [one['pictures_old'] for one in cards.waiting(store, OWNER)] == [True]


def test_pictures_that_cannot_be_compared_are_neither_new_nor_old(store: Store, project: str) -> None:
    who = builder(store, project)
    asked = look(store, who, project, [shot(store, project)])
    assert [one['pictures_old'] for one in cards.waiting(store, OWNER)] == [None]  # no machine names it
    branch_at(store, project, ONE)
    assert [one['pictures_old'] for one in cards.waiting(store, OWNER)] == [False]
    store.set('asks', {'id': asked['id']}, ticket=None)
    assert [one['pictures_old'] for one in cards.waiting(store, OWNER)] == [None]


def test_pictures_go_thirty_days_after_the_ticket_closed(store: Store, project: str) -> None:
    who = builder(store, project)
    asked = look(store, who, project, [shot(store, project)])
    (file,) = [store.files / one['file'] for one in asked['pictures']]
    store.run(
        "INSERT INTO activity (project, ticket, kind, text, by, at) VALUES (?, 'T-1', 'move', '', '', 1)",
        project,
    )
    pictures.tidy(store)
    assert file.is_file()  # moved long ago, and still open
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    pictures.tidy(store)
    assert file.is_file()  # closed just now
    store.run('UPDATE activity SET at = ?', now() - pictures.KEPT - 1)
    pictures.tidy(store)
    assert not file.exists() and asks.get(store, asked['id'])['pictures'] == []
    assert store.all('SELECT id FROM files') == []


def test_a_picture_that_something_else_shows_stays(store: Store, project: str) -> None:
    lead = Who('agent', 'lead', project)
    shared, alone = shot(store, project), shot(store, project)
    old = asks.ask(store, lead, project, QUESTION, '', None, look=True, shown=[shared, alone])
    asks.ask(store, lead, project, QUESTION, '', None, look=True, shown=[shared])
    asks.answer(store, OWNER, old['id'], 'Looks good')
    store.run('UPDATE asks SET answered = ? WHERE id = ?', now() - pictures.KEPT - 1, old['id'])
    pictures.tidy(store)  # with no ticket, thirty days after the answer
    assert [row['id'] for row in store.all('SELECT id FROM files')] == [shared['file']]


def test_a_session_asks_about_a_look_with_the_pictures_it_put_in(hub: Hub, project: str) -> None:
    store = hub.store
    one = work(store, project, 'T-1')
    store.set('tickets', {'project': project, 'key': 'T-1'}, branch='story/T-1')
    key = {'Authorization': f'Bearer {_key(store, one)}'}
    went, said = call(hub, 'upload_address', key)
    assert went, said
    to = next(word for word in said.replace('"', ' ').replace('\\', ' ').split() if '/bring/' in word)
    send = {'file': ('new.png', b'picture', 'image/png')}
    id = hub.web.post(f'{to}/picture', files=send).json()['id']
    told = {'question': QUESTION, 'look': True, 'commit': ONE}
    went, said = call(hub, 'ask_owner', key, **told)
    assert not went and 'at least one picture' in said
    shown = [{'file': id, 'name': 'New', 'words': 'The new card.'}]
    went, said = call(hub, 'ask_owner', key, pictures=shown, **told)
    assert went, said
    (card,) = hub.web.get('/api/overview').json()['asks']
    assert (card['look'], card['ticket'], card['holds'], card['pictures']) == (1, 'T-1', 1, shown)
    assert hub.web.get(f'/api/files/{id}').content == b'picture'


def _key(store: Store, one: Row) -> str:
    return make_key(store, 'agent', one['name'], one['project'], one['id'])


# Its answers


def test_a_look_goes_back_with_the_words_of_what_has_to_change(hub: Hub, project: str) -> None:
    store = hub.store
    who = builder(store, project)
    asked = look(store, who, project, [shot(store, project)])
    at = f'/api/asks/{asked["id"]}'
    for text in ('Change something', 'Change something:  ', 'Make it blue', 'Change something: not now'):
        assert hub.web.post(at, json={'answer': text}).status_code == 400, text
    assert asks.get(store, asked['id'])['answered'] is None
    answered = hub.web.post(at, json={'answer': 'Change something: The title is too small'})
    assert answered.status_code == 200, answered.text
    told = [row['text'] for row in floor_sessions.log(store, OWNER, who.session)]
    assert any('The owner answers: Change something: The title is too small' in text for text in told)


def test_a_look_that_is_good_needs_no_words(store: Store, project: str) -> None:
    asked = look(store, builder(store, project), project, [shot(store, project)])
    assert asks.answer(store, OWNER, asked['id'], 'looks good')['answer'] == 'Looks good'


# The order


def test_permissions_come_first_then_what_holds_up_most_then_the_oldest_and_news_last(
    store: Store, project: str
) -> None:
    for key, waits_for in (('A-1', []), ('B-1', []), ('B-2', ['B-1']), ('B-3', ['B-2']), ('C-1', ['B-1'])):
        tickets_write.add(store, OWNER, project, f'Work {key}', key=key, blocked_by=waits_for)
    tickets_move.move(store, OWNER, project, 'C-1', 'done')  # closed: it waits for nothing
    lead = Who('agent', 'lead', project)
    asks.add(store, KAIROS, project, 'The day is full.', options=['Seen'])
    asks.add(store, lead, project, 'Old?', ticket='A-1')
    asks.add(store, lead, project, 'Older, about no ticket?')
    asks.add(store, lead, project, 'Holds up three?', ticket='B-1')
    asks.add(store, lead, project, 'New?', ticket='A-1')
    asks.add(store, lead, project, 'May it?', options=['Allow', 'Deny'], kind='permission')
    for at, row in enumerate(store.all('SELECT id FROM asks ORDER BY rowid')):
        store.set('asks', {'id': row['id']}, at=float(at))
    found = [(one['question'], one['holds'], one['news']) for one in cards.waiting(store, OWNER)]
    assert found == [
        ('May it?', 0, False), ('Holds up three?', 3, False), ('Old?', 1, False), ('New?', 1, False),
        ('Older, about no ticket?', 0, False), ('The day is full.', 0, True),
    ]  # fmt: skip


# A ticket the owner will look at


def test_a_ticket_that_needs_the_owners_look_is_not_started_in_the_cloud_and_says_why(
    store: Store,
    floor: str,  # noqa: F811
) -> None:
    _ticket(store, floor, 'T-1')
    assert _where(store, floor, 'T-1')[1] == 'claude-cloud'
    tickets_write.edit(store, OWNER, floor, 'T-1', look=True)
    machine, agent, reason, sentence = _where(store, floor, 'T-1')
    assert machine and agent == 'claude-code' and reason is None
    assert "the owner will have to look at it, and a session in Claude's cloud cannot ask" in sentence


def test_nor_where_its_worker_runs_only_in_the_cloud(
    store: Store,
    floor: str,  # noqa: F811
) -> None:
    agents = projects.get(store, floor)['settings']['agents']
    told = [{**one, 'cloud': False, 'runs': 'claude-cloud'} for one in agents]
    projects.update(store, OWNER, floor, settings={'agents': told})
    _ticket(store, floor, 'T-1')
    assert _where(store, floor, 'T-1')[1] == 'claude-cloud'
    tickets_write.edit(store, OWNER, floor, 'T-1', look=True)
    _, agent, _, sentence = _where(store, floor, 'T-1')
    assert agent == 'claude-code' and 'the owner will have to look at it' in sentence


def test_a_ticket_whose_look_was_asked_about_says_so(store: Store, project: str) -> None:
    look(store, builder(store, project), project, [shot(store, project)])
    assert tickets.get(store, project, 'T-1')['look'] == 1


# An answer that no session waits for (KAI-347)


def _kept_for_nobody(store: Store, project: str) -> str:
    floor_sessions.hello(store, 'box', BOX)
    store.add(
        'sessions', id='over', project=project, machine='box', role='builder', name='over', state='ended',
        ours=0, started=0, updated=0,
    )  # fmt: skip
    asker = Who('agent', 'builder', project, 'over')
    ask = asks.add(store, asker, project, 'Blue?', options=['Yes', 'No'], members=True)
    return ask['id']


def test_an_answer_nobody_waits_for_is_put_away_and_stays_in_the_history(hub: Hub, project: str) -> None:
    store = hub.store
    id = _kept_for_nobody(store, project)
    too_soon = hub.web.post(f'/api/asks/{id}/away')
    assert too_soon.status_code == 409 and 'still waits for an answer' in too_soon.text
    hub.web.post(f'/api/asks/{id}', json={'answer': 'Yes'}).raise_for_status()
    assert [one['id'] for one in hub.web.get('/api/overview').json()['on_its_way']] == [id]
    hub.web.post(f'/api/asks/{id}/away').raise_for_status()
    floor_orchestrator.tell_answers(store)  # nor does the clock bring it back
    told = hub.web.get('/api/overview').json()
    assert told['on_its_way'] == [] and told['asks'] == []
    (happened,) = [
        row['text']
        for row in hub.web.get(f'/api/projects/{project}/activity').json()
        if row['kind'] == 'decision'
    ]
    assert 'The owner answered: Yes' in happened and 'Blue?' in happened
    assert [one['answer'] for one in decisions.every(store, OWNER, project)] == ['Yes']


def test_an_answer_that_is_still_on_its_way_is_not_put_away(hub: Hub, project: str) -> None:
    store = hub.store
    one = work(store, project, 'T-1')
    ask = asks.add(store, as_session(one), project, 'Ship it?', options=['Yes', 'No'])
    store.run('UPDATE machines SET seen = 0')
    hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).raise_for_status()
    assert hub.web.post(f'/api/asks/{ask["id"]}/away').status_code == 409
    assert [one['id'] for one in floor_orchestrator.on_its_way(store, OWNER, project)] == [ask['id']]


def test_only_the_owner_puts_an_answer_away(people: People, project: str) -> None:
    id = _kept_for_nobody(people.store, project)
    bob = people.invite('bob', thing='member')
    bob.post(f'/api/asks/{id}', json={'answer': 'Yes'}).raise_for_status()
    assert bob.post(f'/api/asks/{id}/away').status_code == 403
    assert len(floor_orchestrator.on_its_way(people.store, OWNER, project)) == 1


def test_news_that_is_only_to_be_seen_is_no_question_of_a_project(hub: Hub, project: str) -> None:
    asks.add(hub.store, KAIROS, project, 'The day is full.', options=['Seen'])
    (one,) = hub.web.get('/api/overview').json()['projects']
    assert one['asks'] == 0
    asks.add(hub.store, Who('agent', 'lead', project), project, 'Blue?', options=opts('Yes', 'No'))
    assert hub.web.get('/api/overview').json()['projects'][0]['asks'] == 1
