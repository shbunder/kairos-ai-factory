"""What the page says about where a session is seen: the words themselves, made by the page's own code."""

import json
import subprocess
from pathlib import Path

import kairos

SEEN = Path(kairos.__file__).parent / 'web' / 'js' / 'seen.js'
BUILDER = {'ours': 1, 'machine': 'box', 'hidden': 'agent', 'state': 'working', 'who': {'name': 'Builder'}}


def says(call: str, *given: object) -> str:
    program = f'{SEEN.read_text()}\nconsole.log({call}(...{json.dumps(given)}));'
    node = ['node', '--input-type=module', '-e', program]
    return subprocess.run(node, capture_output=True, text=True, check=True).stdout.strip()


def why(report: dict[str, bool], **more: object) -> str:
    return says('whyNoLink', {**BUILDER, **more}, [{'id': 'box', 'report': report}])


def test_a_session_started_hidden_says_so_and_why() -> None:
    for state in ('queued', 'working', 'ended', 'failed'):
        said = why({'shows': True}, state=state)
        assert 'followed here' in said and 'Builder' in said and 'project settings' in said
    assert 'show = false' in why({'shows': True}, hidden='machine')
    assert 'tmux' in why({'shows': True}, hidden='window')


def test_the_reason_is_of_the_last_start_as_it_may_have_been_shown_before() -> None:
    for reason in ('agent', 'machine', 'window'):
        said = why({'shows': True}, hidden=reason)
        assert 'when this session last started' in said
    assert 'starts or is woken up' in why({'shows': True})


def test_one_that_is_to_show_still_says_its_address_is_to_come() -> None:
    assert 'not said yet' in why({'shows': True}, hidden='')
    assert 'never said' in why({'shows': True}, hidden='', state='ended')
    assert 'by hand' in why({'shows': True}, hidden='', ours=0)


def test_a_machine_says_which_of_its_sessions_show() -> None:
    assert 'only of agents' in says('whatShows', {'shows': True, 'hides': False})
    assert 'show = false' in says('whatShows', {'shows': True, 'hides': True})
    assert 'tmux' in says('whatShows', {'shows': False, 'hides': False})


def test_a_lead_whose_program_was_closed_says_how_to_wake_it() -> None:
    lead = {'id': 's', 'machine': 'box', 'lead_of': '', 'state': 'idle', 'address': 'https://app.example/s'}

    def said(open: list[str], **more: object) -> str:
        return says('putAway', {**lead, **more}, [{'id': 'box', 'on': True, 'report': {'open': open}}])

    assert 'Write to it here' in said([])
    assert said(['s']) == said([], address='') == said([], lead_of=None) == said([], state='working') == ''


def test_a_machine_says_how_many_leads_stay_open() -> None:
    shows = {'shows': True, 'hides': False}
    assert 'up to 20 stay open' in says('whatShows', {**shows, 'bears': 20})
    assert 'one stays open' in says('whatShows', {**shows, 'bears': 1})
