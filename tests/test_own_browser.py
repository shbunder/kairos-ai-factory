"""`make browser` (KAI-398): the checks keep a Chromium of their own, in a folder no other project tidies.

Each test runs the real scripts/browser.py with a home folder of its own and a stand-in for `uvx`: nothing is
downloaded, and no real browser starts.
"""

import os
import runpy
import subprocess
import sys
from pathlib import Path

import chrome
import pytest

TOP = Path(__file__).resolve().parent.parent
# Puts a browser where Playwright would, and writes down how it was called.
UVX = """#!/bin/sh
echo "$PLAYWRIGHT_BROWSERS_PATH $@" >> "$HOME/calls.log"
[ -f "$HOME/no-network" ] && exit 1
folder="$PLAYWRIGHT_BROWSERS_PATH/chromium-1/chrome-linux64"
mkdir -p "$folder"
cp "$HOME/a-browser" "$folder/chrome"
"""
STARTS = '#!/bin/sh\necho "Chromium 1.2.3"\n'
LACKS = '#!/bin/sh\necho "libnss3.so: cannot open shared object file" >&2\nexit 127\n'


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / 'programs').mkdir()
    for name, text in (('programs/uvx', UVX), ('a-browser', STARTS)):
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    return tmp_path


def _browser(home: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, 'HOME': str(home), 'PATH': f'{home / "programs"}:{os.environ["PATH"]}'}
    script = str(TOP / 'scripts' / 'browser.py')
    return subprocess.run([sys.executable, script], env=env, capture_output=True, text=True, timeout=60)


def _calls(home: Path) -> list[str]:
    log = home / 'calls.log'
    return log.read_text().splitlines() if log.exists() else []


def _found(home: Path, monkeypatch: pytest.MonkeyPatch) -> str | None:
    monkeypatch.setenv('HOME', str(home))
    return chrome._chromium()


def test_the_makefile_has_the_command() -> None:
    assert '\nbrowser: ##' in (TOP / 'Makefile').read_text()
    assert '\n\tpython3 scripts/browser.py\n' in (TOP / 'Makefile').read_text()


def test_it_puts_a_fixed_version_in_a_folder_of_kairos_and_only_once(home: Path) -> None:
    first = _browser(home)
    assert first.returncode == 0, first.stderr
    (call,) = _calls(home)
    folder, program, *_ = call.split()
    assert Path(folder).is_relative_to(home / '.cache' / 'kairos')
    assert program.startswith('playwright@') and program[-1].isdigit()
    second = _browser(home)
    assert second.returncode == 0 and 'already' in second.stdout, second.stdout
    assert len(_calls(home)) == 1, 'the second run called Playwright again'


def test_the_page_tests_take_it_before_the_other_places(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    others = home / '.cache' / 'ms-playwright' / 'chromium-9' / 'chrome-linux64'
    others.mkdir(parents=True)
    on_path = home / 'programs' / 'chromium'
    for one in (others / 'chrome', on_path):
        one.write_text(STARTS)
        one.chmod(0o755)
    monkeypatch.delenv('KAIROS_CHROME', raising=False)
    monkeypatch.setenv('PATH', f'{home / "programs"}:/usr/bin:/bin')
    assert _found(home, monkeypatch) == str(on_path)  # the places it knew stay
    assert _browser(home).returncode == 0
    found = _found(home, monkeypatch)
    assert found and Path(found).is_relative_to(home / '.cache' / 'kairos')
    monkeypatch.setenv('KAIROS_CHROME', str(on_path))  # what somebody sets by hand goes first
    assert _found(home, monkeypatch) == str(on_path)


def test_a_download_that_fails_is_said(home: Path) -> None:
    (home / 'no-network').touch()
    done = _browser(home)
    assert done.returncode == 1 and 'did not put the browser' in done.stderr, done.stderr
    assert 'Traceback' not in done.stderr


def test_a_browser_that_lacks_a_library_says_which(home: Path) -> None:
    (home / 'a-browser').write_text(LACKS)
    done = _browser(home)
    assert done.returncode == 1 and 'libnss3.so' in done.stderr, done.stderr


def test_a_machine_without_uvx_is_told_so(home: Path) -> None:
    env = {'HOME': str(home), 'PATH': str(home)}
    script = str(TOP / 'scripts' / 'browser.py')
    done = subprocess.run([sys.executable, script], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and 'uvx' in done.stderr and 'Traceback' not in done.stderr, done.stderr


def test_the_browser_of_a_mac_is_found_too(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('HOME', str(home))
    browser = runpy.run_path(str(TOP / 'scripts' / 'browser.py'))
    name = 'Google Chrome for Testing'
    program = (
        browser['FOLDER'] / 'chromium-1' / 'chrome-mac-arm64' / f'{name}.app' / 'Contents' / 'MacOS' / name
    )
    program.parent.mkdir(parents=True)
    program.write_text(STARTS)
    assert browser['programs']() == [str(program)]
