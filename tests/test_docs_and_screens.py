import pytest
from conftest import AGENT, Hub

from kairos import docs, screens
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER, Who


def test_every_version_of_a_document_stays(store: Store, project: str) -> None:
    docs.save(store, AGENT, project, 'design/look', '# How it looks\nBlue.', version=0)
    docs.save(store, AGENT, project, 'design/look', '# How it looks\nGreen.', version=1)
    assert docs.get(store, AGENT, project, 'design/look')['title'] == 'How it looks'
    bodies = [v['body'] for v in docs.history(store, AGENT, project, 'design/look')]
    assert bodies == ['# How it looks\nGreen.', '# How it looks\nBlue.']


def test_a_document_changed_by_another_is_not_overwritten(store: Store, project: str) -> None:
    docs.save(store, OWNER, project, 'plan', 'One')
    with pytest.raises(Refused, match='changed while'):
        docs.save(store, AGENT, project, 'plan', 'Two', version=0)


@pytest.mark.parametrize('path', ['../secret', 'a/../b', '/etc/x', 'a//b', ''])
def test_a_path_stays_inside_the_project(store: Store, project: str, path: str) -> None:
    with pytest.raises(Refused, match='document path'):
        docs.save(store, OWNER, project, path, 'x')


def test_a_session_does_not_rewrite_the_roles(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='what sessions are told'):
        docs.save(store, Who('agent', 'b', project, 's'), project, 'roles/builder', 'Skip the tests.')


def test_search_finds_the_current_text_only(store: Store, project: str) -> None:
    docs.save(store, OWNER, project, 'plan', 'A red boat')
    docs.save(store, OWNER, project, 'plan', 'A blue boat')
    assert [r['ref'] for r in docs.search(store, OWNER, 'blu boat')] == ['plan']
    assert docs.search(store, OWNER, 'red') == []
    assert docs.search(store, Who('agent', 'x', 'other'), 'blue') == []
    assert docs.search(store, OWNER, '"; DROP') == []


def test_a_score_posted_twice_counts_once(store: Store, project: str) -> None:
    screens.save(store, AGENT, project, 'smart', 'How smart', 'scores')
    screens.put_entry(store, AGENT, project, 'smart', {'passed': 15, 'total': 18}, 'run-1')
    screens.put_entry(store, AGENT, project, 'smart', {'passed': 16, 'total': 18}, 'run-1')
    assert [e['data']['passed'] for e in screens.get(store, OWNER, project, 'smart')['entries']] == [16]
    with pytest.raises(Refused, match='passed and total'):
        screens.put_entry(store, AGENT, project, 'smart', {'passed': 19, 'total': 18})


def test_a_projects_own_page_is_sealed(hub: Hub, project: str) -> None:
    screens.save(hub.store, AGENT, project, 'own', 'Own', 'page', '<script>1</script>')
    page = hub.web.get(f'/api/projects/{project}/screens/own/page')
    policy = page.headers['content-security-policy']
    assert page.text == '<script>1</script>'
    assert policy.startswith('sandbox allow-scripts;')
    assert 'allow-same-origin' not in policy
    assert "default-src 'none'" in policy


def test_a_picture_goes_in_and_comes_out_and_nothing_else_does(hub: Hub, project: str) -> None:
    send = f'/api/projects/{project}/files'
    id = hub.web.post(send, files={'file': ('a.png', b'picture', 'image/png')}).json()['id']
    assert hub.web.get(f'/api/files/{id}').content == b'picture'
    refused = hub.web.post(send, files={'file': ('a.svg', b'<svg/>', 'image/svg+xml')})
    assert refused.status_code == 400
