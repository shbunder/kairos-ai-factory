"""A project's own pages stand in the order the owner gave them, on every device, and a page made for a ticket
steps back under *Of finished tickets* when that ticket is done or dropped (KAI-388, design/the-page)."""

from collections.abc import Iterator

import pytest
from conftest import AGENT, Hub, make_key
from fastapi.testclient import TestClient
from test_why_not import tool

from kairos import screens, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER

PAGE = {'columns': [{'panels': [{'title': 'A', 'parts': [{'part': 'text', 'text': 'Hi'}]}]}]}


def make(store: Store, project: str, *ids: str, ticket: str | None = None) -> None:
    for id in ids:
        screens.save(store, AGENT, project, id, id.title(), PAGE, ticket=ticket)


def order(web: TestClient, project: str) -> list[str]:
    got = web.get(f'/api/projects/{project}/screens')
    got.raise_for_status()
    return [one['id'] for one in got.json() if not one.get('standard')]


def finished(store: Store, project: str) -> list[str]:
    return [one['id'] for one in screens.every(store, OWNER, project) if one.get('finished')]


@pytest.fixture
def other(hub: Hub) -> Iterator[TestClient]:
    """A second device of the owner: its own browser, signed in by itself."""
    with TestClient(hub.web.app, headers={'X-Kairos': '1'}) as web:
        web.post('/api/sign-in', json={'key': make_key(hub.store, 'owner', 'owner')}).raise_for_status()
        yield web


def move(web: TestClient, project: str, id: str, before: str = '') -> None:
    web.post(f'/api/projects/{project}/screens/{id}/move', json={'before': before}).raise_for_status()


def test_the_order_holds_after_a_reload_and_on_a_second_device(
    hub: Hub, project: str, other: TestClient
) -> None:
    make(hub.store, project, 'a', 'b', 'c', 'd')
    move(hub.web, project, 'd', 'a')
    move(hub.web, project, 'b')  # last
    assert order(hub.web, project) == order(other, project) == ['d', 'a', 'c', 'b']
    move(other, project, 'c', 'd')
    assert order(hub.web, project) == ['c', 'd', 'a', 'b']


def test_two_people_who_change_the_order_at_once_lose_nothing(
    hub: Hub, project: str, other: TestClient
) -> None:
    make(hub.store, project, 'a', 'b', 'c', 'd', 'e')
    seen = order(hub.web, project)  # both look at the same order, then each moves one page
    assert order(other, project) == seen
    move(hub.web, project, 'e', 'a')
    move(other, project, 'b')
    assert order(hub.web, project) == ['e', 'a', 'c', 'd', 'b']


def test_a_new_page_comes_last_and_the_order_never_changes_by_itself(store: Store, project: str) -> None:
    make(store, project, 'a', 'b', 'c')
    screens.move(store, OWNER, project, 'c', 'a')
    make(store, project, 'd')
    make(store, project, 'a')  # changed by its agent: it keeps its place
    screens.put_entry(store, AGENT, project, 'b', {'n': 1})
    assert order_of(store, project) == ['c', 'a', 'b', 'd']


def order_of(store: Store, project: str) -> list[str]:
    return [one['id'] for one in screens.every(store, OWNER, project) if not one.get('standard')]


def test_pages_moved_often_keep_their_order(store: Store, project: str) -> None:
    make(store, project, 'a', 'b', 'c')
    for _ in range(80):  # always into the same gap, more often than numbers halve
        screens.move(store, OWNER, project, 'c', 'b')
        screens.move(store, OWNER, project, 'b', 'c')
    assert order_of(store, project) == ['a', 'b', 'c']
    screens.move(store, OWNER, project, 'c', 'c')
    assert order_of(store, project) == ['a', 'b', 'c']


def test_a_page_of_a_ticket_steps_back_when_it_is_done_and_comes_back_when_it_opens_again(
    store: Store, project: str
) -> None:
    tickets_write.add(store, OWNER, project, 'Paint', key='T-1')
    tickets_write.add(store, OWNER, project, 'Sand', key='T-2')
    make(store, project, 'fee', ticket='T-1')
    make(store, project, 'sand', ticket='T-2')
    make(store, project, 'stays')
    assert finished(store, project) == []
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    tickets_move.move(store, OWNER, project, 'T-2', 'dropped')
    assert finished(store, project) == ['fee', 'sand']
    assert order_of(store, project) == ['fee', 'sand', 'stays']  # nothing is removed
    tickets_move.move(store, OWNER, project, 'T-1', 'ready')
    assert finished(store, project) == ['sand']


def test_the_owners_choice_to_put_it_back_holds(hub: Hub, project: str) -> None:
    tickets_write.add(hub.store, OWNER, project, 'Paint', key='T-1')
    make(hub.store, project, 'fee', ticket='T-1')
    tickets_move.move(hub.store, OWNER, project, 'T-1', 'done')
    api = f'/api/projects/{project}/screens/fee/stays'
    hub.web.post(api, json={'stays': True}).raise_for_status()
    make(hub.store, project, 'fee')  # its agent changes it again
    tickets_move.move(hub.store, OWNER, project, 'T-1', 'ready')
    tickets_move.move(hub.store, OWNER, project, 'T-1', 'done')
    assert finished(hub.store, project) == []
    hub.web.post(api, json={'stays': False}).raise_for_status()
    assert finished(hub.store, project) == ['fee']


def test_a_page_is_for_a_ticket_of_its_project_or_there_to_stay(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='T-9'):
        make(store, project, 'fee', ticket='T-9')
    tickets_write.add(store, OWNER, project, 'Paint', key='T-1')
    make(store, project, 'fee', ticket='T-1')
    make(store, project, 'fee')  # without a ticket it keeps the one it had
    assert screens.every(store, OWNER, project)[1]['ticket'] == 'T-1'
    make(store, project, 'fee', ticket='')
    assert screens.every(store, OWNER, project)[1]['ticket'] == ''


def test_the_tool_says_which_pages_there_are_and_refuses_none_for_their_number(
    hub: Hub, project: str
) -> None:
    def save(id: str) -> str:
        return tool(hub, 'save_screen', id=id, title=id.title(), content=PAGE)['result']

    assert save('first') == 'The screen First is there.'
    for n in range(30):
        save(f'page-{n}')
    said = save('another')
    assert said.startswith('The screen Another is there, beside 31 other pages: First, Page-0, Page-1,')
    assert 'add it to that one' in said
    assert save('first') == 'The screen First is there.'  # a change to one that is there
