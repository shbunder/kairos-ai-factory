"""A session that is away (its work goes on outside this machine) is stopped by its runner even when the
runner names a session user (KAI-227). Naming one stops sessions from starting; a stop starts no session, it
only tells the program that its work is to end. Before this, the stop was refused as 'not ready yet'.
"""

import json
import os
import sys
import time
from pathlib import Path

from kairos.runner.agents import Heard, Order
from kairos.runner.config import Config
from kairos.runner.run import Runner

MARKER = 'farewell.txt'
# A program that waits for one line of words on its input and writes that line to the marker file.
PROGRAM = 'import sys\nopen(sys.argv[1], "w").write(sys.stdin.readline())\n'


class AwayAgent:
    """A coding agent whose work is away: its program is the test program above, and it says so."""

    def __init__(self, marker: Path) -> None:
        self.marker = marker

    def there(self) -> bool:
        return True

    def command(self, order: Order) -> list[str]:
        return [sys.executable, '-c', PROGRAM, str(self.marker)]

    def environment(self, order: Order) -> dict[str, str]:
        return {'PATH': os.environ.get('PATH', '')}

    def message(self, text: str, id: str) -> str:
        return text

    def read(self, line: str) -> Heard:
        return Heard()

    def beside(self, order: Order):  # type: ignore[no-untyped-def]
        return lambda: []

    def away(self, order: Order) -> bool:
        return True

    def reason_of(self, text: str) -> str:
        return ''

    def farewell(self, owner: bool) -> str:
        return 'FAREWELL'

    def state(self, environment: dict[str, str], ask: object = None):  # type: ignore[no-untyped-def]
        return {}

    def connect(self, address: str, key: str) -> None:
        return None

    def others(self, environment: dict[str, str], ask: object = None):  # type: ignore[no-untyped-def]
        return None


def test_a_stop_of_an_away_session_goes_through_on_a_runner_that_names_a_session_user(tmp_path: Path) -> None:
    marker = tmp_path / MARKER
    folder = tmp_path / 'work'
    folder.mkdir()
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    runner = Runner(
        Config(**told, root=tmp_path / 'root', session_user='kairos-session'),
        known={'away': AwayAgent(marker)},
    )
    runner.tell = lambda session, news: ''  # type: ignore[method-assign]  # no hub in this test
    session = 'one'
    notes = runner.config.root / 'sessions' / session
    notes.mkdir(parents=True)
    (notes / 'begun').write_text(json.dumps({'agent': 'away', 'folder': str(folder)}))

    job = {'session': session, 'away': True, 'owner': False}
    assert runner._stop(job) is True  # the stop is taken: the work it has elsewhere is told to end

    deadline = time.monotonic() + 10
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert marker.read_text() == 'FAREWELL\n'  # the program heard the farewell, so the stop reached it
    assert runner.config.session_user  # and the runner still names a session user: no session was started
