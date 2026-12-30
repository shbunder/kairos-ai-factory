"""A state the owner cleared on purpose is kept as '' (nobody works there). Its tickets are not work that
only one machine can do, so they keep no machine: the machine they need is free for other work."""

from kairos import projects, tickets_write
from kairos.floor import sessions
from kairos.store import Store
from kairos.who import OWNER

ROOM = {'name': 'Mac', 'agents': ['claude-code'], 'room': 2, 'has': ['linux', 'xcodebuild']}
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 1, 'has': ['linux']}


def test_a_cleared_state_keeps_no_machine_for_its_tickets(store: Store, project: str) -> None:
    sessions.hello(store, 'mac', ROOM)
    sessions.hello(store, 'box', BOX)
    workers = projects.get(store, project)['settings']['workers']
    projects.update(store, OWNER, project, settings={'workers': {**workers, 'built': ''}})
    assert projects.get(store, project)['settings']['workers']['built'] == ''  # stored as nobody, not dropped

    tickets_write.add(store, OWNER, project, 'Work', key='T-2', state='built', needs=['xcodebuild'])
    tickets_write.add(store, OWNER, project, 'Work', key='T-1', state='ready')
    # Without the rule the Mac is kept for T-2, which nobody works on; the Box is then the only place for T-1.
    assert sessions.start(store, OWNER, project, 'T-1')['machine'] == 'mac'
