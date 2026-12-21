"""What the page says where work runs: an empty choice of "Runs on" says what it comes to,
and the Horae offers machines only, saying what its empty choice comes to. Node runs the page's code."""

import json
import subprocess

from kairos.hub import WEB

CODE = (WEB / 'js' / 'places.js').read_text()
BOX = {
    'id': 'box',
    'name': 'Box',
    'on': True,
    'report': {
        'agents': ['claude-code', 'claude-cloud'],
        'where': {
            'claude-code': {'far': False, 'place': ''},
            'claude-cloud': {'far': True, 'place': "Claude's cloud"},
        },
    },
}
MAC = {'id': 'mac', 'name': 'Mac', 'on': True, 'report': {'agents': ['claude-code']}}
EVERY = [BOX, MAC]


def page(ask: str, settings: dict | None = None) -> object:
    """What `ask` gives in the page's own code, with the machines and the project's settings."""
    program = (
        f'{CODE}\nconst machines = {json.dumps(EVERY)};\nconst settings = {json.dumps(settings or {})};\n'
        f'console.log(JSON.stringify({ask}));'
    )
    node = ['node', '--input-type=module']
    return json.loads(subprocess.run(node, input=program, capture_output=True, text=True, check=True).stdout)


def test_an_empty_choice_of_an_agent_says_what_the_project_comes_to() -> None:
    labels = page(
        "runsOn(machines, { project: false, lead: false, projectWords: 'Box' }).map((o) => o.label)"
    )
    assert labels[0] == 'As the project: Box'
    assert (
        page('runsOn(machines, { project: false, lead: false }).map((o) => o.label)')[0] == 'As the project'
    )


def test_an_empty_choice_of_the_project_says_any_machine_that_is_on() -> None:
    assert page('runsOn(machines, { project: true, lead: false })[0].label') == 'Any that is on'


def test_a_machine_from_before_the_places_next_to_one_with_a_place_breaks_no_choice() -> None:
    assert page("placeOf(machines, '', 'claude-cloud')") == "Claude's cloud"
    assert page('runsOn(machines, { project: true, lead: false }).map((o) => o.value)') == [
        '',
        'box',
        'box|claude-cloud',
        'mac',
        '|claude-cloud',
    ]


def test_the_horae_says_what_its_empty_choice_comes_to_in_order_of_the_rule() -> None:
    agent = {'agents': [{'id': 'docs-check', 'machine': 'mac'}], 'machine': 'box'}
    assert page("horaeDefault(machines, settings, 'docs-check')", agent) == "As its agent's: Mac"
    project = {'agents': [{'id': 'docs-check', 'machine': ''}], 'machine': 'box'}
    assert page("horaeDefault(machines, settings, 'docs-check')", project) == "As the project's: Box"
    none = {'agents': [], 'machine': ''}
    assert (
        page("horaeDefault(machines, settings, 'docs-check')", none)
        == 'The first that is on, and takes the project'
    )


def test_work_that_needs_the_factory_tools_is_offered_machines_only() -> None:
    """The orchestrator, like a challenge and the Horae, needs the factory's tools: no place outside one."""
    values = page('runsOn(machines, { project: true, lead: true }).map((o) => o.value)')
    assert values == ['', 'box', 'mac']
    assert all('|' not in v for v in values)
