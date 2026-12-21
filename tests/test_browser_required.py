"""make check must run the page tests, not skip them (KAI-247).

Before this, the thirteen page tests were skipped wherever no Chromium started, and make check still passed
while the page threw on every project. Now make check sets KAIROS_CHROME_REQUIRED=1, and there a page test
that cannot start Chromium fails.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_make_check_requires_the_page_tests() -> None:
    lines = (ROOT / 'Makefile').read_text().splitlines()
    start = lines.index('check: ## everything that must pass')
    target = lines[start + 1 : lines.index('', start)]
    assert any('KAIROS_CHROME_REQUIRED=1' in line and 'pytest' in line for line in target), target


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
    assert 'no Chromium that starts here' in run.stdout, run.stdout[-2000:]
