"""A link whose id holds a slash is removed like any other: the id is the rest of the address."""

from urllib.parse import quote

from conftest import Hub

from kairos import screens
from kairos.who import OWNER


def test_a_link_whose_id_holds_a_slash_is_removed_on_the_page(hub: Hub, project: str) -> None:
    api = f'/api/projects/{project}/screens/links'
    link_id = 'https://a.example/docs/one'
    screens.put_entry(hub.store, OWNER, project, 'links', {'title': 'A', 'link': link_id}, link_id)
    hub.web.delete(f'{api}/entries/{quote(link_id, safe="")}').raise_for_status()
    assert hub.web.get(api).json()['entries'] == []
