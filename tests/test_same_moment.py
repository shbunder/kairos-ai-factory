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


class Box:
    """Claude Code's input line in a window, as 2.1.352 was seen to do: Ctrl+S puts a draft aside, or brings
    it back into an empty line, and what is sent brings it back too. `cover`: what is shown instead of the
    input line, a question or a menu, until it is answered; while so, no key may be sent to the window."""

    def __init__(self, draft: str = '', aside: str = '') -> None:
        self.draft, self.aside = draft, aside
        self.sent: list[str] = []
        self.keyed: list[str] = []  # every key or paste sent to the window
        self.cover: str | None = None
        self.looks: list[Callable[[], None]] = []  # what somebody does after each look at the window
        self.before_ours: Callable[[], None] = lambda: None
        self.gone = False
        self._buffer = ''

    def enter(self) -> None:
        if self.draft:
            self.sent.append(self.draft)
            self.draft, self.aside = self.aside, ''

    def away(self) -> None:
        if self.draft:
            self.draft, self.aside = '', self.draft
        else:
            self.draft, self.aside = self.aside, ''

    def types(self, text: str) -> None:
        self.draft += text

    def tmux(self, *words: str, text: str | None = None) -> str:
        if words[0] == 'load-buffer':
            self._buffer = text or ''
        elif words[0] == 'capture-pane':
            if self.gone:
                raise RuntimeError('tmux capture-pane: no such window')
            shown = self.cover if self.cover is not None else self._screen()
            if self.looks:
                self.looks.pop(0)()
            return shown
        else:
            self.keyed.append(' '.join(words))
            if (
                self.cover is not None
            ):  # a question or a menu takes no words; and nothing else is sent to Claude
                return ''
            self.before_ours()
            for one in ' '.join(words).split(' ; '):  # in one go: nobody's keys come between these
                if one.startswith('paste-buffer'):
                    self.draft += self._buffer
                else:
                    {'Enter': self.enter, 'C-s': self.away}[one.split()[-1]]()
        return ''

    def _screen(self) -> str:
        there = self.draft.replace('\n', '\n  ') or '\x1b[2mTry "fix lint errors"\x1b[0m'
        foot = '  ⏸ manual mode on · ? for shortcuts' + (' · draft stashed' if self.aside else '')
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


def test_a_message_waits_for_somebody_who_is_typing(says: Callable[[Box], None]) -> None:
    box = Box('One word')
    box.looks = [lambda: box.types(': ROBIN'), lambda: None, box.enter]
    says(box)
    assert box.sent == ['One word: ROBIN', OURS] and not box.draft


def test_words_left_half_typed_are_not_sent_along_and_stay(says: Callable[[Box], None]) -> None:
    box = Box('Half\ntyped wor')
    says(box)
    assert (box.sent, box.draft, box.aside) == ([OURS], 'Half\ntyped wor', '')


def test_keys_between_the_look_and_the_message_stay_apart(says: Callable[[Box], None]) -> None:
    box = Box()
    box.before_ours = lambda: box.types('One word: ROBIN')
    says(box)
    box.enter()
    assert box.sent == [OURS, 'One word: ROBIN']


def test_it_does_not_wait_forever_for_one_who_goes_on_typing(says: Callable[[Box], None]) -> None:
    box = Box('a')
    box.looks = [lambda: box.types('a')] * 1000
    says(box)
    assert box.sent == [OURS] and len(box.looks) > 900


def test_a_draft_somebody_put_aside_is_never_lost(says: Callable[[Box], None]) -> None:
    box = Box(aside='Old')
    says(box)
    assert (box.sent, box.draft) == ([OURS], 'Old')
    box = Box('New', aside='Old')  # there is room for one
    says(box)
    assert (box.sent, box.draft) == ([f'New{OURS}'], 'Old')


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
