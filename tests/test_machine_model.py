"""An agent without a model of its own works on the one chosen in Claude Code on its machine (KAI-339)."""

import json
import subprocess
from pathlib import Path

import pytest

from kairos.floor.machines import _kept
from kairos.runner.agents import Order, claude_code
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.runner.agents.claude_code import ClaudeCode, machine_model


def _settings(text: str) -> None:
    file = Path.home() / '.claude' / 'settings.json'  # the test's own home folder, by conftest
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def _order(folder: Path, model: str = '', effort: str = '') -> Order:
    main = folder / 'main'  # the runner's clone, which the memory is read from
    git = ['git', '-C', str(main), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid']
    main.mkdir()
    subprocess.run([*git, 'init', '-q'], check=True)
    subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'main'], check=True)
    return Order(
        's', 'n', 'builder', 'Role text.', folder, folder, 'http://127.0.0.1:9', 'k', {}, {},
        model=model, effort=effort, main=main, main_ref='HEAD',
    )  # fmt: skip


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

    assert machine_model({}) == ''
    assert '--model' not in ClaudeCode().command(_order(tmp_path))


@pytest.mark.parametrize('model', ['claude-opus-4-1@20250805', 'anthropic/claude-opus-4', 'opus[1m]'])
def test_the_long_names_of_other_providers_are_models_too(model: str) -> None:
    _settings(json.dumps({'model': model}))

    assert machine_model({}) == model


def test_the_settings_are_those_the_session_would_use(tmp_path: Path) -> None:
    _settings('{"model": "sonnet"}')
    (tmp_path / 'settings.json').write_text('{"model": "opus"}')

    assert machine_model({'CLAUDE_CONFIG_DIR': str(tmp_path)}) == 'opus'


@pytest.mark.parametrize(('text', 'model'), [('{"model": "opus"}', 'opus'), ('{}', '')])
def test_the_runner_says_which_model_it_is(text: str, model: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _settings(text)
    monkeypatch.setattr(claude_code, 'ask', lambda *command, **more: '')

    assert ClaudeCode().state({})['model'] == model


def test_the_hub_keeps_what_the_machine_says_of_it() -> None:
    assert _kept({'name': 'box', 'model': 'opus'})['model'] == 'opus'
