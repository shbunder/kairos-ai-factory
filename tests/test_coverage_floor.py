"""The coverage floor fails the check itself (KAI-120).

pytest-cov adds its FAIL line after pytest has chosen its exit
status, so a run under the floor passed: make check now ends with
`coverage report`, which reads the same `fail_under` and exits
non-zero below it. These tests run a made-up project under its floor,
in a folder of its own, the way make check does, and hold that the
step fails there and passes at a floor the project reaches.
"""

import subprocess
import sys
from pathlib import Path

PROJECT_CONFIG = """\
[tool.coverage.run]
source = ["pkg"]
branch = true

[tool.coverage.report]
fail_under = {floor}
"""

# Two functions; the test calls only one, so the module is partly covered (not 100%).
MODULE = """\
def covered(x):
    return x + 1


def not_covered(x):
    return x - 1
"""

TEST = """\
from pkg.mod import covered


def test_covered():
    assert covered(1) == 2
"""


def _made_up_project(folder: Path, floor: int) -> None:
    (folder / 'pkg').mkdir()
    (folder / 'pkg' / '__init__.py').write_text('')
    (folder / 'pkg' / 'mod.py').write_text(MODULE)
    (folder / 'test_mod.py').write_text(TEST)
    (folder / 'pyproject.toml').write_text(PROJECT_CONFIG.format(floor=floor))


def _run_as_make_check_does(folder: Path) -> subprocess.CompletedProcess[str]:
    # The same two steps as the Makefile: pytest with coverage, then the floor, both under this interpreter.
    subprocess.run(
        [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '--cov', '--cov-report='],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
    )
    return subprocess.run(
        [sys.executable, '-m', 'coverage', 'report'], cwd=folder, capture_output=True, text=True, check=False
    )


def test_a_project_under_its_floor_fails_the_check(tmp_path: Path) -> None:
    _made_up_project(tmp_path, floor=100)
    done = _run_as_make_check_does(tmp_path)
    assert done.returncode != 0, done.stdout + done.stderr
    assert 'fail-under=100' in done.stdout + done.stderr


def test_a_project_at_its_floor_passes_the_check(tmp_path: Path) -> None:
    _made_up_project(tmp_path, floor=50)
    done = _run_as_make_check_does(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
