"""What the runner says when git fails while it carries the owner's credential helper. Git's own words, and
the words a helper prints, are kept nowhere: the runner says one of its own sentences, with the address and
no sign-in in it. Three helpers are tried against the made-up https server of test_https_sign_in: one that
is missing, one that prints its own text in pieces, and one whose credentials the server refuses. Each is
looked at where the words go: the error the runner raises (its log line is that text, and the settings
page's fetch status is the same), and the push check the hub gets. The challenger's reading and the cloud's
git are looked at too."""

import os
from pathlib import Path

import pytest
from test_https_sign_in import GIVES, PASSWORD, USER, helper, spaces, write_gitconfig
from test_https_sign_in import server as made_up_server

from kairos.errors import Refused
from kairos.runner import reading
from kairos.runner.agents.claude_cloud import Cloud
from kairos.runner.workspace import NO_ANSWER_FAULT, OTHER_FAULT, SIGN_IN_FAULT

PROJECT = 'thing'
MISSING = '/nonexistent/made-up-helper-that-is-not-there'
PIECES = ('made-up-piece-one', 'made-up-piece-two', 'made-up-piece-three')


server = made_up_server  # the made-up https server, as a fixture of this module


def pieces_script(tmp: Path) -> str:
    """A helper that prints its own words in pieces, to its error output, and gives nothing."""
    body = f"printf '{PIECES[0]} ' >&2\nprintf '{PIECES[1]}\\n' >&2\nprintf '{PIECES[2]}\\n' >&2\nexit 1\n"
    return helper(tmp, 'pieces', body)


def refused_by_the_server(tmp: Path) -> str:
    """A helper that gives credentials the made-up server does not accept."""
    body = "printf 'username=made-up-user\\npassword=made-up-wrong\\n'\n"
    return helper(tmp, 'refused', body)


def session_environment() -> dict[str, str]:
    """What the settings page's push check is given: what a session is given, here the path and the trust."""
    return {'PATH': os.environ['PATH'], 'GIT_SSL_CAINFO': os.environ['GIT_SSL_CAINFO']}


def assert_only_kairos_words(said: str, *forbidden: str) -> None:
    for word in (
        *forbidden,
        'fatal',
        'error:',
        'git clone',
        'git fetch',
        'git ls-remote',
        'git push',
        'made-up-wrong',
        PASSWORD,
        *PIECES,
        MISSING,
    ):
        assert word not in said, f'git or helper words in what the runner says: {word!r}: {said!r}'


def test_a_missing_helper_says_only_the_runners_words(server: str, tmp_path: Path) -> None:
    """The owner's helper is not there. The error, its log line and the push status say the sign-in sentence,
    with the address, and nothing of git's words or the path of the helper."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    ws.refresh(PROJECT, server)  # the clone is made with a helper that works
    write_gitconfig(f'[credential]\n\thelper = {MISSING}\n')

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, server)

    assert no.value.said == SIGN_IN_FAULT.format(where=server)
    assert_only_kairos_words(no.value.said)
    pushed = ws.cannot_push(PROJECT, server, session_environment())  # the settings check, on the clone
    assert pushed == SIGN_IN_FAULT.format(where=server)
    assert_only_kairos_words(pushed)


def test_a_helper_that_prints_its_own_text_in_pieces_says_only_the_runners_words(
    server: str, tmp_path: Path
) -> None:
    """The helper prints three pieces of its own words to the error output and fails. None of the pieces is in
    what the runner raises, nor in the push status: the runner keeps git's and the helper's words nowhere."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    ws.refresh(PROJECT, server)
    write_gitconfig(f'[credential]\n\thelper = {pieces_script(tmp_path)}\n')

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, server)

    assert no.value.said == SIGN_IN_FAULT.format(where=server)
    assert_only_kairos_words(no.value.said)
    pushed = ws.cannot_push(PROJECT, server, session_environment())
    assert pushed == SIGN_IN_FAULT.format(where=server)
    assert_only_kairos_words(pushed)


def test_a_helper_the_server_refuses_says_only_the_runners_words(server: str, tmp_path: Path) -> None:
    """The helper gives credentials the server refuses: git says `Authentication failed`. The runner says the
    sign-in sentence, and neither the refusal nor the wrong credentials appear."""
    write_gitconfig(f'[credential]\n\thelper = {refused_by_the_server(tmp_path)}\n')
    ws = spaces(tmp_path)

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, server)

    assert no.value.said == SIGN_IN_FAULT.format(where=server)
    assert_only_kairos_words(no.value.said, 'Authentication failed')


def test_no_answer_says_the_no_answer_sentence_with_the_address_and_no_sign_in(tmp_path: Path) -> None:
    """A helper is there and the address does not answer. The address is shown without its sign-in."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential "https://127.0.0.1:9"]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    address = f'https://{USER}:{PASSWORD}@127.0.0.1:9/thing.git'

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, address)

    assert no.value.said == NO_ANSWER_FAULT.format(where='https://127.0.0.1:9/thing.git')
    assert USER not in no.value.said and PASSWORD not in no.value.said


def test_something_else_says_the_other_sentence(tmp_path: Path) -> None:
    """A helper is there, and git cannot do what it was asked of a local address that holds no repository."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    address = (tmp_path / 'made-up-nothing-here').as_uri()

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, address)

    assert no.value.said == OTHER_FAULT.format(where=address)


def test_the_challengers_reading_says_no_words_of_the_helper(tmp_path: Path) -> None:
    """The challenger's git reads carry no credential helper, and their error output is kept nowhere: a read
    of a commit that is not there says the runner's own sentence, with the helper's text in none of it."""
    gives = helper(tmp_path, 'read', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    git_dir = tmp_path / 'no-repo.git'
    git_dir.mkdir()

    with pytest.raises(Refused) as no:
        reading.Files(git_dir, '0' * 40)

    assert gives not in no.value.said and 'fatal' not in no.value.said
    assert_only_kairos_words(no.value.said)


def test_the_cloud_says_the_runners_words_when_its_git_fails(server: str, tmp_path: Path) -> None:
    """The cloud's git in a session's folder carries the owner's helper. Its failure is the runner's words,
    with no address of a session's (it names the project's repository, since a session can write its
    origin)."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    folder = ws.for_branch(
        PROJECT, server, 'main', 'story/T-50'
    )  # with a helper that works, the folder is made
    write_gitconfig(f'[credential]\n\thelper = {pieces_script(tmp_path)}\n')
    notes = tmp_path / 'notes'
    notes.mkdir()
    cloud = Cloud(folder, notes, {'PATH': os.environ['PATH']})

    with pytest.raises(RuntimeError) as problem:
        cloud.git('fetch', '--quiet', server)

    assert str(problem.value) == SIGN_IN_FAULT.format(where='the repository of the project')
    assert_only_kairos_words(str(problem.value))
