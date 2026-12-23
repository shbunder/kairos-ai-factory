"""KAI-277: builders and reviewers ask the owner only what the owner can answer without knowing the code.

A question on how something is built (whether one ticket's done_when can be met by the way of building)
is written on the ticket. The texts that say so are the two roles, the tool `ask_owner` and the page of
how it works; these tests hold each of them, so that they agree and that a change of one shows here.
"""

import asyncio
from pathlib import Path

from kairos.door import Door
from kairos.floor import words as floor_words
from kairos.settings import Settings
from kairos.store import Store
from kairos.tools import make_tools

ROOT = Path(__file__).parents[1]
EXAMPLE = 'Is it enough that only the git files that change its behaviour are closed to sessions'
TEST = 'would somebody who has never seen the code know what each answer changes'


def test_the_builder_and_the_reviewer_write_a_question_on_how_it_is_built_on_the_ticket(
    store: Store, project: str
) -> None:
    for role in ('builder', 'reviewer'):
        text = floor_words.role_text(store, project, role)
        # The owner's: what "done" means. Not the owner's: whether one ticket's done_when can be met.
        assert 'What "done" means for the project is the owner\'s' in text, role
        assert "done_when can be met by this way of building is not the owner's" in text, role
        assert 'comment' in text and 'what you advise' in text, role
        # Advice may not go to the owner: the test, and the example of what does not go to them.
        assert TEST in text, role
        assert EXAMPLE in text, role
        assert 'Nobody who has not read the code knows' in text, role
        assert 'The orchestrator reads' in text and 'in plain words' in text, role


def test_the_builder_and_the_reviewer_stop_without_handing_on_for_an_unmet_done_when(
    store: Store, project: str
) -> None:
    builder = floor_words.role_text(store, project, 'builder')
    reviewer = floor_words.role_text(store, project, 'reviewer')
    # Not a problem of the code, so not sent back: the ticket stays where the session left it.
    assert 'cannot be met by the way you build' in builder
    assert 'then stop, leaving the ticket in building without handing it on' in builder
    assert 'do not ask the owner' in builder.lower()
    assert 'cannot be met by the way it was built' in reviewer
    assert 'do not ask the owner about it' in reviewer
    assert 'then stop, leaving the ticket in built without handing it on' in reviewer


def test_the_builder_without_a_way_to_show_done_comments_and_stops_and_does_not_ask(
    store: Store, project: str
) -> None:
    text = floor_words.role_text(store, project, 'builder')
    step = next(line for line in text.splitlines() if line.startswith('2. '))
    assert '`comment`' in step and 'stop' in step and 'ask_owner' not in step


def test_where_the_coordinator_is_off_the_roles_say_who_is_woken_and_who_is_not(
    store: Store, project: str
) -> None:
    builder = floor_words.role_text(store, project, 'builder')
    reviewer = floor_words.role_text(store, project, 'reviewer')
    for text in (builder, reviewer):
        assert 'turned `coordinator` off' in text
        assert 'wait on the board' in text
    assert 'nobody is woken by a comment or by a stop' in builder
    assert 'the orchestrator is woken when you stop without handing the ticket on' in builder
    assert 'nobody is woken by a comment or by a stop' in reviewer
    assert 'a failed result wakes nobody on its own' in reviewer
    assert 'wakes the orchestrator, and it reads your comment then' in reviewer


def test_the_ask_owner_tool_says_what_does_not_go_to_the_owner(store: Store) -> None:
    tools = asyncio.run(make_tools(store, Door(store, Settings(data=store.folder))).list_tools())
    text = next(tool.description or '' for tool in tools if tool.name == 'ask_owner')
    assert TEST in text
    assert EXAMPLE in text
    assert 'Comment it on the ticket instead' in text
    assert 'what "done" means for the project is theirs' in text


def test_how_it_works_says_the_same_as_the_roles() -> None:
    text = (ROOT / 'docs/how-it-works.md').read_text()
    assert '**A question on how something is built is not asked of the owner.**' in text
    assert 'what "done" means for the project, such as whether a review or a test on a real device' in text
    assert TEST in text
    assert 'A done_when that the way of building cannot meet' in text
    assert (
        'Nobody is woken by a builder that stops or by a reviewer '
        'whose result sends a ticket back to Building' in text
    )
    assert 'a session that moves a ticket, starts, ends, comments or asks you' in text
    assert 'a builder leaves it in Building, a reviewer in Built' in text
    assert '**Every session on a ticket ends with a result.**' in text
    assert '`finish`: `success` or' in text
    assert 'Kairos keeps the commit, the machine, and when the session started' in text
    assert 'whose start is refused gets the result' in text
    assert '"could not run" with the reason, written by Kairos.' in text
    assert 'ticket shows its results, newest first.' in text
