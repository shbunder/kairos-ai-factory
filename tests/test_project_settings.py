"""What a project's settings may hold: the limits of a phase's command, of its steps and of the owner's files,
its states, its workers and its schedule. Each case gives one bad value the way the owner does, and asks for
the words of its own refusal: without that rule the value is taken, or something else speaks. Of a limit, the
last value inside is taken and kept, and the first one outside is refused."""

import re
from typing import Any

import pytest
from test_person_step import OWNERS, _checked_by, _set
from test_phase_steps import AGENT, COMMAND, FRESH, STATES

from kairos import projects
from kairos.errors import Refused
from kairos.store import Row, Store

pytestmark = pytest.mark.usefixtures('project')
NOT_A_BRANCH = 'not a branch'


def _kept(store: Store) -> Row:
    return projects.get(store, 'thing')['settings']


def _refused(words: str) -> Any:
    return pytest.raises(Refused, match=re.escape(words))


def _files(count: int) -> list[str]:
    return [f'docs/{number}.md' for number in range(count)]


@pytest.mark.parametrize(
    ('change', 'words'),
    [
        ({'command': ''}, 'The command of checking is text of 1 to 2000 characters.'),
        ({'command': ' '}, 'The command of checking is text of 1 to 2000 characters.'),
        ({'command': 'x' * 2001}, 'The command of checking is text of 1 to 2000 characters.'),
        ({'command': 7}, 'The command of checking is text of 1 to 2000 characters.'),
        ({'minutes': 0}, 'The time limit of the command of checking is whole minutes, from 1 to 720.'),
        ({'minutes': 721}, 'The time limit of the command of checking is whole minutes, from 1 to 720.'),
        ({'minutes': 1.5}, 'The time limit of the command of checking is whole minutes, from 1 to 720.'),
        ({'where': 'elsewhere'}, "runs in the ticket's branch (ticket), or in a fresh copy (fresh)."),
        ({'where': 'fresh'}, 'The command of checking runs in a fresh copy of a branch: name the branch.'),
        ({'where': 'fresh', 'branch': NOT_A_BRANCH}, 'runs in a fresh copy of a branch: name the branch.'),
        ({'where': 'ticket', 'branch': 'main'}, 'it names no branch to run in.'),
        ({'to': NOT_A_BRANCH}, 'The branch that the command of checking moves is the name of a branch'),
        ({'to': ['main']}, 'The branch that the command of checking moves is the name of a branch'),
        ({'one_at_a_time': 'yes'}, 'Whether one checking runs at a time is yes or no.'),
        ({'shell': 'zsh'}, 'A command step of checking has these settings only: '),
    ],
)
def test_a_command_with_a_bad_setting_is_refused(store: Store, change: Row, words: str) -> None:
    with _refused(words):
        _checked_by(store, {**COMMAND, **change})
    assert _kept(store)['phases'].get('checking') is None


@pytest.mark.parametrize(
    'step',
    [
        {**COMMAND, 'command': 'x'},
        {**COMMAND, 'command': 'x' * 2000},
        {**COMMAND, 'minutes': 1},
        {**COMMAND, 'minutes': 720},
        {**FRESH, 'to': 'main'},
    ],
)
def test_a_command_just_inside_its_limits_is_kept(store: Store, step: Row) -> None:
    _checked_by(store, step)
    assert _kept(store)['phases']['checking']['steps'] == [step]


@pytest.mark.parametrize(
    ('change', 'words'),
    [
        ({'who': 'owner'}, 'Who a step of checking asks is @owner, or @ and the id of a member.'),
        ({'who': 7}, 'Who a step of checking asks is @owner, or @ and the id of a member.'),
        ({'look': 'yes'}, 'Whether a step of checking is about how it looks is yes or no.'),
    ],
)
def test_a_person_step_with_a_bad_setting_is_refused(store: Store, change: Row, words: str) -> None:
    with _refused(words):
        _checked_by(store, {**OWNERS, **change})


def test_a_phase_with_a_setting_nobody_knows_is_refused(store: Store) -> None:
    steps = {'steps': [AGENT], 'back': 'building'}
    with _refused('The phase of building has these settings only: steps and back.'):
        _set(store, {'building': {**steps, 'colour': 'red'}})
    command = {name: value for name, value in COMMAND.items() if name != 'kind'}
    with _refused("A phase's command has these settings only: command, minutes, where, "):
        _set(store, {'building': steps, 'checking': {**command, 'back': 'building', 'colour': 'red'}})


def test_a_phase_has_from_1_to_10_steps(store: Store) -> None:
    for steps in ([], [AGENT] * 11, 'agent'):
        with _refused('The phase of building has from 1 to 10 steps, in order.'):
            _set(store, {'building': {'steps': steps, 'back': 'building'}})
    for count in (1, 10):
        _set(store, {'building': {'steps': [AGENT] * count, 'back': 'building'}})
        assert len(_kept(store)['phases']['building']['steps']) == count


@pytest.mark.parametrize(
    ('names', 'words'),
    [
        (_files(51), 'The files the owner names are a list of at most 50 paths.'),
        (['../secrets'], "'../secrets' is not a path in the repository"),
        (['docs/../../secrets'], "'docs/../../secrets' is not a path in the repository"),
        (['/etc/passwd'], "'/etc/passwd' is not a path in the repository"),
        ([7], '7 is not a path in the repository'),
        (['docs/'], "'docs/' is a file: write the path of the file itself."),
    ],
)
def test_owner_files_that_are_no_files_of_the_repository_are_refused(
    store: Store, names: list[Any], words: str
) -> None:
    with _refused(words):
        _set(store, {}, owner_files=names)
    assert _kept(store)['owner_files'] == []


def test_the_owner_names_up_to_50_files(store: Store) -> None:
    _set(store, {}, owner_files=_files(50))
    assert _kept(store)['owner_files'] == _files(50)


def test_states_have_an_id_of_their_own_and_fill_each_column(store: Store) -> None:
    with _refused('Two states have the same id.'):
        _set(store, {}, states=[*STATES, STATES[0]])
    for column in ('backlog', 'active', 'closed'):
        with _refused('A project needs at least one state in each column'):
            _set(store, {}, states=[state for state in STATES if state['column'] != column])


@pytest.mark.parametrize('name', ['schedule_lines', 'schedule_dollars'])
def test_the_schedule_settings_go_from_0_to_1000(store: Store, name: str) -> None:
    for number in (-1, 1001):
        with _refused('schedule_lines and schedule_dollars are whole numbers from 0 to 1000.'):
            _set(store, {}, **{name: number})
    for number in (1000, 0):
        _set(store, {}, **{name: number})
        assert _kept(store)[name] == number


def test_workers_holds_names(store: Store) -> None:
    with _refused('The setting workers holds names.'):
        _set(store, {}, workers={'building': 7})
