"""An orchestrator's talk is shortened far sooner than that of any other agent (KAI-372)."""

from pathlib import Path

import pytest
from conftest import clone_of_main

from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode


def _command(
    folder: Path, role: str, resume: bool, lead: bool = False, reads_only: bool = False
) -> list[str]:
    works = folder / 'root' / 'thing' / 'main'  # a clone the runner keeps: a challenger reads its files
    order = Order(
        's', 'n', role, 'Role text.', works, folder, 'http://127.0.0.1:9', 'k', {}, {},
        resume=resume, lead=lead, reads_only=reads_only, commit='a' * 40 if reads_only else '',
        main=clone_of_main(folder / 'main'), main_ref='HEAD',
    )  # fmt: skip
    return ClaudeCode().command(order)


@pytest.mark.parametrize('resume', [False, True])
def test_a_lead_is_started_and_resumed_with_the_limit(tmp_path: Path, resume: bool) -> None:
    command = _command(tmp_path, 'orchestrator', resume, lead=True)

    assert ('--resume' in command) is resume
    assert [command[at + 1] for at, word in enumerate(command) if word == '--autocompact'] == ['150000']


@pytest.mark.parametrize('resume', [False, True])
@pytest.mark.parametrize('role', ['builder', 'reviewer', 'challenger'])
def test_no_other_agent_gets_it(tmp_path: Path, role: str, resume: bool) -> None:
    assert '--autocompact' not in _command(tmp_path, role, resume, reads_only=role == 'challenger')
