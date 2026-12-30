"""A report that a start failed, that comes after the session was heard at work, does not end that session."""

from kairos import __version__
from kairos.floor import jobs as floor_jobs
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.store import Store
from kairos.tickets_write import add
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'runner': __version__}


def test_a_late_failed_start_does_not_end_a_session_at_work(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    add(store, OWNER, project, 'Paint', key='T-1')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    (start,) = [job for job in floor_jobs.take(store, 'box') if job['kind'] == 'start']
    floor_sessions.heard(store, 'box', id, {'state': 'working'})  # the program is at work
    floor_jobs.finished(store, 'box', start['id'], 'no network')  # the report of the start comes late
    assert shared.session(store, id)['state'] == 'working'
    told = store.all("SELECT text FROM session_log WHERE session = ? AND kind = 'trouble'", id)
    assert [row['text'] for row in told] == ['no network']
