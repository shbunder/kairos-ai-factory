"""The leads a project starts with, what each may do with tickets, and how a project from before gets them."""

import json
from typing import Any

import pytest
from conftest import AGENT, Hub, People
from test_boundaries import call
from test_by_hand import upload
from test_leads import BOX, FOUR, WRITER, agents, key_of

from kairos import crew, docs, floor, older, projects, tickets
from kairos.errors import Refused
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who

WORKERS = ['builder', 'reviewer', 'tester', 'lander']
OTHERS = ['design', 'architect', 'writer']
WHEN = 'A picture shows it'


def lead(store: Store, role: str) -> Who:
    """A session of this lead, and what its key may do."""
    store.put(
        'sessions', ('id',), id=role, project='thing', machine='box', role=role, name=role, lead_of='',
        state='idle', ours=1, started=now(), updated=now(),
    )  # fmt: skip
    return Who('agent', role, 'thing', role)


def ids(settings: Row) -> list[str]:
    return [one['id'] for one in settings['agents']]


def state(store: Store, key: str) -> str:
    return tickets.get(store, 'thing', key)['state']


def from_before(store: Store, *more: Row) -> list[Row]:
    """The project is one from before there were four leads, with changes of its own."""
    own = {'builder': {'name': 'Bob', 'at_once': 2}, 'orchestrator': {'model': 'opus'}}
    here = [one for one in agents(store, **own) if one['id'] in ('orchestrator', *WORKERS)] + list(more)
    projects.update(store, OWNER, 'thing', settings={'agents': here})
    return here


# Which leads there are


def test_a_new_project_has_the_four_leads_and_each_has_a_text(store: Store, project: str) -> None:
    settings = projects.get(store, project)['settings']
    assert ids(settings) == [*FOUR, *WORKERS]
    assert [one['id'] for one in crew.agents(settings) if one['lead']] == FOUR
    assert crew.missing_leads(settings) == []
    for one in FOUR:
        text = floor.role_text(store, project, one)
        # What every lead must know: whose a question is, what counts, and who speaks.
        for said in ('`ask_owner`', 'Only what is written down counts', "Only the owner's own words are"):
            assert said in text, one
        for other in ('orchestrator', 'Product', 'Design', 'Architect'):
            assert other in text, f'{one} does not know {other}'


def test_every_lead_but_the_orchestrator_can_go_and_get_another_name(store: Store, project: str) -> None:
    one = agents(store, product={'name': 'What we make'})
    projects.update(store, OWNER, project, settings={'agents': [a for a in one if a['id'] != 'design']})
    settings = projects.get(store, project)['settings']
    assert crew.agent(settings, 'product')['name'] == 'What we make' and 'design' not in ids(settings)
    with pytest.raises(Refused, match='one of them is the orchestrator'):
        projects.update(store, OWNER, project, settings={'agents': one[1:]})


def test_a_project_from_before_gets_the_leads_with_one_button(hub: Hub, project: str) -> None:
    store = hub.store
    before = from_before(store, WRITER)
    docs.save(store, OWNER, project, 'roles/design', 'Our own text.')
    shown = hub.web.get('/api/overview').json()['projects'][0]
    assert [one['name'] for one in shown['missing_leads']] == ['Product', 'Design', 'Architect']
    assert all(one['about'] for one in shown['missing_leads'])
    for _ in range(2):  # pressed twice
        answer = hub.web.post(f'/api/projects/{project}/leads', json={})
        answer.raise_for_status()
        assert answer.json()['settings']['agents'] == [*before, *projects.LEADS]
    assert hub.web.get('/api/overview').json()['projects'][0]['missing_leads'] == []
    assert floor.role_text(store, project, 'design') == 'Our own text.'


def test_the_owner_adds_one_of_them_and_not_the_others(hub: Hub, project: str) -> None:
    before = from_before(hub.store)
    for _ in range(2):  # pressed twice
        hub.web.post(f'/api/projects/{project}/leads', json={'lead': 'design'}).raise_for_status()
        settings = projects.get(hub.store, project)['settings']
        assert settings['agents'] == [*before, projects.LEADS[1]]
    assert [one['id'] for one in crew.missing_leads(settings)] == ['product', 'architect']


def test_an_agent_of_the_project_with_such_an_id_stays_what_it_is(store: Store, project: str) -> None:
    worker = {'id': 'design', 'name': 'Painter', 'machine': '', 'at_once': 1}
    before = from_before(store, worker)
    # A role from before agents were listed: only the states name it.
    projects.update(store, OWNER, project, settings={'workers': {'ready': 'architect'}})
    crew.add_leads(store, OWNER, project)
    settings = projects.get(store, project)['settings']
    assert settings['agents'] == [*before, projects.LEADS[0]]
    assert crew.missing_leads(settings) == []


def test_only_the_owner_adds_the_leads(people: People, project: str) -> None:
    store = people.store
    before = from_before(store)
    member = people.invite('bob', thing='member')
    assert member.post(f'/api/projects/{project}/leads', json={}).status_code == 403
    for who in (AGENT, people.who('bob'), lead(store, 'orchestrator')):
        with pytest.raises(Refused, match='Only the owner'):
            crew.add_leads(store, who, project)
    assert projects.get(store, project)['settings']['agents'] == before


def test_a_project_that_never_listed_its_agents_gets_no_new_ones_by_itself(
    store: Store, project: str
) -> None:
    kept = {k: v for k, v in projects.get(store, project)['settings'].items() if k != 'agents'}
    store.set('projects', {'id': project}, settings=kept)
    older.take_in(store)  # as when the hub starts
    settings = projects.get(store, project)['settings']
    assert ids(settings) == ['orchestrator', *WORKERS]
    assert len(crew.missing_leads(settings)) == 3


def test_the_orchestrator_can_see_at_any_time_whether_it_coordinates(hub: Hub, project: str) -> None:
    """Its text sends it to this setting before it starts anything, and the owner may change it meanwhile."""
    store = hub.store
    lead(store, 'orchestrator')
    key = key_of(store, 'orchestrator')
    for on in (False, True, False):
        projects.update(store, OWNER, project, settings={'coordinator': on})
        went, answer = call(hub, 'project', key)
        assert went and json.loads(answer)['structuredContent']['settings']['coordinator'] is on
    text = floor.role_text(store, project, 'orchestrator')
    assert '`coordinator`' in text and 'only when the owner asks for that one' in text


# What Product may do


def test_product_puts_a_ticket_in_ready_only_when_it_says_how_it_is_shown(hub: Hub, project: str) -> None:
    store = hub.store
    lead(store, 'product')
    key = key_of(store, 'product')
    for when in ('', '  \n'):
        for tool, given in (
            ('add_ticket', {'title': 'One', 'state': 'ready', 'done_when': when}),
            ('add_tickets', {'new': [{'title': 'One', 'state': 'ready', 'done_when': when}]}),
        ):
            went, answer = call(hub, tool, key, **given)
            assert not went and 'done_when' in answer
        brought = {'tickets': [{'key': 'T-9', 'title': 'Nine', 'state': 'ready', 'done_when': when}]}
        assert hub.web.post(upload(hub, project, key), json=brought).status_code == 400
    assert store.all('SELECT * FROM tickets') == []
    assert call(hub, 'add_ticket', key, title='One', key='T-1', state='ready', done_when=WHEN)[0]
    assert call(hub, 'add_ticket', key, title='Two', key='T-2')[0]  # an idea needs none yet
    for further in ('ready', 'building', 'built'):  # nor is there a way round it
        went, answer = call(hub, 'move_ticket', key, key='T-2', state=further)
        assert not went and 'done_when' in answer
    went, answer = call(hub, 'edit_ticket', key, key='T-1', done_when='')
    assert not went and 'done_when' in answer
    assert call(hub, 'edit_ticket', key, key='T-2', done_when=WHEN)[0]
    assert call(hub, 'move_ticket', key, key='T-2', state='ready')[0]
    assert [state(store, one) for one in ('T-1', 'T-2')] == ['ready', 'ready']


def test_where_the_backlog_is_one_state_it_counts_as_ready(store: Store, project: str) -> None:
    states = [one for one in projects.DEFAULTS['states'] if one['id'] != 'idea']
    projects.update(store, OWNER, project, settings={'states': states})
    for role in ('product', 'design'):
        with pytest.raises(Refused, match='done_when'):
            tickets.add(store, lead(store, role), project, 'One')
        assert tickets.add(store, lead(store, role), project, 'One', done_when=WHEN)['state'] == 'ready'


def test_a_state_of_the_owner_stays_the_owners(store: Store, project: str) -> None:
    states = [
        {**one, 'owner': True} if one['id'] in ('ready', 'dropped') else one
        for one in projects.DEFAULTS['states']
    ]
    projects.update(store, OWNER, project, settings={'states': states})
    product = lead(store, 'product')
    tickets.add(store, product, project, 'One', key='T-1', done_when=WHEN)
    for closed_to_it in ('ready', 'dropped'):
        with pytest.raises(Refused, match='Only the owner'):
            tickets.add(store, product, project, 'Two', state=closed_to_it, done_when=WHEN)
        with pytest.raises(Refused, match='Only the owner'):
            tickets.move(store, product, project, 'T-1', closed_to_it)
    assert state(store, 'T-1') == 'idea'


def test_product_leaves_a_ticket_alone_that_somebody_is_at_work_on(store: Store, project: str) -> None:
    floor.hello(store, 'box', {**BOX, 'room': 9})
    product = lead(store, 'product')
    for key in ('T-1', 'T-2', 'T-3'):
        tickets.add(store, OWNER, project, 'One', key=key, state='ready', done_when=WHEN)
    tickets.add(store, OWNER, project, 'Both', key='T-4', type='gate', covers=['T-1', 'T-3'])
    worker = floor.start(store, OWNER, project, 'T-1')['id']
    tickets.claim(store, AGENT, project, 'T-2', 'by-hand')
    for key, busy in (('T-1', 'T-1'), ('T-2', 'T-2'), ('T-4', 'T-1')):  # a gate takes along what is under it
        with pytest.raises(Refused, match=f'at work on {busy}'):
            tickets.edit(store, product, project, key, title='Else')
        with pytest.raises(Refused, match=f'at work on {busy}'):
            tickets.move(store, product, project, key, 'dropped')
        tickets.comment(store, product, project, key, 'Think of the phone')
    tickets.edit(store, product, project, 'T-3', title='Else', priority=1)
    floor.end(store, worker, 'ended')
    tickets.edit(store, product, project, 'T-1', title='Else')
    assert tickets.move(store, product, project, 'T-1', 'ready', 'Not what was asked')['state'] == 'ready'
    assert [tickets.get(store, project, key)['title'] for key in ('T-1', 'T-2', 'T-3')] == [
        'Else', 'One', 'Else',
    ]  # fmt: skip


def test_product_leaves_a_ticket_alone_whose_gate_somebody_is_at_work_on(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    product = lead(store, 'product')
    for key in ('T-1', 'T-2'):
        tickets.add(store, OWNER, project, 'One', key=key, state='landed', done_when=WHEN)
    tickets.add(store, OWNER, project, 'Gate', key='T-3', state='landed', type='gate', covers=['T-1'])
    tester = floor.start(store, OWNER, project, 'T-3')['id']
    with pytest.raises(Refused, match='at work on T-3'):
        tickets.edit(store, product, project, 'T-1', title='Else')
    with pytest.raises(Refused, match='at work on T-3'):
        tickets.move(store, product, project, 'T-1', 'building')
    tickets.edit(store, product, project, 'T-2', title='Else')  # not under that gate
    floor.end(store, tester, 'ended')
    tickets.edit(store, product, project, 'T-1', title='Else')
    assert tickets.move(store, product, project, 'T-1', 'building')['state'] == 'building'


def test_an_older_ticket_without_done_when_can_still_be_put_in_order(store: Store, project: str) -> None:
    tickets.add(store, OWNER, project, 'One', key='T-1', state='ready')
    product = lead(store, 'product')
    assert tickets.edit(store, product, project, 'T-1', priority=1)['priority'] == 1
    assert tickets.move(store, product, project, 'T-1', 'dropped')['state'] == 'dropped'


# What the other leads may do


@pytest.mark.parametrize('role', OTHERS)
def test_every_other_lead_adds_tickets_and_comments_and_no_more(hub: Hub, project: str, role: str) -> None:
    store = hub.store
    projects.update(store, OWNER, project, settings={'agents': agents(store, WRITER)})
    tickets.add(store, OWNER, project, 'One', key='T-1', done_when=WHEN)
    lead(store, role)
    key = key_of(store, role)
    refused: list[tuple[str, dict[str, Any]]] = [
        ('edit_ticket', {'key': 'T-1', 'title': 'Else'}),
        ('edit_ticket', {'key': 'T-1', 'priority': 1}),
        ('move_ticket', {'key': 'T-1', 'state': 'ready'}),
        ('move_ticket', {'key': 'T-1', 'state': 'dropped'}),
        ('add_ticket', {'title': 'Two', 'state': 'ready', 'done_when': WHEN}),
        ('add_tickets', {'new': [{'title': 'Two', 'state': 'building', 'done_when': WHEN}]}),
    ]
    for tool, given in refused:
        went, answer = call(hub, tool, key, **given)
        assert not went and 'Product' in answer, f'{tool}: {answer}'
    brought = {'tickets': [{'key': 'T-9', 'title': 'Nine', 'state': 'ready', 'done_when': WHEN}]}
    assert hub.web.post(upload(hub, project, key), json=brought).status_code == 403
    assert [(t['key'], t['title'], t['state']) for t in tickets.board(store, OWNER, project)] == [
        ('T-1', 'One', 'idea')
    ]
    assert call(hub, 'add_ticket', key, title='Two', key='T-2', blocked_by=['T-1'])[0]
    assert call(hub, 'comment', key, key='T-1', text='Think of the phone')[0]
    assert state(store, 'T-2') == 'idea'


@pytest.mark.parametrize('role', ['product', *OTHERS])
def test_every_lead_brings_in_tickets_that_wait_for_each_other(hub: Hub, project: str, role: str) -> None:
    store = hub.store
    projects.update(store, OWNER, project, settings={'agents': agents(store, WRITER)})
    tickets.add(store, OWNER, project, 'One', key='T-1')
    lead(store, role)
    to = upload(hub, project, key_of(store, role))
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


@pytest.mark.parametrize('role', ['product', *OTHERS])
def test_only_the_orchestrator_among_the_leads_makes_gates_and_starts_sessions(
    store: Store, project: str, role: str
) -> None:
    floor.hello(store, 'box', BOX)
    tickets.add(store, OWNER, project, 'One', key='T-1', state='ready')
    tickets.add(store, OWNER, project, 'Gate', key='T-2', type='gate')
    one, boss = lead(store, role), lead(store, 'orchestrator')
    with pytest.raises(Refused, match='only the orchestrator puts'):
        tickets.add(store, one, project, 'Gate', type='gate', covers=['T-1'])
    with pytest.raises(Refused, match=r'only the orchestrator puts|adds tickets and comments'):
        tickets.edit(store, one, project, 'T-2', covers=['T-1'])
    with pytest.raises(Refused, match='hand out work'):
        floor.start(store, one, project, 'T-1')
    tickets.edit(store, boss, project, 'T-2', covers=['T-1'])
    assert floor.start(store, boss, project, 'T-1')['role'] == 'builder'


def test_the_orchestrator_and_people_keep_their_own_rules(store: Store, project: str) -> None:
    for who in (OWNER, AGENT, lead(store, 'orchestrator')):
        key = tickets.add(store, who, project, 'One', state='ready')['key']
        tickets.edit(store, who, project, key, title='Else')
        assert tickets.move(store, who, project, key, 'idea')['state'] == 'idea'


def test_a_worker_called_product_is_no_lead(store: Store, project: str) -> None:
    """What a session may do goes with what it began as, not with a name."""
    tickets.add(store, OWNER, project, 'One', key='T-1', state='building')
    one = lead(store, 'product')
    store.set('sessions', {'id': 'product'}, lead_of=None, ticket='T-1')
    store.set('tickets', {'project': project, 'key': 'T-1'}, session='product')
    assert tickets.move(store, one, project, 'T-1', 'built')['state'] == 'built'


def test_the_texts_name_no_project() -> None:
    texts = {one.name: one.read_text() for one in floor.ROLES.glob('*.md')}
    assert {f'{one}.md' for one in FOUR} <= set(texts)
    assert json.dumps(texts).count('KAI-') == 0
