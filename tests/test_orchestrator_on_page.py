"""The orchestrator beside every page of a project: what the page does, and what the hub gives it."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import Hub

from kairos.hub import WEB

CODE = (WEB / 'js' / 'orchestrator.js').read_text()


def page(ask: str, *given: object) -> object:
    """What `ask` gives in the page's own code; `given` is there as an array."""
    program = f'{CODE}\nconst given = {json.dumps(given)};\nconsole.log(JSON.stringify({ask}));'
    node = ['node', '--input-type=module']
    return json.loads(subprocess.run(node, input=program, capture_output=True, text=True, check=True).stdout)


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
def test_the_orchestrator_says_how_it_is_now(state: str, words: str) -> None:
    ask = 'orchestratorNow({ sessions: given, asks: [], on: true }).words'
    assert page(ask, {'role': 'orchestrator', 'lead_of': '', 'state': state}) == words


def test_only_the_orchestrator_counts_and_an_open_question_of_it_waits_for_you() -> None:
    asks = "[{ session: 's1', yours: true }]"
    ask = f'orchestratorNow({{ sessions: given, asks: {asks}, on: true }}).words'
    mine = {'id': 's1', 'role': 'orchestrator', 'lead_of': '', 'state': 'idle'}
    assert page(ask, mine) == 'Waits for you'
    assert page(ask, {**mine, 'role': 'builder', 'lead_of': None, 'state': 'working'}) == 'Ready'
    assert page(ask, {**mine, 'lead_of': None, 'state': 'working'}) == 'Ready'


def test_an_orchestrator_whose_machine_is_off_is_away_and_says_since_when() -> None:
    machines = "[{ id: 'box', name: 'Box', on: false, seen: 1000 }, { id: 'mac', on: true }]"
    ask = f'orchestratorNow({{ sessions: given, asks: [], on: true, machines: {machines} }})'
    mine = {'role': 'orchestrator', 'lead_of': '', 'state': 'idle', 'machine': 'box'}
    away = page(ask, mine)
    assert isinstance(away, dict)
    assert away['state'] == 'off' and away['away']['name'] == 'Box'
    assert re.fullmatch(r'Away since 1 Jan, \d\d:\d\d', away['words'])
    assert page(f'{ask}.words', {**mine, 'machine': 'mac'}) == 'Ready'
    assert page(f'{ask}.words', {**mine, 'state': 'ended'}) == 'Ready'  # a fresh one starts elsewhere


def test_the_address_says_that_the_chat_is_open() -> None:
    assert page("withChat('/p/thing/board/T-1', true)") == '/p/thing/board/T-1?chat=1'
    assert page("withChat('/p/thing/board?chat=1', false)") == '/p/thing/board'
    now = '/p/thing/board?chat=1'
    assert page('keepChat(...given)', '/p/thing/docs', now) == '/p/thing/docs?chat=1'
    for other in ('/p/other/board', '/', '/settings'):
        assert page('keepChat(...given)', other, now) == other
    assert page('keepChat(...given)', '/p/thing/docs', '/p/thing/board') == '/p/thing/docs'


def test_the_page_gets_one_orchestrator_and_no_other_agent_to_talk_to(hub: Hub, project: str) -> None:
    (one,) = hub.web.get('/api/overview').json()['projects']
    assert [x['id'] for x in one['team'] if x['lead']] == ['orchestrator']
    assert 'missing_leads' not in one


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
    globalThis.location = { pathname: '/p/thing/board', search: '?chat=1' };
    const { go } = await import('./lib.js');
    const { Chat } = await import('./chat.js');
    const team = [{ id: 'orchestrator', name: 'Conductor', kind: 'agent', lead: true }];
    const given = { project: { id: 'thing', role: 'owner', team }, sessions: [], asks: [], width: 380,
        overview: { me: { id: '' }, machines: [] } };
    """
    node = ['node', '--input-type=module']
    run = subprocess.run(node, input=start + ask, capture_output=True, text=True, check=True, cwd=files)
    return run.stdout.strip()


def test_the_chat_is_one_log_and_one_box_under_the_orchestrators_name(files: Path) -> None:
    shown = in_files(
        files,
        """const names = [];
        const look = (one) => {
          if (Array.isArray(one)) one.forEach(look);
          else if (one?.type) { names.push(one.type.name || one.props.children); look(one.props.children); }
        };
        look(Chat(given)); console.log(JSON.stringify(names))""",
    )
    assert 'Talk' in json.loads(shown) and 'Conductor' in shown


@pytest.mark.parametrize('role', ['member', 'guest'])
def test_nobody_but_who_rules_gets_the_chat(files: Path, role: str) -> None:
    ask = f"console.log(Chat({{ ...given, project: {{ ...given.project, role: '{role}' }} }}))"
    assert in_files(files, ask) == 'null'


def test_a_new_agent_gets_an_id_the_hub_takes(files: Path) -> None:
    ask = "const { idOf } = await import('./agents.js'); console.log(idOf(%s))"
    for name, id in (
        ('Our Writer!', 'our-writer'),
        ('3 Wise Men', 'wise-men'),
        ('x' * 29 + ' y', 'x' * 29),
        ('?', ''),
    ):
        assert in_files(files, ask % json.dumps(name)) == id


def test_the_chat_stays_open_from_page_to_page(files: Path) -> None:
    assert in_files(files, "go('/p/thing/docs'); console.log(went[0])") == '/p/thing/docs?chat=1'
    assert in_files(files, "innerWidth = 390; go('/p/thing/docs'); console.log(went[0])") == '/p/thing/docs'


def test_the_jobs_tell_one_stopped_at_its_limit_apart(files: Path) -> None:
    ask = "const { cameOf } = await import('./jobs.js'); console.log(cameOf(%s))"
    for last, said in (
        ({'state': 'ended', 'reached': ''}, 'Finished'),
        ({'state': 'ended', 'reached': '1 minute'}, 'Stopped at its limit of 1 minute'),
        ({'state': 'failed', 'reached': '1 minute'}, 'Stopped at its limit of 1 minute'),
        ({'state': 'working', 'reached': '1 minute'}, 'Working'),
    ):
        assert in_files(files, ask % json.dumps(last)) == said


def test_how_long_something_took_is_rounded_once_everywhere(files: Path) -> None:
    """KAI-447: a job read "1 h 60 min" late, and a session ran "2 h 0 min"."""
    ask = """const { lateWords } = await import('./jobs.js');
    const { lasted, spent } = await import('./lib.js');
    const { span } = await import('./timeline.js');
    const { since } = await import('./board.js');
    Date.now = () => 1e12;
    const all = (s) => [spent(s), lasted(0, s), lateWords(s), span(s), since(1e9 - s)];
    console.log(JSON.stringify(%s.map(all)))"""
    said = {
        20: ['20 s', 'Just now', '1 min', '1 min', 'now'],
        60: ['1 min', '1 min', '1 min', '1 min', '1 min'],
        2700: ['45 min', '45 min', '45 min', '45 min', '45 min'],
        3599: ['1 h', '1 h', '1 h', '1 h', '1 h'],
        3900: ['1 h 5 min', '1 h 5 min', '1 h 5 min', '1 h 05', '1 h'],
        5370: ['1 h 30 min', '1 h 30 min', '1 h 30 min', '1 h 30', '2 h'],
        7199: ['2 h', '2 h', '2 h', '2 h', '2 h'],
        7200: ['2 h', '2 h', '2 h', '2 h', '2 h'],
        86399: ['24 h', '1 d', '1 d', '24 h', '24 h'],
        171000: ['47 h 30 min', '1 d', '2 d', '47 h 30', '48 h'],
        273600: ['76 h', '3 d', '3 d 4 h', '76 h', '3 d'],
    }
    assert json.loads(in_files(files, ask % json.dumps(list(said)))) == list(said.values())


def test_how_long_something_took_is_never_below_zero(files: Path) -> None:
    """KAI-448: on a computer whose clock is behind the hub's, a session that just started is at work
    for less than no time. It read "-1 h -2" there."""
    ask = """const { lateWords } = await import('./jobs.js');
    const { lasted, split } = await import('./lib.js');
    const { span } = await import('./timeline.js');
    const { since } = await import('./board.js');
    Date.now = () => 1e12;
    const all = (s) => [split(s), lasted(0, s), lateWords(s), span(s), since(1e9 - s)];
    console.log(JSON.stringify([-120, -3600].map(all)))"""
    nothing = [{'minutes': 0, 'hours': 0, 'rest': 0}, 'Just now', '1 min', '1 min', 'now']
    assert json.loads(in_files(files, ask)) == [nothing, nothing]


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
