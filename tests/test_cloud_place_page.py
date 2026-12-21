"""The settings page's choice of where an agent runs: the places a machine reports, what each choice saves,
and what is shown for a choice that is saved. The page's code runs in Node, as the browser runs it."""

import json
import subprocess

from kairos.hub import WEB

CODE = (WEB / 'js' / 'places.js').read_text()
PLACE = "Claude's cloud"
BOX = {
    'id': 'box',
    'name': 'Box',
    'on': True,
    'report': {
        'agents': ['claude-code', 'claude-cloud'],
        'where': {'claude-code': {'far': False, 'place': ''}, 'claude-cloud': {'far': True, 'place': PLACE}},
    },
}
MAC = {
    'id': 'mac',
    'name': 'Mac',
    'on': True,
    'report': {'agents': ['claude-code'], 'where': {'claude-code': {'far': False, 'place': ''}}},
}
OLD = {
    'id': 'old',
    'name': 'Old',
    'on': False,
    'report': {
        'agents': ['claude-code', 'claude-cloud'],
        'where': {'claude-cloud': {'far': True, 'place': PLACE}},
    },
}
EVERY = [BOX, MAC, OLD]
WORKER = 'runsOn(machines, { project: false, lead: false })'  # the choices for one agent
PROJECT = 'runsOn(machines, { project: true, lead: false })'  # the choices for the whole project


def page(ask: str, machines: list = EVERY) -> object:
    """What `ask` gives in the page's own code, with the machines as an array."""
    program = f'{CODE}\nconst machines = {json.dumps(machines)};\nconsole.log(JSON.stringify({ask}));'
    node = ['node', '--input-type=module']
    return json.loads(subprocess.run(node, input=program, capture_output=True, text=True, check=True).stdout)


def test_runs_on_for_an_agent_offers_each_machine_and_each_place_outside_one() -> None:
    values = page(f'{WORKER}.map((o) => o.value)')
    assert values == ['', 'box', 'box|claude-cloud', 'mac', 'old', 'old|claude-cloud']


def test_the_place_says_through_which_machine_and_that_a_machine_off_says_so() -> None:
    labels = page(f'{WORKER}.map((o) => o.label)')
    assert labels == [
        'As the project',
        'Box',
        f'{PLACE}, through Box',
        'Mac',
        'Old (off)',
        f'{PLACE}, through Old (off)',
    ]


def test_for_the_whole_project_the_place_is_also_through_any_that_is_on() -> None:
    last = page(f'{PROJECT}.at(-1)')
    assert last == {
        'value': '|claude-cloud',
        'machine': '',
        'agent': 'claude-cloud',
        'label': f'{PLACE}, through any that is on',
    }


def test_the_orchestrator_is_offered_no_place_outside_its_machine() -> None:
    values = page('runsOn(machines, { project: true, lead: true }).map((o) => o.value)')
    assert values == ['', 'box', 'mac', 'old']


def test_a_choice_of_a_place_saves_the_machine_and_the_agent() -> None:
    far = page(f"chosen(machines, {WORKER}[2], {{ machine: 'mac', agent: '' }}, false)")
    assert far == {'machine': 'box', 'agent': 'claude-cloud'}
    # A place of the machine that was chosen before does not stay when another machine is chosen.
    local = page(f"chosen(machines, {WORKER}[3], {{ machine: 'box', agent: 'claude-cloud' }}, false)")
    assert local == {'machine': 'mac', 'agent': ''}
    # For the whole project the machine it moves to gives a program of its own.
    moved = page(f"chosen(machines, {PROJECT}[3], {{ machine: 'box', agent: 'claude-cloud' }}, true)")
    assert moved == {'machine': 'mac', 'agent': 'claude-code'}
    # A program that works on the machine itself stays with a machine chosen alone.
    kept = page(f"chosen(machines, {WORKER}[3], {{ machine: '', agent: 'claude-code' }}, false)")
    assert kept == {'machine': 'mac', 'agent': 'claude-code'}


def test_a_saved_place_shows_as_it_was_saved_and_is_not_lost_when_its_machine_is_off_or_gone() -> None:
    assert page("valueOf(machines, 'box', 'claude-cloud')") == 'box|claude-cloud'
    assert page("valueOf(machines, 'old', 'claude-cloud')") == 'old|claude-cloud'
    assert page("labelOf(machines, 'old', 'claude-cloud', false)") == f'{PLACE}, through Old (off)'
    assert page("valueOf(machines, 'box', 'claude-code')") == 'box'  # a program on the machine is the machine
    assert page("labelOf(machines, 'gone', '', false)") == 'gone (not offered now)'


def test_a_place_the_machine_no_longer_reports_stays_visible_with_its_program() -> None:
    no_place = [{**MAC, 'report': {'agents': ['claude-code'], 'where': {}}}]
    assert page("valueOf(machines, 'mac', 'claude-cloud')", no_place) == 'mac|claude-cloud'
    label = page("labelOf(machines, 'mac', 'claude-cloud', false)", no_place)
    assert label == 'Mac, with a program that is not offered now'


def test_a_runner_that_reports_no_places_gives_only_its_machines() -> None:
    old = [{**MAC, 'report': {'agents': ['claude-code']}}]
    assert page(f'{PROJECT}.map((o) => o.value)', old) == ['', 'mac']
    assert page("valueOf(machines, 'mac', 'claude-code')", old) == 'mac'


def test_works_with_lists_only_programs_that_work_on_the_machine_itself() -> None:
    assert page("worksWith(machines, 'box')") == ['claude-code']  # the place is no program on the machine
    two = [{**MAC, 'report': {'agents': ['claude-code', 'other']}}]
    assert page("worksWith(machines, 'mac')", two) == ['claude-code', 'other']


def test_the_one_sentence_says_that_a_place_takes_a_place_and_has_none_of_the_tools() -> None:
    assert page("farNote(machines, 'box', 'claude-cloud')") == (
        "Claude's cloud takes a place on Box and has none of the factory's tools."
    )
    assert page("farNote(machines, 'box', 'claude-code')") == ''
