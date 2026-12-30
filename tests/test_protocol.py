"""A machine works with every version of Kairos that speaks the same protocol: the number decides, not the
commit. A machine that speaks another number is refused, and the sentence names the side that is behind."""

from pathlib import Path

import pytest

from kairos import PROTOCOL, __version__, projects, schedule, tickets_write
from kairos.errors import Refused
from kairos.floor import commands, machines, phases, sessions
from kairos.store import Store
from kairos.who import OWNER

OTHER_COMMIT = '0.2.1+gdeadbee'  # a runner of another commit than the hub's


def told(**fields: object) -> dict[str, object]:
    return {'name': 'Box', 'agents': ['claude-code'], **fields}


def test_a_runner_of_another_commit_with_the_same_protocol_gets_work(store: Store, project: str) -> None:
    """Only the number of the protocol is compared: the commit may differ."""
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    about = told(runner=OTHER_COMMIT, protocol=PROTOCOL)
    machines.check_version(store, 'box', about)  # no refusal
    sessions.hello(store, 'box', about)
    assert sessions.start(store, OWNER, project, 'T-1')['machine'] == 'box'


def test_a_lower_protocol_is_refused_and_the_sentence_names_the_machine(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(machines, 'PROTOCOL', PROTOCOL + 1)  # the factory speaks a newer one
    about = told(runner=OTHER_COMMIT, protocol=PROTOCOL)
    with pytest.raises(Refused) as no:
        machines.check_version(store, 'box', about)
    assert 'This machine speaks protocol' in no.value.said
    assert 'uv tool upgrade kairos' in no.value.said  # the command to run on the machine
    assert 'factory' not in no.value.said


def test_a_higher_protocol_is_refused_and_the_sentence_names_the_factory(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(machines, 'PROTOCOL', PROTOCOL)
    about = told(runner=OTHER_COMMIT, protocol=PROTOCOL + 1)
    with pytest.raises(Refused) as no:
        machines.check_version(store, 'box', about)
    assert 'factory is behind' in no.value.said
    assert 'uv tool upgrade' not in no.value.said  # nothing to run on the machine


def test_a_runner_on_the_number_before_the_leave_report_is_refused(store: Store) -> None:
    """Protocol 1 hubs do not read `left`: they would mark a job the runner left as done. So a runner of 1 is
    refused by this hub, and the sentence names the machine (KAI-307). Fails if PROTOCOL is still 1."""
    with pytest.raises(Refused) as no:
        machines.check_version(store, 'box', told(runner=OTHER_COMMIT, protocol=1))
    assert 'This machine speaks protocol 1' in no.value.said
    assert 'uv tool upgrade kairos' in no.value.said


def test_a_runner_from_before_the_number_is_held_to_the_same_version(store: Store) -> None:
    """A runner that says no protocol counts as it did: only the same version works."""
    machines.check_version(store, 'box', told(runner=__version__))  # no refusal
    with pytest.raises(Refused, match='uv tool upgrade kairos'):
        machines.check_version(store, 'box', told(runner=OTHER_COMMIT))


def test_a_refused_machine_is_shown_as_refused_with_its_sentence(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(machines, 'PROTOCOL', PROTOCOL + 1)
    with pytest.raises(Refused):
        machines.check_version(store, 'box', told(runner=OTHER_COMMIT, protocol=PROTOCOL))
    (box,) = machines.machines(store)
    assert box['refused'].startswith('This machine speaks protocol')
    assert box['refused'] == machines.refusal(box['report'])


def test_the_reason_that_no_machine_can_run_a_command_names_what_refusal_looks_at(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another commit is no reason, another protocol is: so the sentences ask for a Kairos that works with the
    factory's, and never for the same version."""
    given = {'name': 'Marcel', 'commands': 'make prove', 'branch': 'next', 'minutes': 60}
    line = schedule.add(store, OWNER, project, given)
    machines.check_version(store, 'box', told(runner=OTHER_COMMIT, protocol=PROTOCOL))
    sessions.hello(store, 'box', told(runner=OTHER_COMMIT, protocol=PROTOCOL, repos=['github.com/someone/*']))
    one = projects.get(store, project)
    assert commands.fitting(store, one) and commands.why_no_line(store, line) is None
    monkeypatch.setattr(machines, 'PROTOCOL', PROTOCOL + 1)
    assert commands.fitting(store, one) is None
    with pytest.raises(Refused) as no:
        commands.ask(store, project, 'make check', 30)
    why = commands.why_no_line(store, line)
    assert why is not None
    for said in (no.value.said, why.text, phases._no_machine(()), phases._no_machine(('linux',))):
        assert "have a Kairos that works with the factory's" in said
        assert 'version' not in said


def test_the_page_does_not_ask_for_the_same_version() -> None:
    """The sentence under Machines, in whichever file of the page it stands."""
    pages = (Path(__file__).parent.parent / 'src/kairos/web/js').glob('*.js')
    text = ' '.join(page.read_text() for page in pages)
    assert 'A machine with another version gets work too' in text
    assert 'same version' not in text


def test_a_machine_that_works_is_not_refused(store: Store) -> None:
    machines.check_version(store, 'box', told(runner=OTHER_COMMIT, protocol=PROTOCOL))
    (box,) = machines.machines(store)
    assert box['refused'] == ''


def test_the_report_shape_reminds_of_the_protocol(store: Store) -> None:
    """A field added to or taken from a report is a change of what hub and runner say to each other. Raise
    PROTOCOL in src/kairos/__init__.py when they would misunderstand each other, then update the list here."""
    fields = {
        'name', 'kind', 'version', 'system', 'runner', 'protocol', 'trouble', 'agents', 'where', 'room',
        'horae', 'plan', 'windows', 'signed_in_until', 'setup', 'repos', 'run_as', 'account', 'has',
        'model',  # the machine's choice of model, only shown: an older hub leaves it out
        'offers',  # what the menus of the settings page show: an older hub leaves it out
        'installing',  # an install's hold: an older hub ignores it, and the runner refuses starts itself
        'far_has',  # what a place outside a machine has: an older hub leaves it out, a newer counts none
    }  # fmt: skip
    assert set(machines._REPORT) == fields, (
        'The fields of a runner report changed. If hub and runner would now misunderstand each other, raise '
        'PROTOCOL in src/kairos/__init__.py (the rule is in CLAUDE.md), then update the fields here.'
    )
