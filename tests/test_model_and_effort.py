"""The owner chooses the model and the effort of each agent from a menu (KAI-359). The menus show what the
runners report of their coding agents; the hub only knows Kairos's own words for effort."""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from chrome import Chromium, needs_chromium
from conftest import Floor, until
from test_cloud_place_browser import settings_page
from test_machine_model import _order, _settings

from kairos import projects, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs, machines, sessions
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.store import Store
from kairos.who import OWNER

LEVELS = ['low', 'medium', 'high', 'xhigh', 'max']
CLOUD = "Claude's cloud"
# Not the names of Claude's models: the page can only have them from the report.
OFFERS = {
    'claude-code': {'models': [{'id': 'big', 'name': 'Big one'}, {'id': 'tiny', 'name': 'Tiny'}],
                    'efforts': ['low', 'max']},
    'claude-cloud': {'models': [{'id': 'far', 'name': 'Far one'}], 'efforts': []},
}  # fmt: skip
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'repos': [], 'offers': OFFERS}
WITH_CLOUD = {
    **BOX, 'agents': ['claude-code', 'claude-cloud'],
    'where': {'claude-code': {'far': False, 'place': ''}, 'claude-cloud': {'far': True, 'place': CLOUD}},
}  # fmt: skip


def _choose(store: Store, **fields: Any) -> None:
    """Sets these fields on the builder, as the settings page does."""
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, **fields} if one['id'] == 'builder' else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})


def _builder(store: Store) -> dict[str, Any]:
    return next(a for a in projects.get(store, 'thing')['settings']['agents'] if a['id'] == 'builder')


def test_a_chosen_model_and_effort_reach_the_command(go: Callable[..., Floor]) -> None:
    """From the settings, through the hub and the runner, to the program."""
    it = go()
    _choose(it.store, model='sonnet', effort='xhigh')
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    args = it.started()[0]['args']
    assert args[args.index('--model') + 1] == 'sonnet'
    assert args[args.index('--effort') + 1] == 'xhigh'


def test_with_nothing_chosen_the_command_holds_neither(go: Callable[..., Floor]) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    assert not {'--model', '--effort'} & set(it.started()[0]['args'])


def test_the_machines_own_effort_is_not_taken_over(tmp_path: Path) -> None:
    """Only its model is: a high effort for the owner's own chats does not slow every worker (KAI-339)."""
    _settings('{"model": "opus", "effortLevel": "max"}')
    command = ClaudeCode().command(_order(tmp_path))
    assert '--model' in command and '--effort' not in command


@pytest.mark.parametrize('effort', ['huge', 'High', '--settings', 3, None, ['low']])
def test_an_unknown_effort_is_refused(store: Store, project: str, effort: object) -> None:
    with pytest.raises(Refused, match='low, medium, high, xhigh, max'):
        _choose(store, effort=effort)
    assert 'effort' not in _builder(store)


@pytest.mark.parametrize('effort', ['', *LEVELS])
def test_each_effort_of_the_menu_is_taken_and_goes_with_the_job(
    store: Store, project: str, effort: str
) -> None:
    sessions.hello(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    _choose(store, effort=effort)
    tickets_write.add(store, OWNER, 'thing', 'Something', key='T-1', state='ready')
    sessions.start(store, OWNER, 'thing', 'T-1', 'builder')
    assert [job['effort'] for job in jobs.take(store, 'box')] == [effort]


def test_the_runner_reports_what_its_agent_offers(go: Callable[..., Floor]) -> None:
    (box,) = machines.machines(go().store)
    offers = box['report']['offers']['claude-code']
    assert offers['models'] == [
        {'id': 'fable', 'name': 'Fable'},
        {'id': 'opus', 'name': 'Opus'},
        {'id': 'sonnet', 'name': 'Sonnet'},
        {'id': 'haiku', 'name': 'Haiku'},
    ]
    assert offers['efforts'] == LEVELS


def test_the_cloud_reports_no_effort_and_is_given_none(tmp_path: Path) -> None:
    assert ClaudeCloud.offers == {**ClaudeCode.offers, 'efforts': []}
    order = _order(tmp_path, model='sonnet', effort='max')
    command = ClaudeCloud().command(order)
    told = json.loads((tmp_path / 'order.json').read_text())
    assert told['model'] == 'sonnet'
    assert 'effort' not in told and 'max' not in command


@pytest.mark.parametrize(
    'offers',
    [
        ['claude-code'],
        {'claude-code': ['opus']},
        {'claude-code': {'models': ['opus'], 'efforts': []}},
        {'claude-code': {'models': [{'id': 'opus'}], 'efforts': []}},
        {'claude-code': {'models': [], 'efforts': [3]}},
        {'claude-code': {'models': [], 'efforts': [], 'more': 1}},
    ],
)
def test_offers_of_another_shape_are_refused(offers: object) -> None:
    with pytest.raises(Refused, match='wrong type: offers'):
        machines._kept({'name': 'Box', 'offers': offers})


def test_offers_that_are_too_large_are_refused() -> None:
    many = [{'id': f'm{n}', 'name': 'M' * 50} for n in range(500)]
    with pytest.raises(Refused, match='too large: offers'):
        machines._kept({'name': 'Box', 'offers': {'claude-code': {'models': many, 'efforts': []}}})


MENU = """[...document.querySelector('[aria-label="%s of Builder"]').options].map((o) => [o.value, o.text])"""


def _open_builder(page: Any) -> None:
    """Its fields stand only in its row, once that is open."""
    page.js("""[...document.querySelectorAll('.set-line')]
      .find((b) => b.textContent.startsWith('Builder')).click()""")
    until(lambda: page.js("""document.querySelector('[aria-label="Model of Builder"]') !== null"""))


def _pick(page: Any, menu: str, value: str) -> None:
    page.js(f"""(() => {{ const el = document.querySelector('[aria-label="{menu} of Builder"]');
      el.value = {json.dumps(value)}; el.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()""")


def _look(page: Any, name: str, theme: str) -> None:
    """A picture of the page, for who sets KAIROS_SHOTS to a folder."""
    if not (folder := os.environ.get('KAIROS_SHOTS')):
        return
    import base64

    shot = page.send('Page.captureScreenshot', format='png')['data']
    Path(folder, f'{name}-{theme}.png').write_bytes(base64.b64decode(shot))


@needs_chromium
def test_the_menus_show_what_the_runner_reported(
    store: Store, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    sessions.hello(store, 'box', BOX)
    with settings_page(store, tmp_path, chromium) as page:
        _open_builder(page)
        assert page.js(MENU % 'Model') == [
            ['', "The machine's own choice"], ['big', 'Big one'], ['tiny', 'Tiny'],
        ]  # fmt: skip
        assert page.js(MENU % 'Effort') == [['', "The agent's own default"], ['low', 'low'], ['max', 'max']]
        assert page.shows('A change counts for the next session that starts')
        assert not page.shows('takes no effort')
        _pick(page, 'Model', 'tiny')
        _pick(page, 'Effort', 'max')
        page.press('Save')
        until(lambda: _builder(store).get('model') == 'tiny')
    assert _builder(store)['effort'] == 'max'


@needs_chromium
def test_a_model_that_is_not_in_the_list_stays(
    store: Store, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    sessions.hello(store, 'box', BOX)
    _choose(store, model='claude-old-1', effort='high')  # nor does this machine offer that effort
    with settings_page(store, tmp_path, chromium) as page:
        _open_builder(page)
        value = """document.querySelector('[aria-label="%s of Builder"]').value"""
        assert page.js(value % 'Model') == 'claude-old-1'
        assert ['claude-old-1', 'claude-old-1'] in page.js(MENU % 'Model')
        assert page.js(value % 'Effort') == 'high'
        _pick(page, 'Model', 'big')  # and it can be chosen back until the page is saved
        until(lambda: page.js(value % 'Model') == 'big')
        assert ['claude-old-1', 'claude-old-1'] in page.js(MENU % 'Model')
        _pick(page, 'Model', 'claude-old-1')
        _pick(page, 'Effort', 'low')
        page.press('Save')
        until(lambda: _builder(store)['effort'] == 'low')
    assert _builder(store)['model'] == 'claude-old-1'


@needs_chromium
def test_an_agent_with_a_program_of_its_own_gets_the_menu_of_that_program(
    store: Store, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    sessions.hello(store, 'box', WITH_CLOUD)
    _choose(store, runs='claude-cloud')
    with settings_page(store, tmp_path, chromium) as page:
        _open_builder(page)
        assert page.js(MENU % 'Model') == [['', "The machine's own choice"], ['far', 'Far one']]
        assert page.js(MENU % 'Effort') == [['', "The agent's own default"]]


@needs_chromium
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_the_page_says_where_no_effort_is_taken(
    store: Store, project: str, tmp_path: Path, chromium: Chromium, theme: str
) -> None:
    sessions.hello(store, 'box', {**WITH_CLOUD, 'offers': {**OFFERS, 'claude-code': ClaudeCode.offers}})
    _choose(store, model='claude-old-1', effort='high')
    look = json.dumps(json.dumps({'theme': theme, 'right': False, 'notify': False}))
    for width in (1440, 1000, 390):
        with settings_page(store, tmp_path, chromium, width=width) as page:
            _open_builder(page)
            assert page.shows(f'{CLOUD} takes no effort')
            page.js(
                f"localStorage.setItem('kairos.look', {look}); localStorage.setItem('kairos.chat', 'false')"
            )
            page.js('window.old = true')
            page.send('Page.reload')
            until(lambda: page.js("!window.old && document.querySelector('.set') !== null"))
            _open_builder(page)
            assert page.js('document.documentElement.scrollWidth <= innerWidth')
            _look(page, f'agents-{width}', theme)
