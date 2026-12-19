"""Which agents you talk to, beside every page of a project: what the page does, and what the hub gives it."""

import json
import re
import shutil
import subprocess
from pathlib import Path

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


def test_a_lead_whose_machine_is_off_is_away_and_says_since_when() -> None:
    machines = "[{ id: 'box', name: 'Box', on: false, seen: 1000 }, { id: 'mac', on: true }]"
    about = f"{{ sessions: given, asks: [], me: '', on: true, machines: {machines} }}"
    ask = f"leadNow({{ id: 'design' }}, {about})"
    mine = {'role': 'design', 'lead_of': '', 'state': 'idle', 'machine': 'box'}
    away = page(ask, mine)
    assert isinstance(away, dict)
    assert away['state'] == 'off' and away['away']['name'] == 'Box'
    assert re.fullmatch(r'Away since 1 Jan, \d\d:\d\d', away['words'])
    assert page(f'{ask}.words', {**mine, 'machine': 'mac'}) == 'Ready'
    assert page(f'{ask}.words', {**mine, 'state': 'ended'}) == 'Ready'  # a fresh one starts elsewhere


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


@pytest.fixture(scope='module')
def files(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the page's files that Node takes for modules, as a browser does."""
    here = tmp_path_factory.mktemp('web')
    for part in ('js', 'vendor'):
        shutil.copytree(WEB / part, here / part)
    # What cleans Markdown needs a whole browser, and nothing here shows any.
    (here / 'vendor' / 'purify.js').write_text('export default { addHook() {} };')
    (here / 'package.json').write_text('{"type": "module"}')
    return here / 'js'


def in_files(files: Path, ask: str) -> str:
    """What `ask` says when it runs beside the page's own files, with as much of a browser as they need."""
    start = """const went = [];
    Object.assign(globalThis, { addEventListener() {}, dispatchEvent() {}, PopStateEvent: class {} });
    Object.assign(globalThis, { innerWidth: 1400, history: { pushState: (a, b, to) => went.push(to) } });
    globalThis.location = { pathname: '/p/thing/board', search: '?lead=design' };
    const { go } = await import('./lib.js');
    const { Leads } = await import('./crew.js');
    const { Chat } = await import('./chat.js');
    const team = [{ id: 'design', name: 'Design', kind: 'agent', lead: true }];
    const open = { sessions: [], asks: [], me: '', machines: [], here: '/', leads: team, id: 'design' };
    const given = (role) => ({ project: { id: 'thing', role, team }, ...open });
    """
    node = ['node', '--input-type=module']
    run = subprocess.run(node, input=start + ask, capture_output=True, text=True, check=True, cwd=files)
    return run.stdout.strip()


@pytest.mark.parametrize(('role', 'sees'), [('owner', 'true'), ('member', 'false'), ('guest', 'false')])
def test_only_who_rules_sees_the_leads_and_a_box_to_write_in(files: Path, role: str, sees: str) -> None:
    assert (
        in_files(files, f"console.log(!!JSON.stringify(Leads(given('{role}')))?.includes('Talk to'))") == sees
    )
    assert in_files(files, f"console.log(Chat(given('{role}')).type.name === 'Talk')") == sees


def test_a_new_lead_gets_an_id_the_hub_takes(files: Path) -> None:
    ask = "const { idOf } = await import('./leadsetup.js'); console.log(idOf(%s))"
    for name, id in (
        ('Our Writer!', 'our-writer'),
        ('3 Wise Men', 'wise-men'),
        ('x' * 29 + ' y', 'x' * 29),
        ('?', ''),
    ):
        assert in_files(files, ask % json.dumps(name)) == id


def test_the_conversation_stays_open_from_page_to_page(files: Path) -> None:
    assert in_files(files, "go('/p/thing/docs'); console.log(went[0])") == '/p/thing/docs?lead=design'
    assert in_files(files, "innerWidth = 390; go('/p/thing/docs'); console.log(went[0])") == '/p/thing/docs'


def test_the_schedule_tells_one_stopped_at_its_limit_apart(files: Path) -> None:
    ask = "const { cameOf } = await import('./schedule.js'); console.log(cameOf(%s))"
    for last, said in (
        ({'state': 'ended', 'reached': ''}, 'Finished'),
        ({'state': 'ended', 'reached': '1 minute'}, 'Stopped at its limit of 1 minute'),
        ({'state': 'failed', 'reached': '1 minute'}, 'Stopped at its limit of 1 minute'),
        ({'state': 'working', 'reached': '1 minute'}, 'Working'),
    ):
        assert in_files(files, ask % json.dumps(last)) == said


def typing(steps: str) -> object:
    program = f'{(WEB / "js" / "typed.js").read_text()}\n{steps}'
    node = ['node', '--input-type=module']
    return json.loads(subprocess.run(node, input=program, capture_output=True, text=True, check=True).stdout)


def test_half_typed_words_stay_with_their_own_conversation() -> None:
    steps = "type('product', 'half a th'); type('design', 'blue'); await send('design', async () => true);"
    assert typing(f"{steps} console.log(JSON.stringify([typed('product'), typed('design')]))") == [
        'half a th',
        '',
    ]


def test_words_that_did_not_arrive_come_back_where_they_were_typed() -> None:
    steps = """type('product', 'first'); let done; const sent = [];
    const going = send('product', (words) => {
      sent.push(words);
      return new Promise((then) => { done = then; });
    });
    type('design', 'blue'); type('product', 'second'); done(null); await going;
    console.log(JSON.stringify([sent, typed('product'), typed('design')]))"""
    assert typing(steps) == [['first'], 'first\nsecond', 'blue']
