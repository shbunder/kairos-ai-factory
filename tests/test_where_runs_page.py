"""What the page says where a session runs: the words of a session's machine and place, the programs the
machines offer, and what the Horae's empty choice comes to. Node runs the page's own code, with no browser."""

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


def page(ask: str) -> object:
    """What `ask` gives in the page's own code, with the machines."""
    program = f'{CODE}\nconst machines = {json.dumps(EVERY)};\nconsole.log(JSON.stringify({ask}));'
    out = subprocess.run(
        ['node', '--input-type=module'], input=program, capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


def test_a_session_on_a_machine_says_the_machine_and_a_place_outside_it_says_through_which() -> None:
    assert page("labelOf(machines, 'mac', 'claude-code')") == 'Mac'
    assert page("labelOf(machines, 'box', 'claude-cloud')") == "Claude's cloud, through Box"
    assert page("labelOf(machines, 'mac', 'claude-cloud')") == 'Mac'  # Mac has no place outside it


def test_a_machine_that_is_off_says_so_and_one_not_offered_keeps_its_id() -> None:
    off = "[{ id: 'mac', name: 'Mac', on: false, report: { agents: ['claude-code'] } }]"
    assert page(f"labelOf({off}, 'mac', '')") == 'Mac (off)'
    assert page("labelOf(machines, 'gone', '')") == 'gone (not offered now)'


def test_the_programs_are_those_that_some_machine_offers() -> None:
    assert page('programs(machines)') == ['claude-code', 'claude-cloud']


def test_the_horae_says_that_kairos_picks_a_machine_that_is_on_and_takes_the_project() -> None:
    assert page('HORAE_DEFAULT') == 'Kairos picks one that is on and takes the project'


def test_the_first_page_says_how_many_work_in_a_place_outside_a_machine_and_names_it_once() -> None:
    cloud = {'id': 'x1', 'place': "Claude's cloud, through Box"}
    assert page('outsideWords([])') == ''
    assert page("outsideWords([{ id: 'x0', place: '' }])") == ''
    assert page(f'outsideWords([{json.dumps(cloud)}])') == "1 session is in Claude's cloud. "
    two = [cloud, {**cloud, 'id': 'x2'}, {'id': 'x3', 'place': 'Elsewhere, through Mac'}]
    assert page(f'outsideWords({json.dumps(two)})') == "3 sessions are in Claude's cloud, Elsewhere. "


def test_the_first_page_says_how_many_work_outside_of_how_many_at_once() -> None:
    cloud = {'id': 'x1', 'place': "Claude's cloud, through Box"}
    assert page(f'outsideWords([{json.dumps(cloud)}], 8)') == "1 session is in Claude's cloud, of 8 at once. "
    assert page('outsideWords([], 8)') == ''


def test_the_places_outside_are_those_a_machine_that_is_on_offers() -> None:
    assert page('outsidePlaces(machines)') == ["Claude's cloud"]
    assert page(f'outsidePlaces({json.dumps([{**BOX, "on": False}, MAC])})') == []
