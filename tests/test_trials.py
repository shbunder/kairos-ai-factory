"""A session that nobody opened for the factory leaves no row: a trial in a scratch folder is not a session of
the factory. A session that has a project, a ticket, or a row from before stays on the board."""

from conftest import REPO

from kairos.floor import sessions as floor_sessions
from kairos.store import Store

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def test_a_session_with_no_project_ticket_or_earlier_row_leaves_no_row(store: Store) -> None:
    trial = {'id': 'trial', 'state': 'working', 'folder': '/tmp/trial-folder', 'repo': ''}

    floor_sessions.report(store, 'box', {**BOX, 'sessions': [trial]})

    assert store.one('SELECT id FROM sessions WHERE id = ?', 'trial') is None


def test_a_session_in_a_project_repository_leaves_a_row(store: Store, project: str) -> None:
    opened = {'id': 'opened', 'state': 'working', 'folder': '/tmp/thing', 'repo': REPO}

    floor_sessions.report(store, 'box', {**BOX, 'sessions': [opened]})

    assert store.one('SELECT project FROM sessions WHERE id = ?', 'opened')['project'] == project


def test_a_session_with_an_earlier_row_keeps_it_when_it_tells_no_project(store: Store, project: str) -> None:
    floor_sessions.report(
        store, 'box', {**BOX, 'sessions': [{'id': 'kept', 'state': 'working', 'repo': REPO}]}
    )

    floor_sessions.report(store, 'box', {**BOX, 'sessions': [{'id': 'kept', 'state': 'idle', 'repo': ''}]})

    row = store.one('SELECT state, project FROM sessions WHERE id = ?', 'kept')
    assert row is not None and row['state'] == 'idle' and row['project'] == project
