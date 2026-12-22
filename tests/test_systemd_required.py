"""make check must run the systemd stand-in tests, not skip them (KAI-306).

The tests of a session in a slot run in a systemd scope of this user. Where that scope is not there (no
XDG_RUNTIME_DIR), they were skipped, and a check with them left out passed for landing. Now make check sets
KAIROS_SYSTEMD_REQUIRED=1, and there such a test fails and says what is missing.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_make_check_requires_the_systemd_tests() -> None:
    lines = (ROOT / 'Makefile').read_text().splitlines()
    start = lines.index('check: ## everything that must pass')
    target = lines[start + 1 : lines.index('', start)]
    assert any('KAIROS_SYSTEMD_REQUIRED=1' in line and 'pytest' in line for line in target), target


def test_a_systemd_test_without_a_user_scope_fails_when_required(tmp_path: Path) -> None:
    env = {key: value for key, value in os.environ.items() if key != 'XDG_RUNTIME_DIR'}
    env['KAIROS_SYSTEMD_REQUIRED'] = '1'
    run = subprocess.run(
        [
            sys.executable,
            '-m',
            'pytest',
            '-q',
            '-p',
            'no:cacheprovider',
            '-n',
            '0',
            '-rs',
            '--no-cov',
            'tests/test_slot.py::test_the_owner_answers_a_question_of_a_session_in_a_slot',
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert run.returncode == 1, run.stdout[-2000:]
    assert 'SKIPPED' not in run.stdout, run.stdout[-2000:]
    assert 'no systemd user scope here' in run.stdout, run.stdout[-2000:]
