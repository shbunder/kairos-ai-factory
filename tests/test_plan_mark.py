"""A machine gives one mark of its Claude account, made from the sign-in's email and organisation id by a
one-way hash. Two machines on one account give the same mark. The email, the id and the name are not in what
the machine reports. Made-up answers of `claude auth status` stand in for the real sign-in, not read here."""

import json
from typing import Any

import pytest

from kairos.runner.agents import claude_code
from kairos.runner.agents.claude_code import ClaudeCode, _account

EMAIL = 'pat.example@invalid.example'
ORG = '6f1c2d3e-4a5b-4c6d-8e7f-0123456789ab'
HEX = set('0123456789abcdef')


def signed_in(login: dict[str, Any]) -> Any:
    """`ask`, as this machine would answer: the sign-in's answer is made up, and the plan reads 40%."""

    def ask(*command: str, **_: Any) -> str:
        if command[:3] == ('claude', 'auth', 'status'):
            return json.dumps(login)
        if '/usage' in command:
            return 'Current week (all models): 40% used · resets Dec 25, 2am (UTC)'
        return '9.9.9 (Claude Code)'

    return ask


def full(**changes: Any) -> dict[str, Any]:
    return {'loggedIn': True, 'authMethod': 'claude.ai', 'email': EMAIL, 'orgId': ORG, **changes}


def test_two_machines_on_one_account_give_the_same_mark() -> None:
    assert _account(full()) == _account(full())
    assert _account(full(email=EMAIL.upper())) == _account(
        full()
    )  # the case of an address is not the account


def test_another_organisation_or_another_person_gives_another_mark() -> None:
    assert _account(full(orgId='another-org')) != _account(full())
    assert _account(full(email='other@invalid.example')) != _account(full())


def test_the_mark_is_a_hex_hash_that_does_not_say_the_email_or_the_id() -> None:
    mark = _account(full())
    assert len(mark) == 64 and set(mark) <= HEX
    assert EMAIL not in mark and ORG not in mark


@pytest.mark.parametrize(
    'login',
    [
        full(loggedIn=False),  # signed out
        full(email=None),  # an API key has no email
        {'loggedIn': True, 'authMethod': 'api_key'},
        full(orgId=None),  # no organisation: the email alone is not told apart from another's
        full(email=''),
        {'email': EMAIL, 'orgId': ORG},  # no word that it is signed in: no mark either
    ],
)
def test_a_machine_without_both_gives_no_mark(login: dict[str, Any]) -> None:
    assert _account(login) == ''


def test_the_state_of_a_runner_gives_the_mark_and_neither_the_email_nor_the_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(claude_code, 'ask', signed_in(full()))
    out = ClaudeCode().state({})
    assert out['account'] == _account(full())
    told = json.dumps(out)
    assert EMAIL not in told and ORG not in told and 'pat.example' not in told


def test_a_signed_out_machine_says_no_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_code, 'ask', signed_in(full(loggedIn=False)))
    assert 'account' not in ClaudeCode().state({})


def test_each_plan_line_says_when_it_was_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_code, 'ask', signed_in(full()))
    (line,) = ClaudeCode().state({})['plan']
    assert type(line['seen']) is int and line['seen'] > 0
