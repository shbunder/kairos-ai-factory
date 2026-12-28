"""make check must run the page tests, not skip them (KAI-247).

Before this, the thirteen page tests were skipped wherever no Chromium started, and make check still passed
while the page threw on every project. Now make check sets KAIROS_CHROME_REQUIRED=1, and there a page test
that cannot start Chromium fails.
"""

import os
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_make_check_requires_the_page_tests() -> None:
    lines = (ROOT / 'Makefile').read_text().splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith('check:'))
    assert lines[start + 1 : lines.index('', start)] == ['\tpython3 scripts/check.py']
    steps = runpy.run_path(str(ROOT / 'scripts' / 'check.py'))
    (command,) = steps['TESTS'].values()
    assert command.startswith('KAIROS_CHROME_REQUIRED=1 ') and command.endswith(' pytest'), command


def test_a_page_test_without_chromium_fails_when_required(tmp_path: Path) -> None:
    env = {
        'PATH': '',
        'HOME': str(tmp_path),
        'KAIROS_CHROME_REQUIRED': '1',
        'TMUX_TMPDIR': os.environ.get('TMUX_TMPDIR', str(tmp_path)),
    }
    run = subprocess.run(
        [
            sys.executable,
            '-m',
            'pytest',
            '-q',
            '-p',
            'no:cacheprovider',
            '-rs',
            '-n0',  # a few tests: no workers of their own beside those of this run
            '--no-cov',
            'tests/test_home_no_project.py',
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert run.returncode == 1, run.stdout[-2000:]
    assert 'SKIPPED' not in run.stdout, run.stdout[-2000:]
    # and what make check then shows of it names the command that puts a browser there (KAI-398)
    shown = runpy.run_path(str(ROOT / 'scripts' / 'check.py'))['_what_failed'](run.stdout)
    assert any('no Chromium that starts here: run `make browser`' in line for line in shown), shown
