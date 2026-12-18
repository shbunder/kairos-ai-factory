"""The agents of a project: who has a ticket, who may be given one, and whose session each row is."""

import pytest
from conftest import AGENT, REPO, Hub

from kairos import floor, projects, tickets
from kairos.errors import Refused
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
BOSS = Who('agent', 'orchestrator', 'thing', 'boss')


def ready(store: Store, *keys: str, **settings: object) -> None:
    floor.hello(store, 'box', BOX)
    for key in keys or ('T-1',):
        tickets.add(store, OWNER, 'thing', f'Work {key}', key=key, state='ready')
    store.add(
        'sessions', id='boss', project='thing', machine='box', role='orchestrator', name='orchestrator',
        lead_of='', state='idle', ours=1, started=now(), updated=now(),
    )  # fmt: skip
    if settings:
        projects.update(store, OWNER, 'thing', settings=settings)


def crew(**changes: Row) -> list[Row]:
    return [{**one, **changes.get(one['id'], {})} for one in projects.DEFAULTS['agents']]


def card(store: Store, key: str = 'T-1') -> Row:
    return next(t for t in tickets.board(store, OWNER, 'thing') if t['key'] == key)


def has(store: Store, key: str = 'T-1') -> tuple[str, str]:
    one = card(store, key)['has']
    return (one['name'], one['how'])


def by_hand(*ids: str) -> Row:
    return {**BOX, 'sessions': [{'id': id, 'state': 'working', 'repo': REPO} for id in ids]}


def test_every_session_is_somebodys(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    floor.start(store, OWNER, project, 'T-1')
    tickets.claim(store, AGENT, project, 'T-2', 'mine')
    floor.report(store, 'box', by_hand('mine', 'loose'))
    rows = {r['id']: (r['who']['kind'], r['who']['name'], r['doing']) for r in floor.sessions(store, OWNER)}
    assert rows.pop('boss') == ('agent', 'Orchestrator', 'orchestrating')
    assert rows.pop('mine') == ('person', 'The owner', 'T-2')
    assert rows.pop('loose') == ('person', 'The owner', '')  # it took no ticket, and is a row like the others
    assert list(rows.values()) == [('agent', 'Builder', 'T-1')]


def test_the_board_says_who_has_a_ticket(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    id = floor.start(store, OWNER, project, 'T-1')['id']
    assert has(store) == ('Builder', 'at work')
    tickets.move(store, AGENT, project, 'T-1', 'built')
    floor.end(store, id, 'ended')
    assert has(store) == ('Reviewer', 'next')
    tickets.edit(store, OWNER, project, 'T-1', assignee='@owner')
    assert has(store) == ('The owner', 'assigned')
    tickets.move(store, OWNER, project, 'T-1', 'landed')
    assert has(store) == ('The owner', 'assigned')  # a person keeps it until somebody says otherwise
    tickets.edit(store, OWNER, project, 'T-1', assignee='')
    assert card(store)['has'] is None
    tickets.claim(store, AGENT, project, 'T-2', 'mine')  # before its machine told about the session
    assert has(store, 'T-2') == ('The owner', 'at work')
    assert tickets.full(store, OWNER, project, 'T-2')['has']['name'] == 'The owner'


def test_an_agent_that_was_given_a_ticket_gets_it_and_hands_it_on(store: Store, project: str) -> None:
    ready(store, auto=True)
    tickets.edit(store, BOSS, project, 'T-1', assignee='tester')
    assert has(store) == ('QA', 'assigned')
    assert floor.dispatch(store) == ['T-1']
    one = floor.session(store, tickets.get(store, project, 'T-1')['session'])
    assert one['role'] == 'tester'
    tickets.move(store, OWNER, project, 'T-1', 'built')
    assert tickets.get(store, project, 'T-1')['assignee'] == ''


def test_a_ticket_of_a_person_is_not_handed_to_an_agent(store: Store, project: str) -> None:
    ready(store, auto=True)
    tickets.edit(store, OWNER, project, 'T-1', assignee='@owner')
    assert floor.dispatch(store) == []
    with pytest.raises(Refused, match='T-1 is for The owner'):
        floor.start(store, BOSS, project, 'T-1', 'builder')
    with pytest.raises(Refused, match='T-1 is for The owner'):
        tickets.edit(store, BOSS, project, 'T-1', assignee='builder')
    assert floor.start(store, OWNER, project, 'T-1')['role'] == 'builder'


def for_the_owner(store: Store) -> None:
    tickets.edit(store, OWNER, 'thing', 'T-1', assignee='@owner')


def test_a_message_does_not_wake_an_agent_for_a_persons_ticket(store: Store, project: str) -> None:
    ready(store)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    for_the_owner(store)
    floor.say(store, BOSS, id, 'Round it off')  # it is still at work, so it still hears
    floor.end(store, id, 'ended')
    with pytest.raises(Refused, match='T-1 is for The owner'):
        floor.say(store, BOSS, id, 'Go on')
    assert floor.session(store, id)['state'] == 'ended'
    assert tickets.get(store, project, 'T-1')['session'] is None
    floor.say(store, OWNER, id, 'Go on')
    assert tickets.get(store, project, 'T-1')['session'] == id


def test_a_message_does_not_set_a_waiting_agent_to_work_on_it(store: Store, project: str) -> None:
    ready(store)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    floor.heard(store, 'box', id, {'state': 'waiting', 'waiting': 'Which colour?'})
    for_the_owner(store)
    floor.say(store, BOSS, id, 'Blue')  # the ticket is still with it
    floor.heard(store, 'box', id, {'state': 'waiting', 'waiting': 'Which colour?'})
    tickets.move(store, OWNER, project, 'T-1', 'ready')  # the owner takes it back
    with pytest.raises(Refused, match='T-1 is for The owner'):
        floor.say(store, BOSS, id, 'Blue')
    floor.say(store, OWNER, id, 'Blue')


def test_no_agents_session_claims_a_persons_ticket(store: Store, project: str) -> None:
    ready(store)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    for_the_owner(store)
    builder = Who('agent', 'builder T-1', project, id)
    tickets.claim(store, builder, project, 'T-1', id)  # it has it already
    tickets.move(store, OWNER, project, 'T-1', 'ready')
    for who in (BOSS, builder):
        with pytest.raises(Refused, match='T-1 is for The owner'):
            tickets.claim(store, who, project, 'T-1', who.session or '')
    tickets.claim(store, AGENT, project, 'T-1', 'mine')  # opened by hand: a person at work
    assert has(store) == ('The owner', 'at work')


def test_starting_by_itself_looks_again_at_whose_ticket_it_is(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready(store, auto=True)
    before = tickets.board(store, OWNER, project)
    for_the_owner(store)  # just after the round read the board
    monkeypatch.setattr(floor, '_waiting_for_a_worker', lambda *_: before)
    assert floor.dispatch(store) == []
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_only_people_and_the_orchestrator_hand_out_tickets(store: Store, project: str) -> None:
    ready(store)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    builder = Who('agent', 'builder T-1', project, id)
    with pytest.raises(Refused, match='Only people and the orchestrator'):
        tickets.edit(store, builder, project, 'T-1', assignee='tester')
    with pytest.raises(Refused, match='Only people and the orchestrator'):
        tickets.add(store, builder, project, 'Found', assignee='tester')
    for nobody in ('painter', '@somebody', 'orchestrator'):
        with pytest.raises(Refused, match='cannot have a ticket'):
            tickets.edit(store, OWNER, project, 'T-1', assignee=nobody)


def test_an_agent_works_on_so_many_at_once_whoever_starts_it(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2', auto=True, agents=crew(builder={'at_once': 1}))
    id = floor.start(store, OWNER, project, 'T-1')['id']
    with pytest.raises(Refused, match='Builder is at work on 1, and does at most 1 at once'):
        floor.start(store, OWNER, project, 'T-2')
    assert floor.dispatch(store) == []
    floor.end(store, id, 'ended')
    floor.start(store, OWNER, project, 'T-2')
    with pytest.raises(Refused, match='at most 1 at once'):
        floor.say(store, OWNER, id, 'Go on')  # it would wake up beside the other


def test_an_agent_runs_where_it_is_told(store: Store, project: str) -> None:
    ready(store, agents=crew(builder={'machine': 'mac'}, orchestrator={'machine': 'mac'}))
    floor.hello(store, 'mac', BOX)
    assert floor.start(store, OWNER, project, 'T-1')['machine'] == 'mac'
    store.run("DELETE FROM sessions WHERE id = 'boss'")
    floor.talk(store, OWNER, project, 'Hello')
    one = floor.orchestrator(store, project)
    assert one and one['machine'] == 'mac'


def test_the_owner_says_which_agents_there_are(store: Store, project: str) -> None:
    ready(store)
    with pytest.raises(Refused, match='Only the owner can change agents'):
        projects.update(store, AGENT, project, settings={'agents': crew(builder={'at_once': 50})})
    painter = {'id': 'painter', 'name': 'Painter'}
    projects.update(store, OWNER, project, settings={'agents': [*crew(), painter]})
    tickets.edit(store, OWNER, project, 'T-1', assignee='painter')
    with pytest.raises(Refused, match='T-1 is still for painter'):
        projects.update(store, OWNER, project, settings={'agents': crew()})
    for wrong in (
        [painter],  # nobody hands out the work
        [*crew(), painter, painter],
        [*crew(), {'id': 'No Good', 'name': 'x'}],
        [*crew(), {'id': 'x', 'name': ' '}],
        [*crew(), {**painter, 'at_once': -1}],
        [*crew(), {**painter, 'at_once': True}],
        [*crew(), {**painter, 'free': 'yes'}],
        [*crew(), 'painter'],
    ):
        with pytest.raises(Refused):
            projects.update(store, OWNER, project, settings={'agents': wrong})


def test_a_role_from_before_there_were_agents_still_has_a_name(store: Store, project: str) -> None:
    ready(store, workers={'ready': 'painter'})
    store.run("UPDATE projects SET settings = json_remove(settings, '$.agents')")
    assert has(store) == ('Painter', 'next')
    tickets.edit(store, OWNER, project, 'T-1', assignee='painter')


def test_the_page_gets_the_team(hub: Hub, project: str) -> None:
    (one,) = hub.web.get('/api/overview').json()['projects']
    names = [(m['name'], m['kind'], m['lead']) for m in one['team']]
    assert names[0] == ('Orchestrator', 'agent', True)
    assert ('QA', 'agent', False) in names and ('The owner', 'person', False) in names


def test_the_owner_reads_and_changes_what_an_agent_is_told(hub: Hub, project: str) -> None:
    at = f'/api/projects/{project}/roles'
    told = hub.web.get(f'{at}/builder').json()
    assert told['version'] == 0 and 'You are a builder' in told['text']
    hub.web.put(f'/api/projects/{project}/docs/roles/builder', json={'body': 'Build.', 'version': 0})
    assert hub.web.get(f'{at}/builder').json() == {'text': 'Build.', 'version': 1}
    assert hub.web.get(f'{at}/painter').json() == {'text': '', 'version': 0}


def test_a_session_keeps_where_its_app_shows_it(store: Store, project: str) -> None:
    ready(store)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    floor.heard(store, 'box', id, {'address': 'https://app.example/s1', 'seen_as': 'Kairos thing'})
    floor.heard(store, 'box', id, {'state': 'working'})
    for wrong in ('javascript:alert(1)', 'http://app.example/s', 'https://app.example/a b', 5):
        floor.heard(store, 'box', id, {'address': wrong, 'seen_as': 'Other'})
    (row,) = tickets.full(store, OWNER, project, 'T-1')['sessions']
    assert (row['address'], row['seen_as']) == ('https://app.example/s1', 'Kairos thing')


def test_a_session_keeps_why_its_app_does_not_show_it(store: Store, project: str) -> None:
    ready(store)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    assert floor.session(store, id)['hidden'] == 'agent'  # before its machine says a word
    agents = projects.get(store, project)['settings']['agents']
    agents = [{**one, 'shown': True} for one in agents]
    projects.update(store, OWNER, project, settings={'agents': agents})
    floor.heard(store, 'box', id, {'state': 'working'})
    floor.heard(store, 'box', id, {'state': 'ended'})
    (row,) = tickets.full(store, OWNER, project, 'T-1')['sessions']
    assert (row['state'], row['hidden']) == ('ended', 'agent')
    floor.heard(store, 'box', id, {'hidden': 'window'})  # its machine knows how it was started
    floor.heard(store, 'box', id, {'hidden': 'nonsense'})
    assert floor.session(store, id)['hidden'] == 'window'
    floor.talk(store, OWNER, project, 'Hello')
    lead = floor.orchestrator(store, project)
    assert lead is not None and lead['hidden'] == ''


def test_a_session_woken_up_hidden_forgets_where_its_app_showed_it(store: Store, project: str) -> None:
    ready(store)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    floor.heard(store, 'box', id, {'state': 'starting', 'hidden': ''})
    floor.heard(store, 'box', id, {'address': 'https://app.example/s1', 'seen_as': 'Kairos thing'})
    floor.heard(store, 'box', id, {'state': 'working'})
    assert floor.session(store, id)['address'] == 'https://app.example/s1'
    floor.heard(store, 'box', id, {'state': 'starting', 'hidden': 'agent'})
    row = floor.session(store, id)
    assert (row['address'], row['seen_as'], row['hidden']) == ('', '', 'agent')


def test_a_ticket_keeps_the_sessions_that_were_opened_by_hand(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    tickets.claim(store, AGENT, project, 'T-1', 'mine')
    floor.report(store, 'box', by_hand('mine'))
    tickets.claim(store, AGENT, project, 'T-2', 'mine')  # it goes on to another ticket
    tickets.move(store, OWNER, project, 'T-2', 'done')
    assert floor.session(store, 'mine')['ticket'] is None
    for key in ('T-1', 'T-2'):
        assert [s['id'] for s in tickets.full(store, OWNER, project, key)['sessions']] == ['mine']
    other = tickets.add(store, OWNER, project, 'Never touched', key='T-3')
    assert tickets.full(store, OWNER, project, other['key'])['sessions'] == []


@pytest.mark.parametrize('told_first', [True, False])
def test_a_session_opened_by_hand_that_goes_on_frees_the_ticket_it_had(
    store: Store, project: str, told_first: bool
) -> None:
    ready(store, 'T-1', 'T-2')
    if told_first:
        floor.report(store, 'box', by_hand('mine'))
    tickets.claim(store, AGENT, project, 'T-1', 'mine')
    tickets.move(store, AGENT, project, 'T-1', 'built')
    tickets.claim(store, AGENT, project, 'T-2', 'mine')
    assert has(store) == ('Reviewer', 'next')
    assert has(store, 'T-2') == ('The owner', 'at work')
    floor.report(store, 'box', by_hand('mine'))
    (row,) = [s for s in floor.sessions(store, OWNER, project) if s['id'] == 'mine']
    assert row['ticket'] == 'T-2'
    reviewer = floor.start(store, OWNER, project, 'T-1')
    floor.report(store, 'box', {**BOX, 'sessions': []})
    assert tickets.get(store, project, 'T-1')['session'] == reviewer['id']
    assert tickets.get(store, project, 'T-2')['session'] is None


def test_a_session_kairos_started_holds_its_ticket_until_it_stops(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    id = floor.start(store, OWNER, project, 'T-1')['id']
    tickets.claim(store, AGENT, project, 'T-2', id)
    assert tickets.get(store, project, 'T-1')['session'] == id


def test_a_key_for_one_project_does_not_free_a_ticket_of_another(store: Store, project: str) -> None:
    ready(store)
    projects.create(store, OWNER, 'other', 'Other', '', 'https://github.com/someone/other.git')
    tickets.add(store, OWNER, 'other', 'Theirs', key='O-1')
    tickets.claim(store, AGENT, 'other', 'O-1', 'mine')  # no machine told about it yet
    with pytest.raises(Refused, match='another project'):
        tickets.claim(store, Who('agent', 'a', project), project, 'T-1', 'mine')
    assert tickets.get(store, 'other', 'O-1')['session'] == 'mine'
    assert tickets.get(store, project, 'T-1')['session'] is None
    tickets.claim(store, Who('agent', 'a'), project, 'T-1', 'mine')  # a key that reaches both
    assert tickets.get(store, 'other', 'O-1')['session'] is None


def test_a_key_for_one_project_does_not_read_where_a_session_went_next(store: Store, project: str) -> None:
    ready(store)
    projects.create(store, OWNER, 'other', 'Other', '', 'https://github.com/someone/other.git')
    tickets.add(store, OWNER, 'other', 'Secret', key='O-1')
    tickets.claim(store, AGENT, project, 'T-1', 'mine')
    floor.report(store, 'box', by_hand('mine'))
    tickets.claim(store, AGENT, 'other', 'O-1', 'mine')
    store.run("UPDATE sessions SET folder = '/other', branch = 'story/O-1' WHERE id = 'mine'")
    (row,) = tickets.full(store, Who('agent', 'a', project), project, 'T-1')['sessions']
    assert row['id'] == 'mine' and not any(row[k] for k in ('project', 'ticket', 'doing', 'folder', 'branch'))
    (row,) = tickets.full(store, OWNER, project, 'T-1')['sessions']
    assert (row['doing'], row['folder']) == ('O-1', '/other')


def test_only_the_orchestrator_is_shown_in_the_app_unless_the_project_says_so(
    store: Store, project: str
) -> None:
    floor.hello(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    tickets.add(store, OWNER, 'thing', 'Something', key='T-1', state='ready')
    floor.talk(store, OWNER, 'thing', 'Go on.')
    floor.start(store, OWNER, 'thing', 'T-1', 'builder')
    shown = {job['role']: (job['show'], job['model']) for job in floor.take(store, 'box')}
    assert shown == {'orchestrator': (True, ''), 'builder': (False, '')}
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, 'shown': True, 'model': 'sonnet'} if one['id'] == 'builder' else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})
    tickets.add(store, OWNER, 'thing', 'Another', key='T-2', state='ready')
    floor.start(store, OWNER, 'thing', 'T-2', 'builder')
    assert [(job['show'], job['model']) for job in floor.take(store, 'box') if job['ticket'] == 'T-2'] == [
        (True, 'sonnet')
    ]
    for bad in ({'model': 'two words'}, {'shown': 'yes'}):
        with pytest.raises(Refused):
            projects.update(store, OWNER, 'thing', settings={'agents': [{**agents[0], **bad}, *agents[1:]]})
