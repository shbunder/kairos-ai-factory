"""Which agents you talk to, at the top of a project: what the page does, and what the hub gives it."""

import json
import re
import subprocess

import pytest
from conftest import Hub, People
from test_leads import FOUR, agents

from kairos import crew, projects
from kairos.errors import Refused
from kairos.hub import WEB
from kairos.store import Store
from kairos.who import OWNER

CODE = (WEB / 'js' / 'leads.js').read_text()
ADDED = [{'id': one, 'lead': True} for one in ('writer', 'lawyer', 'teacher')]


def page(ask: str, *given: object) -> object:
    """What `ask` gives in the page's own code; `given` is there as an array."""
    program = f'{CODE}\nconst given = {json.dumps(given)};\nconsole.log(JSON.stringify({ask}));'
    node = ['node', '--input-type=module']
    return json.loads(subprocess.run(node, input=program, capture_output=True, text=True, check=True).stdout)


def test_each_lead_has_a_colour_of_its_own_and_keeps_it() -> None:
    four = [{'id': one, 'lead': True} for one in FOUR]
    worker = {'id': 'builder', 'lead': False}
    every = page('tints(given)', *four, worker, *ADDED)
    assert isinstance(every, dict)
    assert [every[one] for one in FOUR] == [1, 2, 3, 4]
    assert len(set(every.values())) == 7
    assert 'builder' not in every
    # Not its place but its id gives the colour, and one that comes later takes nobody's.
    assert page('tints(given)', ADDED[0])['writer'] == every['writer']
    assert page('tints(given)', *four[:1], *ADDED[:2])['lawyer'] == every['lawyer']


def test_every_colour_is_there_in_light_and_dark() -> None:
    dark, light = (WEB / 'app.css').read_text().split(':root[data-theme=light]')
    for n in range(1, 8):
        assert f'--tint-{n}:' in dark
        assert f'--tint-{n}:' in light
        assert re.search(rf'\.tint-{n} {{', light)


@pytest.mark.parametrize(
    ('state', 'words'),
    [
        ('working', 'At work'),
        ('queued', 'Starting'),
        ('waiting', 'Waits for you'),
        ('idle', 'Ready'),
        ('ended', 'Ready'),
    ],
)
def test_a_lead_says_how_it_is_now(state: str, words: str) -> None:
    ask = "leadNow({ id: 'design' }, { sessions: given, asks: [], me: '', on: true }).words"
    assert page(ask, {'role': 'design', 'lead_of': '', 'state': state}) == words


def test_only_your_own_lead_counts_and_an_open_question_of_it_waits_for_you() -> None:
    asks = "[{ session: 's1', yours: true }]"
    ask = f"leadNow({{ id: 'design' }}, {{ sessions: given, asks: {asks}, me: '', on: true }}).words"
    mine = {'id': 's1', 'role': 'design', 'lead_of': '', 'state': 'idle'}
    assert page(ask, mine) == 'Waits for you'
    assert page(ask, {**mine, 'lead_of': 'bob', 'state': 'working'}) == 'Ready'
    assert page(ask, {**mine, 'lead_of': None, 'state': 'working'}) == 'Ready'


def test_the_address_says_which_conversation_is_open() -> None:
    assert page("withLead('/p/thing/board/T-1', 'design')") == '/p/thing/board/T-1?lead=design'
    assert page("withLead('/p/thing/board?lead=design', '')") == '/p/thing/board'
    now = '/p/thing/board?lead=design'
    assert page('keepLead(...given)', '/p/thing/docs', now) == '/p/thing/docs?lead=design'
    assert page('keepLead(...given)', '/p/thing/board?lead=product', now) == '/p/thing/board?lead=product'
    for other in ('/p/other/board', '/', '/settings'):
        assert page('keepLead(...given)', other, now) == other
    assert page('keepLead(...given)', '/p/thing/docs', '/p/thing/board') == '/p/thing/docs'


def test_each_lead_has_a_line_on_what_to_go_there_for(hub: Hub, project: str) -> None:
    def about() -> dict[str, str]:
        (one,) = hub.web.get('/api/overview').json()['projects']
        return {x['id']: x['about'] for x in one['team'] if x['kind'] == 'agent' and x['lead']}

    assert list(about()) == FOUR
    assert all(about().values())
    writer = {'id': 'writer', 'name': 'Writer', 'lead': True, 'about': 'Ask for a text'}
    own = agents(hub.store, design={'about': 'Talk about colours'})
    projects.update(hub.store, OWNER, project, settings={'agents': [*own, writer]})
    assert about()['writer'] == 'Ask for a text'
    assert about()['design'] == 'Talk about colours'
    assert about()['product'] == crew.ABOUT['product']


@pytest.mark.parametrize('about', [3, 'x' * 81, 'two\nlines'])
def test_that_line_is_one_short_line(store: Store, project: str, about: object) -> None:
    with pytest.raises(Refused, match='one line'):
        projects.update(store, OWNER, project, settings={'agents': agents(store, design={'about': about})})


def test_the_page_knows_whose_leads_are_yours(people: People, project: str) -> None:
    bob = people.invite('bob', thing='member')
    assert people.web('ada').get('/api/overview').json()['me']['id'] == ''
    assert bob.get('/api/overview').json()['me']['id'] == people.ids['bob']
