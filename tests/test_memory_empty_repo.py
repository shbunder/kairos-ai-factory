"""A project whose repository has no commit yet gives its sessions no memory, and does not stop them starting
(KAI-193): the orchestrator reads its memory from main, and main has no commit to read."""

import subprocess
from pathlib import Path

import pytest

from kairos.runner.agents.claude_code import _memory

pytestmark = pytest.mark.usefixtures('own_folder')


def test_an_empty_repository_gives_no_memory_and_the_session_starts(tmp_path: Path) -> None:
    main = tmp_path / 'main'
    main.mkdir()
    subprocess.run(['git', '-C', str(main), 'init', '-q'], check=True)
    assert _memory(main, 'origin/main') == ''
