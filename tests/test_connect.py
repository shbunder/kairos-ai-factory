"""A machine that joined: its Claude Code is connected in one step, and an old runner is seen."""

import getpass
import io
import json
import os
import re
import signal
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any

import pytest
from conftest import Hub, commit_led_by_zero, listening, until
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from packaging.version import Version

from kairos import PROTOCOL, __version__
from kairos.cli import main
from kairos.errors import Refused
from kairos.floor import machines as floor_machines
from kairos.floor import sessions
from kairos.runner import config
from kairos.store import Row, Store
from kairos.who import make_key

WRONG = 'kairos_agent_Zq7-Xw9_Vt3Kp5Rm8Yb2'
SECRET = 'Hj4Wn6Qx8Lz2'


@pytest.fixture
def runner_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / 'joined' / 'runner.toml'
    monkeypatch.setenv('KAIROS_RUNNER', str(path))
    return path


def run(*words: str, given: tuple[str, ...] = ()) -> None:
    """A command, with these lines as its input."""
    with pytest.MonkeyPatch.context() as here:
        here.setattr(sys, 'stdin', io.StringIO(''.join(f'{line}\n' for line in given)))
        main([*words])


def join(store: Store, address: str, *more: str, given: tuple[str, ...] = ()) -> None:
    key = make_key(store, 'machine', 'mac')
    run('join', address, '--repo', 'github.com/me/*', *more, given=(key, *given))


def shows(text: str, secret: str) -> bool:
    """Is any part of it there? Eight characters in a row are a part: four can stand in ordinary text by
    chance, and then a check that fails now and then teaches people to run it again instead of looking."""
    part = secret.split('_', 2)[-1]
    width = min(8, len(part))
    return any(part[at : at + width] in text for at in range(len(part) - width + 1))


def test_four_characters_of_a_key_in_ordinary_text_are_not_shown_but_a_part_is() -> None:
    secret = 'kairos_agent_Ab3Cd4Ef5Gh6Jk7'
    assert not shows('Ready: the words Cd4E and Ef5G stand here by chance', secret)
    assert shows(f'the key {secret.split("_", 2)[-1][:8]} and more', secret)
    assert shows(f'the key {secret}', secret)


def asked(fake: Path) -> list[Row]:
    return [json.loads(line) for line in fake.read_text().splitlines()] if fake.exists() else []


def _ctrl_c_works() -> None:
    """A shell that runs this test in the background ignores SIGINT, and every program it starts inherits
    that. Python then installs no KeyboardInterrupt, so Ctrl-C does nothing. In a terminal SIGINT is not
    ignored, so this sets what a terminal gives the command."""
    signal.signal(signal.SIGINT, signal.default_int_handler)


def test_joining_prints_the_one_command_and_changes_nothing_in_claude_code(
    store: Store, address: str, fake: Path, runner_toml: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    join(store, address)
    assert '`kairos connect`' in capsys.readouterr().out
    assert asked(fake) == []


@pytest.mark.parametrize('how', ['joined', 'with join', 'not joined'])
def test_one_command_connects_claude_code(
    how: str, store: Store, address: str, fake: Path, runner_toml: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = make_key(store, 'agent', 'mac')
    if how == 'with join':
        join(store, address, '--connect', given=(key,))
    elif how == 'joined':
        join(store, address)
        run('connect', given=(f' {key} ',))
    else:
        run('connect', f'{address}/', given=(key,))
    install, refresh, update, configure = asked(fake)
    assert install['args'][:3] == ['plugin', 'install', 'kairos']
    # Install leaves a plugin that is there as it is, so a second time these two bring the newest.
    assert refresh['args'] == ['plugin', 'marketplace', 'update', 'kairos']
    assert update['args'] == ['plugin', 'update', 'kairos@kairos']
    assert configure['args'][:2] == ['plugin', 'configure']
    assert json.loads(configure['given']) == {'address': address, 'key': key}
    # The key is in no command line, where every program on the machine could read it, and not printed.
    assert key not in json.dumps([install, refresh, update, configure['args']])
    said = capsys.readouterr()
    assert not shows(said.out + said.err, key)
    assert not runner_toml.exists() or key not in runner_toml.read_text()


@pytest.mark.parametrize(
    ('kind', 'why'), [('machine', 'key for Claude Code'), ('owner', 'key for Claude Code'), ('', 'not known')]
)
def test_a_key_that_is_not_for_claude_code_is_not_put_there(
    kind: str, why: str, store: Store, address: str, fake: Path, runner_toml: Path
) -> None:
    join(store, address)
    with pytest.raises(SystemExit, match=why):
        run('connect', given=(make_key(store, kind, 'x') if kind else WRONG,))
    assert asked(fake) == []


def test_connecting_needs_a_machine_that_joined(fake: Path, runner_toml: Path) -> None:
    with pytest.raises(SystemExit, match='has not joined'):
        run('connect', given=(WRONG,))


PAGE = '<html><body><h1>403 Forbidden</h1><p>The proxy says no.</p></body></html>'


@pytest.mark.parametrize(
    ('how', 'said', 'sign_in'),
    [
        ('page403', 'a sign-in may stand in front of it', True),
        ('page409', 'not understood', False),
        ('no json', 'not understood', False),
        ('redirect', 'a redirect (307)', True),
        ('hub words', 'Only a key made for Claude Code opens this.', False),
    ],
)
def test_a_factory_that_refuses_the_key_is_one_plain_sentence(
    how: str, said: str, sign_in: bool, store: Store, fake: Path, runner_toml: Path
) -> None:
    def answer(path: str) -> Response:
        if how == 'redirect':
            return RedirectResponse('https://door.example.com')
        if how == 'no json':
            return HTMLResponse(PAGE, status_code=200)
        if how == 'hub words':
            return JSONResponse({'said': said}, status_code=403)
        return HTMLResponse(PAGE, status_code=int(how[4:]))

    door = FastAPI()
    door.api_route('/{path:path}', methods=['GET', 'POST'])(answer)
    key = make_key(store, 'agent', 'mac')
    with listening(door) as front:
        join(store, front)
        with pytest.raises(SystemExit) as no:
            run('connect', given=(key,))
    told = str(no.value.code)
    assert_one_plain_sentence(told, key)
    assert said in told
    assert ('/mcp and /api/agent' in told and 'docs/install.md' in told) is sign_in
    assert asked(fake) == []


def test_a_factory_that_cannot_be_reached_is_one_plain_sentence(
    store: Store, fake: Path, runner_toml: Path
) -> None:
    join(store, 'http://127.0.0.1:1')  # nothing listens on port 1: the connection is refused
    with pytest.raises(SystemExit) as no:
        run('connect', given=(make_key(store, 'agent', 'mac'),))
    told = str(no.value.code)
    assert told == 'The factory cannot be reached from this machine: check its address.'
    assert_one_plain_sentence(told, WRONG)
    assert asked(fake) == []


def assert_one_plain_sentence(told: str, key: str) -> None:
    assert told and '\n' not in told and told.endswith('.'), told
    assert told.count('. ') == 0, told
    for raw in ('errno', 'refused', '<html', 'traceback', 'proxy says', 'forbidden', 'client error'):
        assert raw not in told.lower(), told
    assert not shows(told, key)


def test_what_claude_code_says_is_told_unless_the_key_is_in_it(
    store: Store, address: str, fake: Path, runner_toml: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    join(store, address)
    key = make_key(store, 'agent', 'mac')
    monkeypatch.setenv('FAKE_PLUGIN_FAILS', 'install')
    with pytest.raises(SystemExit, match='no such thing'):
        run('connect', given=(key,))
    for cut in ('', '30', '50'):  # it may repeat the key whole, or a piece of it
        monkeypatch.setenv('FAKE_PLUGIN_FAILS', 'configure')
        monkeypatch.setenv('FAKE_PLUGIN_CUTS', cut)
        with pytest.raises(SystemExit, match='plugin configure') as no:
            run('connect', given=(key,))
        assert not shows(str(no.value), key)


def test_a_plugin_that_came_from_elsewhere_is_told_with_what_to_do(
    store: Store, address: str, fake: Path, runner_toml: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = make_key(store, 'agent', 'mac')
    monkeypatch.setenv('FAKE_PLUGIN_FAILS', 'install')
    here = {'name': 'kairos', 'source': 'directory', 'path': '/a/folder'}
    monkeypatch.setenv('FAKE_MARKETPLACES', json.dumps([here]))
    with pytest.raises(SystemExit, match='`claude plugin marketplace remove kairos`') as no:
        run('connect', address, given=(key,))
    assert '`kairos connect` again' in str(no.value)
    assert 'claude update' not in str(no.value)
    assert not shows(str(no.value), key)
    # From the right place, or from a Claude Code that does not list them, it is something else.
    right = {'name': 'kairos', 'source': 'github', 'repo': 'shbunder/kairos-ai-factory'}
    for listed in (json.dumps([right]), 'what?'):
        monkeypatch.setenv('FAKE_MARKETPLACES', listed)
        with pytest.raises(SystemExit, match='claude update'):
            run('connect', address, given=(key,))


def test_stopping_while_it_connects_is_one_sentence(
    store: Store, address: str, fake: Path, runner_toml: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = make_key(store, 'agent', 'mac')
    monkeypatch.setenv('FAKE_PLUGIN_WAITS', 'install')
    command = [sys.executable, '-m', 'kairos.cli', 'connect', address]
    pipe = subprocess.PIPE
    with subprocess.Popen(
        command, stdin=pipe, stdout=pipe, stderr=pipe, text=True, start_new_session=True,
        preexec_fn=_ctrl_c_works,
    ) as one:  # fmt: skip
        assert one.stdin
        one.stdin.write(f'{key}\n')
        one.stdin.flush()
        until(lambda: asked(fake))
        os.killpg(one.pid, signal.SIGINT)  # as Ctrl-C does: to every program in the terminal
        out, said = one.communicate(timeout=20)
    assert one.returncode not in (0, None)
    assert said == 'Stopped before Claude Code was connected: run `kairos connect` again.\n'
    assert out == ''


@pytest.mark.parametrize('command', ['connect', 'join'])
@pytest.mark.parametrize(
    'typed',
    ['', WRONG[7:], f'{WRONG} {WRONG}', f'{WRONG}\x00', f'{WRONG}\xe9', f'"{WRONG}"', f'key: {WRONG}'],
)
def test_what_cannot_be_a_key_is_refused_before_it_is_used_and_not_repeated(
    command: str, typed: str, store: Store, address: str, fake: Path, runner_toml: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    with pytest.raises(SystemExit, match='not a key of Kairos') as no:
        run(command, address, given=(typed,))
    said = capsys.readouterr()
    assert not shows(f'{no.value}{said.out}{said.err}', WRONG)
    assert not runner_toml.exists()
    assert asked(fake) == []


@pytest.mark.parametrize(
    'words',
    [
        ['connect', '--key', WRONG],
        ['connect', f'--key={WRONG}'],
        ['connect', WRONG],
        ['connect', 'https://factory.example.com', WRONG],
        ['join', 'https://factory.example.com', '--key', WRONG],
        ['join', 'https://factory.example.com', '--connect', WRONG],
        ['join', 'https://factory.example.com', f'--connect={WRONG}'],
        ['join', 'https://factory.example.com', '--header', f'X-Door={WRONG}'],
        ['join', 'https://factory.example.com', '--header', f'X-Door: {WRONG}'],
        ['join', 'https://factory.example.com', '--header', WRONG],
        ['join', WRONG],
        [WRONG],
    ],
)
def test_a_key_on_the_command_line_is_refused_and_not_repeated(
    words: list[str], fake: Path, runner_toml: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as no:
        run(*words, given=(WRONG, SECRET))
    said = capsys.readouterr()
    assert no.value.code not in (0, None)
    assert not shows(f'{no.value}{said.out}{said.err}', WRONG)
    assert not runner_toml.exists()


def test_at_a_terminal_nothing_shows_while_a_key_is_typed(
    store: Store, address: str, fake: Path, runner_toml: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    prompts: list[str] = []
    answers = iter([make_key(store, 'machine', 'mac'), SECRET, make_key(store, 'agent', 'mac')])

    def hidden(prompt: str) -> str:
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr(sys, 'stdin', Terminal())
    monkeypatch.setattr(getpass, 'getpass', hidden)
    main(['join', address, '--header', 'X-Door', '--connect'])
    assert len(prompts) == 3
    assert config.read(runner_toml).headers == {'X-Door': SECRET}

    def seen(_: str) -> str:
        warnings.warn('cannot hide it', getpass.GetPassWarning, stacklevel=1)
        return WRONG

    monkeypatch.setattr(getpass, 'getpass', seen)
    with pytest.raises(SystemExit, match='would show'):
        main(['connect'])


def test_what_goes_in_a_header_is_asked_and_never_repeated(
    store: Store, address: str, fake: Path, runner_toml: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    join(store, address, '--header', 'X-Door', '--header', 'X-Id', given=(f'{SECRET} ', 'one'))
    assert config.read(runner_toml).headers == {'X-Door': SECRET, 'X-Id': 'one'}
    with pytest.raises(SystemExit, match='What was given for a header cannot be sent') as no:
        join(store, address, '--again', '--header', 'X-Door', given=(f'{SECRET}\x00',))
    said = capsys.readouterr()
    assert not shows(f'{no.value}{said.out}{said.err}', SECRET)


def test_a_line_of_an_earlier_version_is_named(runner_toml: Path) -> None:
    runner_toml.parent.mkdir()
    runner_toml.write_text('address = "http://127.0.0.1:1"\nkey = "k"\nshow = false\n')
    with pytest.raises(Refused, match='a line `show`, which Kairos no longer knows'):
        config.read(runner_toml)


@pytest.mark.parametrize(
    'lines',
    [
        f'key = "{WRONG}\\u0000"',
        f'key = "{WRONG}\\u00e9"',
        f'key = {WRONG}',
        f'key = "{WRONG}"\n{WRONG} = 1',
        f'key = "{WRONG}"\n[headers]\nX-Door = "{WRONG}\\n"\nX-Other = "{WRONG}\\u0000"',
        f'key = "{WRONG}"\n[headers]\n"X-Door: {WRONG}" = "1"',
    ],
)
def test_a_wrong_line_in_runner_toml_is_told_before_the_runner_logs_it(lines: str, runner_toml: Path) -> None:
    runner_toml.parent.mkdir()
    runner_toml.write_text(f'address = "http://127.0.0.1:1"\n{lines}\n')
    with pytest.raises(Refused) as no:
        config.read(runner_toml)
    assert str(runner_toml) in no.value.said
    assert not shows(no.value.said, WRONG)


# Every way config.py can refuse a file, with a made-up key put where the file's text can reach a sentence:
# as a name, a table, a value, a header, a variable, an address, a key, and in a line that is not TOML.
KEY_PLACES = {
    'unknown name': '{P} = 1',
    'unknown table': '[{P}]\nx = 1',
    'header not text': '[headers]\n{P} = 1',
    'header value unprintable': '[headers]\n{P} = "a\\u0001"',
    'header name not a header': '[headers]\n"{P}:x" = "1"',
    'wrong kind': 'room = "{P}"',
    'environment not text': '[environment]\n{P} = 1',
    'rewrite not text': '[rewrite]\n{P} = 1',
    'pass_env not a name': 'pass_env = ["{P}-"]',
    'not TOML': '{P} "unclosed',
    'address': 'address = "{P}"',
    'key': 'key = "{P}"',
}
PIECES = ('Vt3Kp5Rm8Yb2', 'Zq7-Xw9', 'Xw9_Vt3K', 'Rm8Yb2', 'Zq7Xw9')


@pytest.mark.parametrize('place', list(KEY_PLACES))
def test_no_sentence_of_runner_toml_shows_a_piece_of_a_key(place: str, runner_toml: Path) -> None:
    """Each refusal is checked with the whole made-up key, and with each piece of it, put in the same place.
    A key is refused as a key only when it has no prefix, so the key place is tried with the pieces alone."""
    runner_toml.parent.mkdir(exist_ok=True)
    address, key = 'address = "http://127.0.0.1:1"', f'key = "{WRONG}"'
    for piece in PIECES if place == 'key' else (WRONG, *PIECES):
        line = KEY_PLACES[place].replace('{P}', piece)
        if place == 'address':
            body = f'{line}\n{key}\n'
        elif place == 'key':
            body = f'{address}\n{line}\n'
        else:
            body = f'{address}\n{key}\n{line}\n'
        runner_toml.write_text(body)
        with pytest.raises(Refused) as no:
            config.read(runner_toml)
        said = no.value.said
        assert piece not in said, said
        assert not config.holds_key(said, WRONG), said
        assert '\n' not in said, said


@pytest.mark.parametrize(
    ('lines', 'why'),
    [
        ('room = "3"', 'the line `room` must be a whole number, so write it without quotes'),
        ('room = true', 'the line `room` must be a whole number'),
        ('root = 3', 'the line `root` must be text, so write it between quotes'),
        ('repos = "github.com/me/*"', 'the line `repos` must be a list, so write it in brackets'),
        ('headers = "X-Test"', 'the line `headers` must be a set of named values'),
        ('[headers]\n"X-Test" = 12345', r'a header in \[headers\] .* between quotes'),
        ('[environment]\nROOM = 3', r'\[environment\] .* between quotes'),
        ('[rewrite]\nthere = 3', r'\[rewrite\] .* between quotes'),
    ],
)
def test_a_line_of_the_wrong_type_in_runner_toml_is_named(lines: str, why: str, runner_toml: Path) -> None:
    runner_toml.parent.mkdir()
    runner_toml.write_text(f'address = "http://127.0.0.1:1"\nkey = "{WRONG}"\n{lines}\n')
    with pytest.raises(SystemExit, match=why) as no:
        run('connect')  # it reads the same file, and ends by itself if it takes it
    assert str(runner_toml) in str(no.value)
    assert not shows(str(no.value), WRONG)
    assert '12345' not in str(no.value)


@pytest.mark.parametrize(
    ('lines', 'named'),
    [
        ('room = "3"', 'room'),
        ('repos = "github.com/me/*"', 'repos'),
        ('frob = 1', 'frob'),
        (f'{WRONG} = 1', None),  # a name that may be a key is not shown
        ('frob = 1\n[headers]\n"X-Test" = 12345', 'frob'),
    ],
)
def test_a_wrong_line_is_named_in_one_sentence_that_says_what_to_do(
    lines: str, named: str | None, runner_toml: Path
) -> None:
    runner_toml.parent.mkdir()
    runner_toml.write_text(f'address = "http://127.0.0.1:1"\nkey = "{WRONG}"\n{lines}\n')
    with pytest.raises(Refused) as no:
        config.read(runner_toml)
    said = no.value.said
    assert said and '\n' not in said and said.endswith('.') and said.count('. ') == 0, said
    assert str(runner_toml) in said
    assert not shows(said, WRONG)
    assert '12345' not in said
    if named:
        assert f'`{named}`' in said
    else:
        assert 'as it may be a key' in said
    assert 'write it' in said or 'take it out' in said or 'take them out' in said, said


def test_the_keys_are_not_in_what_a_log_may_show(runner_toml: Path) -> None:
    config.write(runner_toml, 'http://127.0.0.1:1', WRONG, [], {'X-Door': SECRET})
    told = config.read(runner_toml)
    assert not shows(repr(told), WRONG)
    assert not shows(repr(told), SECRET)


def test_the_plugin_is_pinned_to_a_commit_not_to_main() -> None:
    """Whatever lands on main must not become hooks in a session: the marketplace names the commit the
    plugin is taken from, and that commit holds the plugin. A written version stays out: Claude Code takes
    it as it is, and a plugin that has it already stays old."""
    top = Path(__file__).parent.parent
    market = json.loads((top / '.claude-plugin/marketplace.json').read_text())
    (entry,) = market['plugins']
    source = entry['source']
    assert market['name'] == 'kairos' and entry['name'] == 'kairos', market
    assert source['source'] == 'git-subdir' and source['path'] == 'plugin', source
    assert source['url'] == 'https://github.com/shbunder/kairos-ai-factory.git', source
    assert re.fullmatch(r'[0-9a-f]{40}', source['sha']), 'a full commit, not a branch'
    plugin = json.loads((top / 'plugin/.claude-plugin/plugin.json').read_text())
    assert plugin['name'] == 'kairos'
    assert 'version' not in plugin, 'a written version keeps every machine on the plugin it has'
    assert 'version' not in entry, 'a written version keeps every machine on the plugin it has'
    if (top / '.git').exists():  # a checkout of the repository, not an installed copy
        shown = subprocess.run(
            ['git', 'cat-file', '-e', f'{source["sha"]}:plugin/.claude-plugin/plugin.json'],
            cwd=top, capture_output=True, check=False,
        )  # fmt: skip
        assert shown.returncode == 0, 'the commit the marketplace names does not hold the plugin'


def test_the_page_and_the_docs_give_the_same_line_for_a_newer_plugin() -> None:
    top = Path(__file__).parent.parent
    line = 'claude plugin marketplace update kairos && claude plugin update kairos@kairos'
    assert f'text="{line}"' in (top / 'src/kairos/web/js/settings.js').read_text()
    assert f'\n{line}\n' in (top / 'docs/install.md').read_text()


def test_nothing_kairos_offers_puts_a_key_on_a_command_line() -> None:
    top = Path(__file__).parent.parent
    files = [top / 'README.md', *(top / 'docs').glob('*.md')]
    files += [*(top / 'plugin').rglob('*.md'), *(top / 'src').rglob('*.md')]
    files += [
        *(top / 'src/kairos/web/js').glob('*.js'),
        *(p for p in (top / 'deploy').rglob('*') if p.is_file()),
    ]
    option = re.compile(
        r'--key\b|key=|--connect[ =]\S*KEY|--header \S+=|send\.py\S* ADDRESS|(echo|printf)\b.*ADDRESS'
    )
    found = {
        str(file): lines
        for file in files
        if (lines := [line for line in file.read_text().splitlines() if option.search(line)])
    }
    # `key=` is also how the page's own parts tell the items of a list apart.
    found = {
        f: [x for x in lines if re.search(option, x.replace('key=${', ''))] for f, lines in found.items()
    }
    assert {f: lines for f, lines in found.items() if lines} == {}
    page = (top / 'src/kairos/web/js/connect.js').read_text()
    # The page shows each key by itself, and nowhere as part of a command.
    assert 'made.key' not in page
    assert page.count('<${Copy} text=${made.machine} />') == page.count('<${Copy} text=${made.agent} />') == 1
    assert 'text="kairos connect"' in page


def test_a_session_of_the_factory_has_no_key_to_hand_on(hub: Hub, store: Store) -> None:
    row = make_key(store, 'agent', 'builder', 'thing', session='s1')
    answer = hub.web.get('/api/agent/key', headers={'Authorization': f'Bearer {row}'})
    assert answer.status_code == 403


def test_the_page_hears_which_runner_is_old(hub: Hub, store: Store) -> None:
    sessions.hello(store, 'mac', {'runner': '0.1.0'})
    sessions.hello(store, 'server', {'runner': __version__, 'protocol': PROTOCOL})
    sessions.hello(
        store, 'other', {'runner': '0.2.1+gdeadbee', 'protocol': PROTOCOL}
    )  # another commit, same number
    told: dict[str, Any] = hub.web.get('/api/overview').json()
    assert told['version'] == __version__
    assert {m['id']: (m['report']['runner'], bool(m['refused'])) for m in told['machines']} == {
        'mac': ('0.1.0', True),
        'server': (__version__, False),
        'other': ('0.2.1+gdeadbee', False),
    }
    (mac,) = (m for m in told['machines'] if m['id'] == 'mac')
    assert mac['refused'].startswith('This machine has Kairos 0.1.0')  # the sentence the page shows


def test_a_commit_led_by_zero_has_a_version_that_uv_keeps_and_a_hub_takes(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """KAI-256: uv reads a local version of digits alone as a number and drops its zeros. The version of a
    commit such as 0528704 must come back from uv as it was written, so the hub and a runner of that commit
    know each other as the same version: the runner reports what uv made of the version."""
    work = tmp_path / 'repo'
    work.mkdir()
    (work / 'build_version.py').write_text((Path(__file__).parent.parent / 'build_version.py').read_text())
    git = ['git', '-C', str(work), '-c', 'user.name=t', '-c', 'user.email=t@example.com']
    subprocess.run([*git[:3], 'init', '-q', '-b', 'main'], check=True)
    subprocess.run([*git, 'add', '-A'], check=True)
    subprocess.run([*git, 'commit', '-q', '-m', 'one'], check=True)
    short = commit_led_by_zero(work)
    said = subprocess.run(
        [sys.executable, '-c', 'from build_version import version; print(version())'],
        cwd=work,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert said == f'0.2.2+g{short}', said
    # what uv writes into the wheel's name, and what the installed program reports
    uv_said = str(Version(said))
    assert uv_said == said
    monkeypatch.setattr(floor_machines, '__version__', said)  # the hub is of this commit
    floor_machines.check_version(store, 'box', {'runner': uv_said})  # and a runner of this commit: no refusal


def test_the_version_counts_the_commits_and_names_the_commit(tmp_path: Path) -> None:
    at = Path(__file__).parent.parent
    count = subprocess.run(
        ['git', '-C', str(at), 'rev-list', '--count', 'HEAD'], capture_output=True, text=True, check=True
    ).stdout.strip()
    ask = 'from build_version import version; print(version())'
    said = subprocess.run([sys.executable, '-c', ask], cwd=at, capture_output=True, text=True, check=True)
    short = subprocess.run(
        ['git', '-C', str(at), 'rev-parse', '--short=7', 'HEAD'], capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = subprocess.run(
        ['git', '-C', str(at), 'status', '--porcelain', '--untracked-files=no'],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()  # only the files git tracks count, as build_version.py says
    assert said.stdout.strip() == f'0.2.{count}+g{short}{".dirty" if dirty else ""}'
    (tmp_path / 'build_version.py').write_text((at / 'build_version.py').read_text())
    said = subprocess.run(
        [sys.executable, '-c', ask], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    assert said.stdout.strip() == '0.2.0'
