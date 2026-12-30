"""What the runner says when git fails while it carries the owner's credential helper. Git's own words, and
the words a helper prints, are kept nowhere: the runner says one of its own sentences, which name no
address and no sign-in in it. Three helpers are tried against the made-up https server of
test_https_sign_in: one that is missing, one that prints its own text in pieces, and one whose credentials
the server refuses. Each is looked at where the words go: the error the runner raises (its log line is that
text, and the settings page's fetch status is the same), and the push check the hub gets. The challenger's
reading and the cloud's git are looked at too."""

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
    and nothing of git's words or the path of the helper."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    ws.refresh(PROJECT, server)  # the clone is made with a helper that works
    write_gitconfig(f'[credential]\n\thelper = {MISSING}\n')

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, server)

    assert no.value.said == SIGN_IN_FAULT
    assert_only_kairos_words(no.value.said)
    pushed = ws.cannot_push(PROJECT, server, session_environment())  # the settings check, on the clone
    assert pushed == SIGN_IN_FAULT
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

    assert no.value.said == SIGN_IN_FAULT
    assert_only_kairos_words(no.value.said)
    pushed = ws.cannot_push(PROJECT, server, session_environment())
    assert pushed == SIGN_IN_FAULT
    assert_only_kairos_words(pushed)


def test_a_helper_the_server_refuses_says_only_the_runners_words(server: str, tmp_path: Path) -> None:
    """The helper gives credentials the server refuses: git says `Authentication failed`. The runner says the
    sign-in sentence, and neither the refusal nor the wrong credentials appear."""
    write_gitconfig(f'[credential]\n\thelper = {refused_by_the_server(tmp_path)}\n')
    ws = spaces(tmp_path)

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, server)

    assert no.value.said == SIGN_IN_FAULT
    assert_only_kairos_words(no.value.said, 'Authentication failed')


def test_no_answer_says_the_no_answer_sentence_and_no_address(tmp_path: Path) -> None:
    """A helper is there and the address does not answer: the sentence names no address, sign-in or not."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential "https://127.0.0.1:9"]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    address = f'https://{USER}:{PASSWORD}@127.0.0.1:9/thing.git'

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, address)

    assert no.value.said == NO_ANSWER_FAULT
    assert USER not in no.value.said and PASSWORD not in no.value.said


def test_something_else_says_the_other_sentence(tmp_path: Path) -> None:
    """A helper is there, and git cannot do what it was asked of a local address that holds no repository."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    address = (tmp_path / 'made-up-nothing-here').as_uri()

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, address)

    assert no.value.said == OTHER_FAULT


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

    assert str(problem.value) == SIGN_IN_FAULT
    assert_only_kairos_words(str(problem.value))


@pytest.mark.parametrize('name', ['GIT_ASKPASS', 'SSH_ASKPASS'])
def test_the_runners_git_never_asks_for_a_password_through_a_program(
    name: str, server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The terminal of an editor sets such a program, which opens a window and waits for somebody. The runner
    says that the sign-in fails instead, and the program is not started."""
    asked = tmp_path / 'asked'
    monkeypatch.setenv(name, str(helper(tmp_path, 'asks', f'touch {asked}')))
    write_gitconfig('')

    with pytest.raises(Refused):
        spaces(tmp_path).for_branch(PROJECT, server, 'main', 'story/T-51')

    assert not asked.exists()


# A sign-in written oddly, with a space, a "/", an "@" and a "%". Git reads an address only when the sign-in
# is percent-encoded (a raw "/" ends its host part), so both written forms are tried: the decoded pieces and
# the encoded ones must be in none of the runner's words.
ODD_USER = 'made up/user@x'
ODD_PASSWORD = 'sekret/pa@ss%word x'
ENCODED_USER = 'made%20up%2Fuser%40x'
ENCODED_PASSWORD = 'sekret%2Fpa%40ss%25word%20x'
ODD_PIECES = (
    'made up',
    'user@x',
    'made%20up',
    'user%40x',
    'sekret',
    'pa@ss',
    'pa%40ss',
    '%word',
    '%25word',
    'word x',
    'word%20x',
    'sekret/pa@ss%word x',
    ENCODED_PASSWORD,
    ENCODED_USER,
)


@pytest.mark.parametrize('kind', ['refused', 'no answer', 'other'])
def test_an_odd_address_with_a_sign_in_shows_none_of_the_sign_in(
    server: str, tmp_path: Path, kind: str
) -> None:
    """An address with a sign-in written oddly, through each kind of fault. No piece of the sign-in is in the
    error the runner raises (the log line is the same text), nor in the push status the hub gets: the
    sentences name no address at all."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    ws.refresh(PROJECT, server)  # the clone exists, so the settings check runs on it
    host = server.split('/thing.git')[0].split('://')[1]
    address = {
        'refused': f'https://{ENCODED_USER}:{ENCODED_PASSWORD}@{host}/thing.git',
        'no answer': f'https://{ENCODED_USER}:{ENCODED_PASSWORD}@127.0.0.1:9/thing.git',
        # a name the made-up certificate does not cover: a TLS fault, which is none of the other kinds
        'other': f'https://{ENCODED_USER}:{ENCODED_PASSWORD}@localhost:{host.split(":")[1]}/thing.git',
    }[kind]

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, address)
    pushed = ws.cannot_push(PROJECT, address, session_environment())

    expected = {'refused': SIGN_IN_FAULT, 'no answer': NO_ANSWER_FAULT, 'other': OTHER_FAULT}[kind]
    assert no.value.said == expected, no.value.said
    assert pushed == expected, pushed
    for text in (no.value.said, pushed):
        for piece in ODD_PIECES:
            assert piece not in text, f'a piece of the sign-in is in what the runner says: {piece!r}'


def test_a_raw_odd_address_with_a_sign_in_shows_none_of_the_sign_in(server: str, tmp_path: Path) -> None:
    """The same sign-in written raw, which git cannot read: whatever git says of it, no piece of the sign-in
    is in what the runner raises or what the hub gets."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)
    ws.refresh(PROJECT, server)
    address = f'https://{ODD_USER}:{ODD_PASSWORD}@127.0.0.1:9/thing.git'

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, address)
    pushed = ws.cannot_push(PROJECT, address, session_environment())

    for text in (no.value.said, pushed):
        assert text in (SIGN_IN_FAULT, NO_ANSWER_FAULT, OTHER_FAULT), text
        for piece in ODD_PIECES:
            assert piece not in text, f'a piece of the sign-in is in what the runner says: {piece!r}'
