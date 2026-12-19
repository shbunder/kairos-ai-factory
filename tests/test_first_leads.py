"""Leads nobody spoke to yet: open in the agent's own app too, once; they take a new colour at once."""

from collections.abc import Callable
from dataclasses import replace

import pytest
from conftest import Floor, until
from test_leads import BOX, FOUR, does, now_there

from kairos import floor, projects
from kairos.runner import machine, run
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.store import Row, Store
from kairos.who import OWNER

OPENS = {**BOX, 'open': []}


def opens(store: Store) -> list[str]:
    """Which leads the machine is to open without words; it does."""
    jobs = [job for job in floor.take(store, 'box') if job['kind'] == 'open']
    for job in jobs:
        floor.finished(store, 'box', job['id'])
    return sorted(job['role'] for job in jobs)


def change(store: Store, id: str, **fields: object) -> None:
    every = projects.get(store, 'thing')['settings']['agents']
    every = [{**one, **fields} if one['id'] == id else one for one in every]
    projects.update(store, OWNER, 'thing', settings={'agents': every})


def test_each_lead_is_opened_once_before_anybody_spoke_to_it(store: Store, project: str) -> None:
    change(store, 'architect', shown=False)
    floor.hello(store, 'box', OPENS)
    shown = ['design', 'orchestrator', 'product']
    assert opens(store) == shown
    floor.report(store, 'box', OPENS)
    assert opens(store) == []
    assert store.one('SELECT COUNT(*) AS n FROM sessions') == {'n': 3}
    design = now_there(store, 'design')
    assert design['state'] == 'idle'
    floor.talk(store, OWNER, project, 'Hello', 'design')  # the first words go to the one that is there
    (job,) = floor.take(store, 'box')
    assert (job['kind'], job['session']) == ('say', design['id']) and 'Hello' in job['text']


def test_one_that_was_stopped_stays_away_until_it_is_spoken_to(store: Store, project: str) -> None:
    floor.hello(store, 'box', OPENS)
    assert opens(store) == sorted(FOUR)
    id = now_there(store, 'design')['id']
    floor.stop(store, OWNER, id)
    floor.heard(store, 'box', id, {'state': 'ended'})
    floor.report(store, 'box', OPENS)
    assert 'design' not in opens(store)


@pytest.mark.parametrize(
    'told',
    [
        BOX,
        {**OPENS, 'hides': True},
        {**OPENS, 'shows': False},
        {**OPENS, 'agents': []},
        {**OPENS, 'repos': []},
    ],
)
def test_none_is_opened_where_it_cannot_be(store: Store, project: str, told: Row) -> None:
    floor.hello(store, 'box', told)
    floor.report(store, 'box', told)
    assert store.one('SELECT COUNT(*) AS n FROM sessions') == {'n': 0}


def test_only_the_machine_it_would_run_on_opens_it_and_an_archived_project_has_none(
    store: Store, project: str
) -> None:
    projects.update(store, OWNER, project, settings={'machine': 'mac'})
    floor.hello(store, 'box', OPENS)
    assert opens(store) == []
    projects.update(store, OWNER, project, settings={'machine': ''}, archived=True)
    floor.report(store, 'box', OPENS)
    assert opens(store) == []


def test_a_lead_without_a_text_waits_for_one_and_a_full_day_for_the_next(store: Store, project: str) -> None:
    every = projects.get(store, project)['settings']['agents']
    writer = {'id': 'writer', 'name': 'Writer', 'lead': True}
    projects.update(store, OWNER, project, settings={'agents': [*every, writer], 'sessions_per_day': 2})
    floor.hello(store, 'box', OPENS)
    assert len(opens(store)) == 2
    projects.update(store, OWNER, project, settings={'sessions_per_day': 20})
    floor.report(store, 'box', OPENS)
    assert 'writer' not in {one['role'] for one in store.all('SELECT role FROM sessions')}


def test_a_quiet_lead_that_is_open_hears_of_a_change_and_one_at_work_does_not(
    store: Store, project: str
) -> None:
    floor.hello(store, 'box', OPENS)
    opens(store)
    here = {one: now_there(store, one)['id'] for one in FOUR}
    floor.report(store, 'box', {**BOX, 'open': [here['design'], here['product']]})
    opens(store)
    floor.talk(store, OWNER, project, 'Hello', 'product')
    does(store)
    floor.renew_leads(store, project)
    assert opens(store) == ['design']


def test_a_new_colour_opens_its_program_anew_with_the_same_conversation(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No real window is opened."""
    command = ClaudeCode.command
    colours: list[str] = []

    def hidden(self: ClaudeCode, order: Order) -> list[str]:
        if order.role == 'design':
            colours.append(order.colour)
        return command(self, replace(order, show=False))

    monkeypatch.setattr(ClaudeCode, 'shows', lambda _: True)
    monkeypatch.setattr(ClaudeCode, 'command', hidden)
    monkeypatch.setattr(run, 'COMES_UP', 0.1)
    monkeypatch.setattr(machine, 'free', lambda: 0.9)
    it = go(show=True)
    id = until(lambda: floor.lead_now(it.store, floor.Talk('thing', 'design')))['id']

    def open_now() -> bool:
        return (one := it.runner.running.get(id)) is not None and one.alive

    until(open_now)
    it.runner.report()
    floor.renew_leads(it.store, 'thing')  # nothing changed
    change(it.store, 'design', colour='cyan')
    floor.renew_leads(it.store, 'thing')
    until(lambda: colours == ['pink', 'cyan'] and open_now())
    assert it.session(id)['state'] == 'idle'
    floor.talk(it.store, OWNER, 'thing', 'Still there?', 'design')
    until(lambda: it.session(id)['said'].endswith('Still there?'))
    assert colours == ['pink', 'cyan']
