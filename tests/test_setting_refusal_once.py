"""A start refused for a setting is one line on the page, not one line for each try. The same refusal
again while its line stands adds none; a start that goes through writes that it cleared the refusal."""

from collections.abc import Callable

import pytest
from conftest import Floor, until

from kairos import tickets_write
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.who import OWNER


def refuse_settings(it: Floor, monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """The folder's settings differ from main until `state['refuse']` is set to False."""
    state = {'refuse': True}

    def same_settings(project: str, base: str, folder: object) -> None:
        if state['refuse']:
            raise Refused('This folder has Claude settings that differ from main.')

    monkeypatch.setattr(it.runner.spaces, 'same_settings', same_settings)
    return state


def lines(it: Floor, kind: str) -> list[str]:
    return [
        row['text']
        for row in it.store.all(
            'SELECT text FROM activity WHERE project = ? AND kind = ? ORDER BY id', 'thing', kind
        )
    ]


def test_a_refused_start_is_one_line_and_the_same_refusal_adds_none(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    state = refuse_settings(it, monkeypatch)
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')

    first = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(first, 'failed')
    (said,) = lines(it, 'refused')
    assert 'differ from main' in said and 'Change the setting named above' in said

    second = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(second, 'failed')
    assert lines(it, 'refused') == [said]  # the same refusal again: no new line
    assert lines(it, 'cleared') == []

    state['refuse'] = False
    third = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(third, 'working')
    until(lambda: len(lines(it, 'cleared')) == 1)  # a start that goes through clears it, once
    assert lines(it, 'refused') == [said]
    assert 'no longer holds' in lines(it, 'cleared')[0]


def test_a_refusal_after_it_was_cleared_is_shown_again(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    state = refuse_settings(it, monkeypatch)
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'failed')
    state['refuse'] = False
    it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'working')
    until(lambda: len(lines(it, 'cleared')) == 1)
    state['refuse'] = True
    tickets_write.add(it.store, OWNER, 'thing', 'Paint again', key='T-2')  # T-1 is still at work
    it.reaches(floor_sessions.start(it.store, OWNER, 'thing', 'T-2')['id'], 'failed')
    assert len(lines(it, 'refused')) == 2  # a new refusal after a cleared one is news again
