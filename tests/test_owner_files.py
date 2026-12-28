"""A branch that changes a file the owner named waits for the owner's yes before its landing, and the yes
counts for that commit only (KAI-318). The question names the files; a branch that changes none goes on.
Each rule is held by a test that fails without it.
"""

import pytest

from kairos import PROTOCOL, asks, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs, phases, sessions
from kairos.runner.run import without_files
from kairos.store import Store, now
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
ALLOWS = ['github.com/someone/*']
STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'checking', 'title': 'Checking', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
LAND = {
    'kind': 'command',
    'command': 'make land',
    'minutes': 30,
    'where': 'ticket',
    'branch': '',
    'to': 'main',
    'one_at_a_time': False,
}
FLOW = {'checking': {'steps': [LAND], 'back': 'building'}}


def _machine(store: Store) -> None:
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS})


def _flow(store: Store, owner_files: list[str]) -> None:
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES,
            'coordinator': True,
            'phases': FLOW,
            'workers': {'building': 'builder'},
            'lands': False,
            'owner_files': owner_files,
        },
    )


def _ticket(store: Store, key: str = 'T-1') -> None:
    tickets_write.add(store, OWNER, 'thing', key, key=key, state='checking')
    store.set('tickets', {'project': 'thing', 'key': key}, branch=f'story/{key}')


def _head(store: Store, commit: str, files: list[str], subject: str = 'Change the gate') -> None:
    """The box has seen the ticket's branch at this commit, which changes these files against main."""
    store.put(
        'branches',
        ('project', 'machine', 'name'),
        project='thing',
        machine='box',
        name='story/T-1',
        data={'commit': commit, 'at': 1, 'ahead': 1, 'files': files, 'subject': subject},
        seen=now(),
    )


def _asks(store: Store) -> list[dict[str, object]]:
    return store.all("SELECT * FROM asks WHERE ticket = 'T-1' ORDER BY rowid")


def _landings(store: Store) -> list[dict[str, object]]:
    return [row for row in store.all("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid")]


def _finish_landing(store: Store, outcome: str) -> None:
    """The box hands in the outcome of the landing it was given, on the commit that was given to it."""
    (taken,) = [one for one in jobs.take(store, 'box') if one['kind'] == 'command']
    result = {'outcome': outcome, 'sentence': f'The command {outcome}.', 'output': '', 'commit': 'c1'}
    jobs.finished(store, 'box', taken['id'], result=result)


def _answer(store: Store, text: str) -> None:
    (row,) = store.all("SELECT id FROM asks WHERE ticket = 'T-1' AND answered IS NULL")
    asks.answer(store, OWNER, row['id'], text)


def _state(store: Store) -> str:
    return tickets.get(store, 'thing', 'T-1')['state']


def test_a_branch_that_changes_a_named_file_waits_for_the_owner_and_shows_the_change(
    store: Store, project: str
) -> None:
    _machine(store)
    _flow(store, ['Makefile'])
    _ticket(store)
    _head(store, 'c1', ['Makefile', 'src/gate.py'])
    phases.tick(store)
    assert _landings(store) == []  # the landing did not start
    (ask,) = _asks(store)
    assert 'Makefile' in ask['question']
    assert 'Makefile' in ask['advice'] and 'Change the gate' in ask['advice']  # the change is shown
    assert ask['options'] == ['Yes', 'No']


def test_a_branch_that_changes_no_named_file_goes_on_to_its_landing(store: Store, project: str) -> None:
    _machine(store)
    _flow(store, ['Makefile'])
    _ticket(store)
    _head(store, 'c1', ['src/gate.py'])
    phases.tick(store)
    assert _asks(store) == []  # nobody is asked
    assert len(_landings(store)) == 1  # the landing runs on the box


def test_a_commit_whose_files_were_left_out_of_the_report_waits_and_asks_nobody(
    store: Store, project: str
) -> None:
    """A machine whose report is too large sends its branches without their files. That is not a branch that
    changes none: the landing waits, and nobody is asked about a change that is not known."""
    _machine(store)
    _flow(store, ['Makefile'])
    _ticket(store)
    full = {
        'thing': [
            {
                'name': 'story/T-1',
                'commit': 'c1',
                'at': 1,
                'ahead': 1,
                'files': ['Makefile'],
                'subject': 'Change the gate',
            }
        ]
    }
    sessions.report(store, 'box', {'branches': without_files(full)})  # as the runner sends it when too large
    phases.tick(store)
    assert _landings(store) == []  # the landing did not start
    assert _asks(store) == []  # nobody is asked a question about nothing


def test_a_project_that_names_no_file_asks_nobody(store: Store, project: str) -> None:
    _machine(store)
    _flow(store, [])
    _ticket(store)
    _head(store, 'c1', ['Makefile'])
    phases.tick(store)
    assert _asks(store) == []
    assert len(_landings(store)) == 1


def test_a_yes_lets_the_landing_go_on_and_counts_for_that_commit_only(store: Store, project: str) -> None:
    _machine(store)
    _flow(store, ['Makefile'])
    _ticket(store)
    _head(store, 'c1', ['Makefile'])
    phases.tick(store)
    _answer(store, 'Yes')
    phases.tick(store)
    assert len(_landings(store)) == 1  # the yes on c1 let it go on
    _finish_landing(store, 'success')  # the landing of c1 is over

    # A new commit that changes the same file: the yes on c1 does not count for it; the owner is asked again.
    _head(store, 'c2', ['Makefile'])
    phases.tick(store)
    assert len(_landings(store)) == 1  # nothing lands on c2 before its own yes
    assert len(_asks(store)) == 2
    assert _state(store) == 'checking'


def test_a_no_sends_the_ticket_back_once_and_the_landing_does_not_run(store: Store, project: str) -> None:
    _machine(store)
    _flow(store, ['Makefile'])
    _ticket(store)
    _head(store, 'c1', ['Makefile'])
    phases.tick(store)
    with pytest.raises(Refused, match='in a few words why'):  # whoever repairs it has nothing to go on with
        _answer(store, 'No')
    _answer(store, 'no: leave the gate\nas it is')
    phases.tick(store)
    assert _state(store) == 'building'  # sent back, as a failed step is
    (moved,) = store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")
    assert 'They said: leave the gate\nas it is' in moved['text']  # with the owner's words
    assert _landings(store) == []
    phases.tick(store)  # the same commit is not judged again, and nothing is asked twice
    assert len(_asks(store)) == 1
    assert _state(store) == 'building'


def test_a_no_from_before_it_had_words_still_sends_the_ticket_back(store: Store, project: str) -> None:
    _machine(store)
    _flow(store, ['Makefile'])
    _ticket(store)
    _head(store, 'c1', ['Makefile'])
    phases.tick(store)
    store.run("UPDATE asks SET worded = '', answer = 'No', answered = 1 WHERE ticket = 'T-1'")
    phases.tick(store)
    assert _state(store) == 'building'
