"""The agents of a project: who has a ticket, who may be given one, and whose session each row is."""

import pytest
from conftest import AGENT, REPO, Hub

from kairos import projects, tickets, tickets_claim, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs, shared
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
BOSS = Who('agent', 'orchestrator', 'thing', 'boss')


def ready(store: Store, *keys: str, **settings: object) -> None:
    floor_sessions.hello(store, 'box', BOX)
    for key in keys or ('T-1',):
        tickets_write.add(store, OWNER, 'thing', f'Work {key}', key=key, state='ready')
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
    floor_sessions.start(store, OWNER, project, 'T-1')
    tickets_claim.claim(store, AGENT, project, 'T-2', 'mine')
    floor_sessions.report(store, 'box', by_hand('mine', 'loose'))
    rows = {
        r['id']: (r['who']['kind'], r['who']['name'], r['doing'])
        for r in floor_sessions.sessions(store, OWNER)
    }
    assert rows.pop('boss') == ('agent', 'Orchestrator', 'orchestrating')
    assert rows.pop('mine') == ('person', 'The owner', 'T-2')
    assert rows.pop('loose') == ('person', 'The owner', '')  # it took no ticket, and is a row like the others
    assert list(rows.values()) == [('agent', 'Builder', 'T-1')]


def test_the_board_says_who_has_a_ticket(store: Store, project: str) -> None:
    states = projects.get(store, project)['settings']['states']
    checked = {'id': 'checked', 'title': 'Checked', 'column': 'active'}  # a state no agent works in
    projects.update(store, OWNER, project, settings={'states': [*states[:4], checked, *states[4:]]})
    ready(store, 'T-1', 'T-2')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    assert has(store) == ('Builder', 'at work')
    tickets_move.move(store, AGENT, project, 'T-1', 'built')
    floor_sessions.end(store, id, 'ended')
    assert has(store) == ('Reviewer', 'next')
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='@owner')
    assert has(store) == ('The owner', 'assigned')
    tickets_move.move(store, OWNER, project, 'T-1', 'checked')
    assert has(store) == ('The owner', 'assigned')  # a person keeps it until somebody says otherwise
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='')
    assert card(store)['has'] is None
    tickets_claim.claim(store, AGENT, project, 'T-2', 'mine')  # before its machine told about the session
    assert has(store, 'T-2') == ('The owner', 'at work')
    assert tickets.full(store, OWNER, project, 'T-2')['has']['name'] == 'The owner'


def test_an_agent_that_was_given_a_ticket_gets_it_and_hands_it_on(store: Store, project: str) -> None:
    ready(store)
    tickets_write.edit(store, BOSS, project, 'T-1', assignee='reviewer')
    assert has(store) == ('Reviewer', 'assigned')
    floor_sessions.start(store, BOSS, project, 'T-1')
    one = shared.session(store, tickets.get(store, project, 'T-1')['session'])
    assert one['role'] == 'reviewer'
    tickets_move.move(store, OWNER, project, 'T-1', 'built')
    assert tickets.get(store, project, 'T-1')['assignee'] == ''


def test_a_ticket_of_a_person_is_not_handed_to_an_agent(store: Store, project: str) -> None:
    ready(store)
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='@owner')
    with pytest.raises(Refused, match='T-1 is for The owner'):
        floor_sessions.start(store, BOSS, project, 'T-1', 'builder')
    with pytest.raises(Refused, match='T-1 is for The owner'):
        tickets_write.edit(store, BOSS, project, 'T-1', assignee='builder')
    assert floor_sessions.start(store, OWNER, project, 'T-1')['role'] == 'builder'


def for_the_owner(store: Store) -> None:
    tickets_write.edit(store, OWNER, 'thing', 'T-1', assignee='@owner')


def test_a_message_does_not_wake_an_agent_for_a_persons_ticket(store: Store, project: str) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    for_the_owner(store)
    floor_orchestrator.say(store, BOSS, id, 'Round it off')  # it is still at work, so it still hears
    floor_sessions.end(store, id, 'ended')
    with pytest.raises(Refused, match='T-1 is for The owner'):
        floor_orchestrator.say(store, BOSS, id, 'Go on')
    assert shared.session(store, id)['state'] == 'ended'
    assert tickets.get(store, project, 'T-1')['session'] is None
    floor_orchestrator.say(store, OWNER, id, 'Go on')
    assert tickets.get(store, project, 'T-1')['session'] == id


def test_a_message_does_not_set_a_waiting_agent_to_work_on_it(store: Store, project: str) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    floor_sessions.heard(store, 'box', id, {'state': 'waiting', 'waiting': 'Which colour?'})
    for_the_owner(store)
    floor_orchestrator.say(store, BOSS, id, 'Blue')  # the ticket is still with it
    floor_sessions.heard(store, 'box', id, {'state': 'waiting', 'waiting': 'Which colour?'})
    tickets_move.move(store, OWNER, project, 'T-1', 'ready')  # the owner takes it back
    with pytest.raises(Refused, match='T-1 is for The owner'):
        floor_orchestrator.say(store, BOSS, id, 'Blue')
    floor_orchestrator.say(store, OWNER, id, 'Blue')


def test_no_agents_session_claims_a_persons_ticket(store: Store, project: str) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    for_the_owner(store)
    builder = Who('agent', 'builder T-1', project, id)
    tickets_claim.claim(store, builder, project, 'T-1', id)  # it has it already
    tickets_move.move(store, OWNER, project, 'T-1', 'ready')
    for who in (BOSS, builder):
        with pytest.raises(Refused, match='T-1 is for The owner'):
            tickets_claim.claim(store, who, project, 'T-1', who.session or '')
    tickets_claim.claim(store, AGENT, project, 'T-1', 'mine')  # opened by hand: a person at work
    assert has(store) == ('The owner', 'at work')


def test_only_people_and_the_orchestrator_hand_out_tickets(store: Store, project: str) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    builder = Who('agent', 'builder T-1', project, id)
    with pytest.raises(Refused, match='Only people and the orchestrator'):
        tickets_write.edit(store, builder, project, 'T-1', assignee='reviewer')
    with pytest.raises(Refused, match='Only people and the orchestrator'):
        tickets_write.add(store, builder, project, 'Found', assignee='reviewer')
    for nobody in ('painter', '@somebody', 'orchestrator'):
        with pytest.raises(Refused, match='cannot have a ticket'):
            tickets_write.edit(store, OWNER, project, 'T-1', assignee=nobody)


def test_an_agent_works_on_so_many_at_once_whoever_starts_it(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2', agents=crew(builder={'at_once': 1}))
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    with pytest.raises(Refused, match='Builder is at work on 1, and does at most 1 at once'):
        floor_sessions.start(store, OWNER, project, 'T-2')
    floor_sessions.end(store, id, 'ended')
    floor_sessions.start(store, OWNER, project, 'T-2')
    with pytest.raises(Refused, match='at most 1 at once'):
        floor_orchestrator.say(store, OWNER, id, 'Go on')  # it would wake up beside the other


def test_an_agent_runs_where_it_is_told(store: Store, project: str) -> None:
    ready(store, agents=crew(builder={'machine': 'mac'}, orchestrator={'machine': 'mac'}))
    floor_sessions.hello(store, 'mac', BOX)
    assert floor_sessions.start(store, OWNER, project, 'T-1')['machine'] == 'mac'
    store.run("DELETE FROM sessions WHERE id = 'boss'")
    floor_orchestrator.talk(store, OWNER, project, 'Hello')
    one = floor_orchestrator.orchestrator(store, project)
    assert one and one['machine'] == 'mac'


def test_the_owner_says_which_agents_there_are(store: Store, project: str) -> None:
    ready(store)
    with pytest.raises(Refused, match="Only the owner can change a project's settings"):
        projects.update(store, AGENT, project, settings={'agents': crew(builder={'at_once': 50})})
    painter = {'id': 'painter', 'name': 'Painter'}
    projects.update(store, OWNER, project, settings={'agents': [*crew(), painter]})
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='painter')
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
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='painter')


def test_the_page_gets_the_team(hub: Hub, project: str) -> None:
    (one,) = hub.web.get('/api/overview').json()['projects']
    names = [(m['name'], m['kind'], m['lead']) for m in one['team']]
    assert names[0] == ('Orchestrator', 'agent', True)
    assert ('Reviewer', 'agent', False) in names and ('The owner', 'person', False) in names


def test_the_owner_reads_and_changes_what_an_agent_is_told(hub: Hub, project: str) -> None:
    at = f'/api/projects/{project}/roles'
    told = hub.web.get(f'{at}/builder').json()
    assert told['version'] == 0 and 'You are a builder' in told['text']
    hub.web.put(f'/api/projects/{project}/docs/roles/builder', json={'body': 'Build.', 'version': 0})
    assert hub.web.get(f'{at}/builder').json() == {'text': 'Build.', 'version': 1}
    assert hub.web.get(f'{at}/painter').json() == {'text': '', 'version': 0}


def test_a_session_keeps_where_its_app_shows_it(store: Store, project: str) -> None:
    ready(store)
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    floor_sessions.heard(store, 'box', id, {'address': 'https://app.example/s1', 'seen_as': 'Kairos thing'})
    floor_sessions.heard(store, 'box', id, {'state': 'working'})
    for wrong in ('javascript:alert(1)', 'http://app.example/s', 'https://app.example/a b', 5):
        floor_sessions.heard(store, 'box', id, {'address': wrong, 'seen_as': 'Other'})
    (row,) = tickets.full(store, OWNER, project, 'T-1')['sessions']
    assert (row['address'], row['seen_as']) == ('https://app.example/s1', 'Kairos thing')


def test_a_ticket_keeps_the_sessions_that_were_opened_by_hand(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    tickets_claim.claim(store, AGENT, project, 'T-1', 'mine')
    floor_sessions.report(store, 'box', by_hand('mine'))
    tickets_claim.claim(store, AGENT, project, 'T-2', 'mine')  # it goes on to another ticket
    tickets_move.move(store, OWNER, project, 'T-2', 'done')
    assert shared.session(store, 'mine')['ticket'] is None
    for key in ('T-1', 'T-2'):
        assert [s['id'] for s in tickets.full(store, OWNER, project, key)['sessions']] == ['mine']
    other = tickets_write.add(store, OWNER, project, 'Never touched', key='T-3')
    assert tickets.full(store, OWNER, project, other['key'])['sessions'] == []


@pytest.mark.parametrize('told_first', [True, False])
def test_a_session_opened_by_hand_that_goes_on_frees_the_ticket_it_had(
    store: Store, project: str, told_first: bool
) -> None:
    ready(store, 'T-1', 'T-2')
    if told_first:
        floor_sessions.report(store, 'box', by_hand('mine'))
    tickets_claim.claim(store, AGENT, project, 'T-1', 'mine')
    tickets_move.move(store, AGENT, project, 'T-1', 'built')
    tickets_claim.claim(store, AGENT, project, 'T-2', 'mine')
    assert has(store) == ('Reviewer', 'next')
    assert has(store, 'T-2') == ('The owner', 'at work')
    floor_sessions.report(store, 'box', by_hand('mine'))
    (row,) = [s for s in floor_sessions.sessions(store, OWNER, project) if s['id'] == 'mine']
    assert row['ticket'] == 'T-2'
    reviewer = floor_sessions.start(store, OWNER, project, 'T-1')
    floor_sessions.report(store, 'box', {**BOX, 'sessions': []})
    assert tickets.get(store, project, 'T-1')['session'] == reviewer['id']
    assert tickets.get(store, project, 'T-2')['session'] is None


def test_a_session_kairos_started_holds_its_ticket_until_it_stops(store: Store, project: str) -> None:
    ready(store, 'T-1', 'T-2')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    with pytest.raises(Refused, match='keeps it'):  # a session Kairos started never changes its ticket
        tickets_claim.claim(store, AGENT, project, 'T-2', id)
    assert tickets.get(store, project, 'T-1')['session'] == id
    assert shared.session(store, id)['ticket'] == 'T-1'


def test_a_key_for_one_project_does_not_free_a_ticket_of_another(store: Store, project: str) -> None:
    ready(store)
    projects.create(store, OWNER, 'other', 'Other', '', 'https://github.com/someone/other.git')
    tickets_write.add(store, OWNER, 'other', 'Theirs', key='O-1')
    tickets_claim.claim(store, AGENT, 'other', 'O-1', 'mine')  # no machine told about it yet
    with pytest.raises(Refused, match='another project'):
        tickets_claim.claim(store, Who('agent', 'a', project), project, 'T-1', 'mine')
    assert tickets.get(store, 'other', 'O-1')['session'] == 'mine'
    assert tickets.get(store, project, 'T-1')['session'] is None
    tickets_claim.claim(store, Who('agent', 'a'), project, 'T-1', 'mine')  # a key that reaches both
    assert tickets.get(store, 'other', 'O-1')['session'] is None


def test_a_key_for_one_project_does_not_read_where_a_session_went_next(store: Store, project: str) -> None:
    ready(store)
    projects.create(store, OWNER, 'other', 'Other', '', 'https://github.com/someone/other.git')
    tickets_write.add(store, OWNER, 'other', 'Secret', key='O-1')
    tickets_claim.claim(store, AGENT, project, 'T-1', 'mine')
    floor_sessions.report(store, 'box', by_hand('mine'))
    tickets_claim.claim(store, AGENT, 'other', 'O-1', 'mine')
    store.run("UPDATE sessions SET folder = '/other', branch = 'story/O-1' WHERE id = 'mine'")
    (row,) = tickets.full(store, Who('agent', 'a', project), project, 'T-1')['sessions']
    assert row['id'] == 'mine' and not any(row[k] for k in ('project', 'ticket', 'doing', 'folder', 'branch'))
    (row,) = tickets.full(store, OWNER, project, 'T-1')['sessions']
    assert (row['doing'], row['folder']) == ('O-1', '/other')


def test_a_session_runs_on_the_model_its_agent_is_set_to(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    tickets_write.add(store, OWNER, 'thing', 'Something', key='T-1', state='ready')
    floor_orchestrator.talk(store, OWNER, 'thing', 'Go on.')
    floor_sessions.start(store, OWNER, 'thing', 'T-1', 'builder')
    assert {job['role']: job['model'] for job in jobs.take(store, 'box')} == {
        'orchestrator': '',
        'builder': '',
    }
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, 'model': 'sonnet'} if one['id'] == 'builder' else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})
    tickets_write.add(store, OWNER, 'thing', 'Another', key='T-2', state='ready')
    floor_sessions.start(store, OWNER, 'thing', 'T-2', 'builder')
    assert [job['model'] for job in jobs.take(store, 'box') if job['ticket'] == 'T-2'] == ['sonnet']
    with pytest.raises(Refused):
        bad = {**agents[0], 'model': 'two words'}
        projects.update(store, OWNER, 'thing', settings={'agents': [bad, *agents[1:]]})
