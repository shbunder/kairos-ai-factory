"""Somebody types in a lead's window at the moment a message from the page arrives. Both are told to the lead,
and the typed words come to the page."""

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from test_told_once import App, app  # noqa: F401

from kairos.runner.agents import claude_seen
from kairos.runner.agents.claude_code import ClaudeCode

OURS = 'Kairos | the owner wrote to you\n\nOne word: SWIFT'
RULE = '─' * 40


DIALOG = f"""● Bash(touch /tmp/made)
  ⎿  Waiting…
{RULE}
 Bash command
 Create empty marker file
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 touch /tmp/made
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and always allow access to /tmp from this project
   3. No
 tab to amend · esc to cancel
"""
HELP = f"""     2
  Shortcuts
  ! for shell mode        esc twice to clear input
  ←/→ to switch · esc to close
❯\xa0
{RULE}
  ⏸ manual mode on · ? for shortcuts
"""
SEARCH = f"""● Said
❯ Try
{RULE}
❯\xa0
{RULE}
  search prompts:   ⏸ manual mode on
"""
TRANSCRIPT = f"""● Bash(touch /tmp/made)
  ⎿  Interrupted
{RULE}
  Showing detailed transcript · ctrl+o to toggle · ctrl+e to show all
"""
NOT_READY = {'question': DIALOG, 'menu': HELP, 'search': SEARCH, 'transcript': TRANSCRIPT}


class Stuck(Exception):
    """The window was looked at too often: a message waited where it should have gone."""


class Box:
    """Claude Code's input line in a window, as 2.1.352 shows it. Words typed in the line stay there; what is
    sent with Enter is all that the line holds. `cover`: what is shown instead of the input line, a question or
    a menu, until it is answered; while so, no key may be sent to the window. `busy`: a turn runs."""

    def __init__(self, draft: str = '') -> None:
        self.draft = draft
        self.sent: list[str] = []
        self.keyed: list[str] = []  # every command sent to the window
        self.stood: list[str] = []  # what stood in the input line when each command was sent
        self.cover: str | None = None
        self.busy = False
        self.looks: list[Callable[[], None]] = []  # what somebody does after each look at the window
        self.before_ours: Callable[[], None] = lambda: None
        self.gone = False
        self.captures = 0
        self._buffer = ''

    def enter(self) -> None:
        if self.draft:
            self.sent.append(self.draft)
            self.draft = ''

    def clear(self) -> None:
        """Somebody sends or clears what stands there, in the window."""
        self.draft = ''

    def types(self, text: str) -> None:
        self.draft += text

    def tmux(self, *words: str, text: str | None = None) -> str:
        if words[0] == 'load-buffer':
            self._buffer = text or ''
        elif words[0] == 'capture-pane':
            if self.gone:
                raise RuntimeError('tmux capture-pane: no such window')
            self.captures += 1
            if self.captures > 500:
                raise Stuck('still waiting after 500 looks')
            shown = self.cover if self.cover is not None else self._screen()
            if self.looks:
                self.looks.pop(0)()
            return shown
        else:
            self.keyed.append(' '.join(words))
            self.stood.append(self.draft)
            if self.cover is not None:  # a question or a menu takes no words; and nothing else is sent to Claude
                return ''
            self.before_ours()
            for one in ' '.join(words).split(' ; '):  # in one go: nobody's keys come between these
                if one.startswith('paste-buffer'):
                    self.draft += self._buffer
                else:
                    self.enter()
        return ''

    def _screen(self) -> str:
        there = self.draft.replace('\n', '\n  ') or '\x1b[2mTry "fix lint errors"\x1b[0m'
        foot = '  ⏸ manual mode on · ? for shortcuts'
        if self.busy:
            foot = '  ⏸ manual mode on · esc to interrupt'
        return f'● Said\n\x1b[38;5;244m{RULE} t ─\n\x1b[39m❯\xa0{there}\n\x1b[38;5;244m{RULE}\n{foot}\n\n'


@pytest.fixture
def says(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Box], None]:
    time = [0.0]
    monkeypatch.setattr(claude_seen.time, 'sleep', lambda s: time.__setitem__(0, time[0] + s))
    monkeypatch.setattr(claude_seen.time, 'monotonic', lambda: time[0])

    def say(box: Box) -> None:
        monkeypatch.setattr(claude_seen, 'tmux', box.tmux)
        claude_seen.Window('w', tmp_path, '').say(OURS)

    return say


def test_a_message_waits_while_words_stand_and_goes_in_alone_after(says: Callable[[Box], None]) -> None:
    box = Box('Half\ntyped wor')
    box.looks = [lambda: None] * 5 + [box.clear]  # the owner sends or clears what stands there
    says(box)
    assert box.stood == [''] * len(box.stood) and box.sent == [OURS]  # nothing went in over the words


def test_words_standing_in_the_line_are_never_sent_with_ours(says: Callable[[Box], None]) -> None:
    box = Box('Half typed')
    box.looks = [lambda: None] * 3
    with pytest.raises(Stuck):  # it keeps waiting: nothing is sent, and nothing is cleared for it
        says(box)
    assert box.keyed == [] and box.sent == [] and box.draft == 'Half typed'


def test_a_turn_running_is_waited_for(says: Callable[[Box], None]) -> None:
    box = Box()
    box.busy = True
    before = []
    box.looks = [lambda: None] * 5 + [lambda: (before.append(len(box.keyed)), setattr(box, 'busy', False))]
    says(box)
    assert before == [0] and box.sent == [OURS]


def test_a_grey_suggestion_in_the_empty_line_does_not_make_it_wait(says: Callable[[Box], None]) -> None:
    box = Box()  # shows 'Try "fix lint errors"' dim
    says(box)
    assert box.sent == [OURS] and box.stood == ['']
    assert box.captures <= 2  # sent at the first look


def test_nothing_is_put_aside_or_cleared_for_a_message(says: Callable[[Box], None]) -> None:
    box = Box('Half typed')
    box.looks = [lambda: None] * 3 + [box.clear]
    says(box)
    assert all(
        command.startswith('paste-buffer') or command.endswith('Enter') for command in box.keyed
    ), box.keyed
    assert not any('C-s' in command or 'Escape' in command for command in box.keyed)


def test_words_typed_in_the_last_instant_before_the_paste_are_known_as_one(says: Callable[[Box], None]) -> None:
    """The gap that is left: words typed after the last look and before the paste are sent in one message
    with ours. Claude Code takes both as one, and `Asked.typed` tells the page what was typed."""
    box = Box()
    box.before_ours = lambda: box.types('One word: ROBIN')
    says(box)
    assert box.sent == [f'One word: ROBIN{OURS}']


def user(text: str) -> str:
    return json.dumps({'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': text}})


@pytest.mark.parametrize(
    'together',
    [
        f'One word:\nROBIN{OURS}',
        f'{OURS}One word:\nROBIN',
        f'One word:\nROBIN\n\n<pasted_content id="4f85">\n{OURS}\n</pasted_content id="4f85">\n',
    ],
)
def test_when_they_did_become_one_message_both_are_known(together: str) -> None:
    asked = claude_seen.Asked()
    asked.add(OURS, '1')
    heard = [ClaudeCode().read(told) for told in asked.read(user(together))]
    assert [id for one in heard for id in one.read] == ['1'] and asked.waits == []
    assert [line for one in heard for line in one.lines] == [{'kind': 'typed', 'text': 'One word:\nROBIN'}]
    assert asked.shows


def test_two_of_ours_in_one_message_are_both_read() -> None:
    asked = claude_seen.Asked()
    asked.add(OURS, '1')
    asked.add(f'{OURS} and SWALLOW', '2')
    heard = [ClaudeCode().read(told) for told in asked.read(user(f'A {OURS} and SWALLOW B {OURS} C'))]
    assert sorted(id for one in heard for id in one.read) == ['1', '2']
    assert re.split(r'\s+', heard[-1].lines[0]['text']) == ['A', 'B', 'C']


def test_somebody_may_quote_what_it_was_told() -> None:
    asked = claude_seen.Asked()
    asked.add(OURS, '1')
    asked.read(user(OURS))
    (told,) = asked.read(user(f'What is this: {OURS}'))
    assert json.loads(told)['text'] == f'What is this: {OURS}'


def test_one_message_of_both_comes_to_the_page_once_around_a_restart(app: App) -> None:  # noqa: F811
    app.window.asked.add(OURS, '1')
    app.types(f'ROBIN{OURS}')
    app.looks(lost=True)
    app.open()
    app.looks()
    assert app.page() == ['ROBIN']
    app.open(told='')
    app.looks()
    assert app.page() == ['ROBIN']


def answered_after(box: Box, looks: int) -> list[int]:
    """Somebody answers what covers the input line after this many looks: the line is back. Returns how many
    keys had been sent to the window by then."""
    before: list[int] = []

    def answer() -> None:
        before.append(len(box.keyed))
        box.cover = None

    box.looks = [lambda: None] * looks + [answer]
    return before


def test_box_tells_a_missing_input_line_from_an_empty_one() -> None:
    assert claude_seen.box(Box()._screen()) == ''  # idle: an empty input line
    busy = Box()._screen().replace('? for shortcuts', 'esc to interrupt')
    assert claude_seen.box(busy) == ''  # and at work
    assert claude_seen.box(Box('half')._screen()) == 'half'
    back = Box('half typed words')._screen().replace('? for shortcuts', '')  # a draft back in the line
    assert claude_seen.box(back) == 'half typed words'
    shell = (
        Box('!echo hi')
        ._screen()
        .replace('❯\xa0', '!\xa0')
        .replace(  # shell mode: put aside first
            '? for shortcuts', 'for shell mode'
        )
    )
    assert claude_seen.box(shell) and claude_seen.box(shell).startswith('!')
    bare = Box('')._screen().replace('❯\xa0', '!\xa0').replace('? for shortcuts', 'for shell mode')
    assert claude_seen.box(bare) is None
    for kind, shown in NOT_READY.items():
        assert claude_seen.box(shown) is None, kind


@pytest.mark.parametrize('kind', list(NOT_READY))
def test_nothing_is_sent_while_a_question_or_menu_is_open(says: Callable[[Box], None], kind: str) -> None:
    box = Box('')
    box.cover = NOT_READY[kind]
    before = answered_after(
        box, 60
    )  # 60 looks are more than the fifteen seconds a message may wait while typed
    says(box)
    assert before == [0]  # nothing was sent while it stood open, and the message waited for the answer
    assert box.sent == [OURS]


def test_a_window_that_is_gone_sends_nothing_and_says_so(says: Callable[[Box], None]) -> None:
    box = Box('')
    box.gone = True
    with pytest.raises(RuntimeError):
        says(box)
    assert box.keyed == []
