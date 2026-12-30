"""Needs: a machine says what words it has, a ticket says what it needs, and work starts where all are."""

import platform
import stat
from pathlib import Path

import pytest
from conftest import Hub

from kairos import PROTOCOL, needs, projects, tickets_write
from kairos.errors import Refused
from kairos.floor import board, machines, place, sessions, shared
from kairos.store import Store
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 1, 'has': ['linux', 'xcodebuild']}
PLAIN = {'name': 'Plain', 'agents': ['claude-code'], 'room': 1, 'has': ['linux']}
OLD = {'name': 'Old', 'agents': ['claude-code'], 'room': 1}  # a runner from before needs: it says no `has`


def ticket(store: Store, project: str, key: str, **fields: object) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key=key, state='ready', **fields)


def where(store: Store, id: str) -> str:
    return shared.session(store, id)['machine']


def test_a_ticket_starts_only_on_the_machine_that_has_its_program(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=['xcodebuild'])
    one = sessions.start(store, OWNER, project, 'T-1')
    assert where(store, one['id']) == 'box'


def test_a_ticket_waits_with_a_sentence_while_the_machine_that_has_it_is_full(
    store: Store, project: str
) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=['xcodebuild'])
    ticket(store, project, 'T-2', needs=['xcodebuild'])
    sessions.start(store, OWNER, project, 'T-1')
    with pytest.raises(
        Refused, match='Waits for Box: it needs xcodebuild, and its one place there is taken'
    ) as full:
        sessions.start(store, OWNER, project, 'T-2')
    assert 'the ticket can start when' not in str(full.value)


def test_a_ticket_waits_with_a_sentence_while_the_machine_that_has_it_is_off(
    store: Store, project: str
) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    store.set('machines', {'id': 'box'}, seen=0)  # it has not reported for a long time
    ticket(store, project, 'T-1', needs=['xcodebuild'])
    with pytest.raises(Refused, match='No machine that is on has xcodebuild'):
        sessions.start(store, OWNER, project, 'T-1')


def test_a_named_machine_without_the_program_is_refused(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=['xcodebuild'])
    with pytest.raises(Refused, match='Plain does not have xcodebuild'):
        sessions.start(store, OWNER, project, 'T-1', machine='plain')


def reports(store: Store, id: str, told: dict[str, object]) -> None:
    """A machine reports, and the hub's answer names the words in use, as the runner's route does it."""
    sessions.report(store, id, told)
    machines.ask_words(store, id)


def asked(store: Store, project: str) -> list[str]:
    place.tell_needs(store)
    return [
        a['ticket'] for a in store.all("SELECT * FROM asks WHERE project = ? AND says = 'needs'", project)
    ]


def why(store: Store, project: str) -> str:
    return board.board(store, OWNER, project)[0]['why']['text']


def test_a_new_word_is_asked_of_the_machines_before_the_owner_is_asked(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    for id, told in (('box', BOX), ('plain', PLAIN)):
        reports(store, id, told)
    ticket(store, project, 'T-1', needs=['docker'])
    being_asked = 'The machines are being asked whether they have docker'
    assert asked(store, project) == [] and being_asked in why(store, project)
    for id, told in (('box', BOX), ('plain', PLAIN)):  # these answer the words of before; now they hear it
        reports(store, id, told)
    assert asked(store, project) == [] and being_asked in why(store, project)
    reports(store, 'box', BOX)  # it answered; Plain did not yet
    assert asked(store, project) == [] and being_asked in why(store, project)
    reports(store, 'plain', PLAIN)
    assert asked(store, project) == ['T-1'] and 'No machine has docker' in why(store, project)


def test_a_machine_that_has_the_new_word_gives_no_question(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    ticket(store, project, 'T-1', needs=['docker'])
    reports(store, 'box', BOX)
    assert asked(store, project) == []
    reports(store, 'box', {**BOX, 'has': ['linux', 'docker']})
    assert asked(store, project) == []
    assert 'being asked' not in why(store, project) and 'No machine' not in why(store, project)


def test_a_runner_that_starts_again_is_asked_again(store: Store, project: str) -> None:
    """It knows no words when it starts, so its first report says nothing of them."""
    has = {**BOX, 'has': ['linux', 'docker']}
    sessions.hello(store, 'box', BOX)
    ticket(store, project, 'T-1', needs=['docker'])
    reports(store, 'box', has)
    sessions.hello(store, 'box', {**BOX, 'has': []})
    assert asked(store, project) == []
    reports(store, 'box', {**BOX, 'has': []})
    assert asked(store, project) == []
    reports(store, 'box', has)
    assert asked(store, project) == []


def test_a_question_that_stands_is_not_taken_away_because_a_machine_is_asked_again(
    store: Store, project: str
) -> None:
    """It is asked once: taken away for a runner that starts again, it would never come back."""
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=['docker'])
    reports(store, 'plain', PLAIN)
    reports(store, 'plain', PLAIN)
    assert asked(store, project) == ['T-1']
    sessions.hello(store, 'plain', PLAIN)
    assert asked(store, project) == ['T-1']


def test_a_machine_that_is_off_is_not_waited_for(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=['docker'])
    store.set('machines', {'id': 'box'}, seen=0)
    reports(store, 'plain', PLAIN)
    reports(store, 'plain', PLAIN)
    assert asked(store, project) == ['T-1']


def test_the_runners_route_asks_the_words_and_the_page_is_not_sent_them(
    hub: Hub, store: Store, project: str
) -> None:
    ticket(store, project, 'T-1', needs=['docker'])
    told = {**PLAIN, 'protocol': PROTOCOL}
    key = hub.key('machine', 'plain')
    hub.web.post('/api/runner/hello', json=told, headers=key).raise_for_status()
    assert hub.web.post('/api/runner/report', json=told, headers=key).json()['words'] == [
        'chromium', 'docker', 'xcodebuild',  # and those of the catalogue of jobs
    ]  # fmt: skip
    assert asked(store, project) == []
    hub.web.post('/api/runner/report', json=told, headers=key).raise_for_status()
    assert asked(store, project) == ['T-1']
    assert not {'words_asked', 'words_answered'} & set(machines.machines_for(store, OWNER)[0])


def test_when_no_machine_has_it_the_ticket_says_so(store: Store, project: str) -> None:
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=['docker'])
    reports(store, 'plain', PLAIN)
    reports(store, 'plain', PLAIN)
    with pytest.raises(Refused, match='No machine has docker'):
        sessions.start(store, OWNER, project, 'T-1')


def test_the_owner_is_told_once_when_no_machine_has_it(store: Store, project: str) -> None:
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=['docker'])
    reports(store, 'plain', PLAIN)
    reports(store, 'plain', PLAIN)
    place.tell_needs(store)
    place.tell_needs(store)
    asked = store.all("SELECT * FROM asks WHERE project = ? AND says = 'needs'", project)
    assert [row['ticket'] for row in asked] == ['T-1']
    sessions.hello(
        store, 'plain', {**PLAIN, 'has': ['linux', 'docker']}
    )  # a machine gets it: the question goes
    place.tell_needs(store)
    assert store.all("SELECT * FROM asks WHERE project = ? AND says = 'needs'", project) == []


@pytest.mark.parametrize(
    ('words', 'said', 'advice'),
    [
        (
            ['docker'],
            'T-1 needs docker, and no machine has it. Nothing starts on it until one has.',
            'Until a machine has it,',
        ),
        (
            ['docker', 'node'],
            'T-1 needs docker and node, and no machine has all of them. Nothing starts on it until one has.',
            'Until a machine has all of them,',
        ),
    ],
)
def test_the_question_reads_well_with_one_need_and_with_two(
    store: Store, project: str, words: list[str], said: str, advice: str
) -> None:
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=words)
    reports(store, 'plain', PLAIN)
    reports(store, 'plain', PLAIN)
    assert asked(store, project) == ['T-1']
    (row,) = store.all("SELECT * FROM asks WHERE says = 'needs'")
    assert row['question'] == said
    assert advice in row['advice']


@pytest.mark.parametrize(('words', 'said'), [(['docker'], 'docker'), (['docker', 'node'], 'docker and node')])
def test_an_open_question_with_the_words_of_before_stays_and_is_not_asked_twice(
    store: Store, project: str, words: list[str], said: str
) -> None:
    """A need is told once, so a question taken away for its old words would never come back."""
    sessions.hello(store, 'plain', PLAIN)
    ticket(store, project, 'T-1', needs=words)
    reports(store, 'plain', PLAIN)
    reports(store, 'plain', PLAIN)
    assert asked(store, project) == ['T-1']
    (row,) = store.all("SELECT id FROM asks WHERE says = 'needs'")
    old = f'T-1 needs {said}, and no machine has all of them. Nothing starts on it until one does.'
    store.set('asks', {'id': row['id']}, question=old)
    assert asked(store, project) == ['T-1']
    (still,) = store.all("SELECT id, question FROM asks WHERE says = 'needs'")
    assert (still['id'], still['question']) == (row['id'], old)
    sessions.hello(store, 'plain', {**PLAIN, 'has': ['linux', *words]})  # it goes as any other does
    assert asked(store, project) == []


def test_a_ticket_without_needs_starts_on_a_runner_from_before_needs(store: Store, project: str) -> None:
    sessions.hello(store, 'old', OLD)
    ticket(store, project, 'T-1')
    one = sessions.start(store, OWNER, project, 'T-1')
    assert where(store, one['id']) == 'old'


def test_a_runner_from_before_needs_gets_no_ticket_that_needs_a_word(store: Store, project: str) -> None:
    sessions.hello(store, 'old', OLD)
    ticket(store, project, 'T-1', needs=['linux'])
    with pytest.raises(Refused, match='No machine has linux'):
        sessions.start(store, OWNER, project, 'T-1')


def test_an_area_gives_its_needs_to_its_tickets(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'plain', PLAIN)
    projects.update(store, OWNER, project, settings={'areas': {'ios': ['xcodebuild']}})
    ticket(store, project, 'T-1', area='ios')
    ticket(store, project, 'T-2', area='ios', needs=['linux'])  # its own needs take the area's place
    one = sessions.start(store, OWNER, project, 'T-1')  # from the area: only box has xcodebuild
    assert where(store, one['id']) == 'box'
    two = sessions.start(store, OWNER, project, 'T-2')  # box is full, but this one needs only linux
    assert where(store, two['id']) == 'plain'


def test_the_hub_says_which_words_are_in_use(store: Store, project: str) -> None:
    projects.update(store, OWNER, project, settings={'areas': {'ios': ['xcodebuild']}})
    ticket(store, project, 'T-1', needs=['docker'])
    assert needs.in_use(store) == ['docker', 'xcodebuild']


@pytest.mark.parametrize('word', ['../evil', 'a/b', ' sh', '', 'x' * 80, 'two words'])
def test_a_word_that_is_not_a_plain_name_is_refused(store: Store, project: str, word: str) -> None:
    with pytest.raises(Refused):
        ticket(store, project, 'T-1', needs=[word])
    with pytest.raises(Refused):
        projects.update(store, OWNER, project, settings={'areas': {'ios': [word]}})


def test_the_runner_says_what_it_has_and_never_runs_a_program(tmp_path: Path) -> None:
    marker = tmp_path / 'ran'
    program = tmp_path / 'fakeprog'
    program.write_text(f'#!/bin/sh\ntouch {marker}\n')
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    path = str(tmp_path)
    words = ['fakeprog', 'missingprog', '../fakeprog', 'Bad Word', 'linux']
    has = needs.has(words, {'PATH': path})
    system = needs.system_word()
    assert 'fakeprog' in has and 'missingprog' not in has and '../fakeprog' not in has
    assert ('linux' in has) == (system == 'linux')
    assert not marker.exists()


def test_the_runner_looks_on_the_path_its_sessions_get(tmp_path: Path) -> None:
    program = tmp_path / 'onlyhere'
    program.write_text('#!/bin/sh\n')
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    assert 'onlyhere' not in needs.has(['onlyhere'], {'PATH': '/nonexistent'})
    assert 'onlyhere' in needs.has(['onlyhere'], {'PATH': str(tmp_path)})


def test_a_machine_may_answer_every_word_the_factory_asks(store: Store, project: str) -> None:
    many = [f'tool{n}' for n in range(needs.TOTAL)]
    sessions.hello(store, 'box', {**BOX, 'has': many})  # refused for its size, it would go dark
    assert machines.machines(store)[0]['report']['has'] == many


def test_the_runner_takes_only_plain_words_from_the_factory() -> None:
    from kairos.runner.run import _words_of

    assert _words_of({'words': ['linux', '../x', 3, 'docker']}) == ['linux', 'docker']
    assert _words_of({}) == []  # a factory from before needs says none


@pytest.mark.parametrize(('system', 'reported'), [('Linux', 'linux'), ('Darwin', 'macos')])
def test_a_runner_reports_its_system_as_a_need(
    monkeypatch: pytest.MonkeyPatch, system: str, reported: str
) -> None:
    monkeypatch.setattr(platform, 'system', lambda: system)
    assert needs.has(['linux', 'macos', 'xcodebuild'], {'PATH': ''}) == [reported]


def test_a_ticket_that_needs_linux_starts_only_on_the_linux_runner(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    words = ['linux', 'macos']  # the factory names both: each runner says which it is
    monkeypatch.setattr(platform, 'system', lambda: 'Linux')
    sessions.hello(store, 'lin', {**PLAIN, 'has': needs.has(words, {'PATH': ''})})
    monkeypatch.setattr(platform, 'system', lambda: 'Darwin')
    sessions.hello(store, 'mac', {**PLAIN, 'name': 'Mac', 'has': needs.has(words, {'PATH': ''})})
    ticket(store, project, 'T-1', needs=['linux'])
    one = sessions.start(store, OWNER, project, 'T-1')
    assert where(store, one['id']) == 'lin'
