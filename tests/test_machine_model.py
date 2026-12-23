"""An agent without a model of its own works on the one chosen in Claude Code on its machine (KAI-339)."""

import json
from pathlib import Path

import pytest

from kairos.floor.machines import _kept
from kairos.runner.agents import Order
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.runner.agents.claude_code import ClaudeCode, machine_model


def _settings(text: str) -> None:
    file = Path.home() / '.claude' / 'settings.json'  # the test's own home folder, by conftest
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def _order(folder: Path, model: str = '') -> Order:
    return Order(
        's', 'n', 'builder', 'Role text.', folder, folder, 'http://127.0.0.1:9', 'k', {}, {}, model=model
    )


def test_an_agent_without_a_model_gets_the_machines(tmp_path: Path) -> None:
    _settings(json.dumps({'model': 'opus', 'env': {'SECRET': 'KEEPMARK'}, 'hooks': {'Stop': []}}))
    command = ClaudeCode().command(_order(tmp_path))

    assert command[command.index('--model') + 1] == 'opus'
    assert command[command.index('--setting-sources') + 1] == ''  # still no settings file is read
    assert not any('KEEPMARK' in word for word in command)


def test_the_model_of_the_agent_goes_first(tmp_path: Path) -> None:
    _settings('{"model": "opus"}')
    command = ClaudeCode().command(_order(tmp_path, model='sonnet'))

    assert [command[at + 1] for at, word in enumerate(command) if word == '--model'] == ['sonnet']


def test_a_session_in_the_cloud_gets_it_too(tmp_path: Path) -> None:
    _settings('{"model": "opus"}')
    ClaudeCloud().command(_order(tmp_path))

    assert json.loads((tmp_path / 'order.json').read_text())['model'] == 'opus'


@pytest.mark.parametrize('text', ['', 'no json', '[]', '{}', '{"model": 3}', '{"model": "--settings"}'])
def test_without_a_usable_choice_no_model_is_named(tmp_path: Path, text: str) -> None:
    _settings(text)

    assert machine_model() == ''
    assert '--model' not in ClaudeCode().command(_order(tmp_path))


def test_the_hub_keeps_what_the_machine_says_of_it() -> None:
    assert _kept({'name': 'box', 'model': 'opus'})['model'] == 'opus'
