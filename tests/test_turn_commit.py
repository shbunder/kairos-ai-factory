"""A session's turn that ends says the commit its folder stands on then (KAI-357): the hub counts the
session's result for that commit, not for the one the machine last reported of its branch, which can be older
than the push. A session that works outside this machine says none: its result names its own commit."""

from pathlib import Path

from conftest import git, until

from kairos.runner.agents import Heard, Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.runner.session import Running
from kairos.store import Row


class Turns(ClaudeCode):
    """Prints one line, which ends its turn, and waits."""

    def command(self, order: Order) -> list[str]:
        return ['sh', '-c', 'echo done; cat > /dev/null']

    def environment(self, order: Order) -> dict[str, str]:
        return {'PATH': '/usr/bin:/bin'}

    def read(self, line: str) -> Heard:
        return Heard(turn_over=True)

    def clear(self, session: str) -> None: ...


class Elsewhere(Turns):
    far = True


def _turn(tmp_path: Path, repo: Path, agent: ClaudeCode) -> tuple[Row, str]:
    repos = (str(repo).lower().removesuffix('.git'),)
    runner = Runner(Config('http://127.0.0.1:9', 'k', repos, root=tmp_path / 'A'), {})
    folder = runner.spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    (folder / 'built.txt').write_text('built\n')
    git(folder, 'add', 'built.txt')
    git(folder, 'commit', '-qm', 'built')
    commit = git(folder, 'rev-parse', 'HEAD').strip()
    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return 'working'

    notes = tmp_path / 'notes'
    notes.mkdir()
    order = Order('s', 'n', 'builder', 't', folder, notes, 'http://h', 'k', {}, {})
    one = Running(agent, order, tell)
    until(lambda: any(news.get('state') == 'turn' for news in told))
    one.stop()
    (turn,) = [news for news in told if news.get('state') == 'turn']
    return turn, commit


def test_the_end_of_a_turn_says_the_commit_of_the_sessions_folder(tmp_path: Path, repo: Path) -> None:
    turn, commit = _turn(tmp_path, repo, Turns())
    assert turn['commit'] == commit
    # And the commits it builds on: the hub knows by them an older commit of the branch from a newer one.
    assert turn['past'] == git(tmp_path / 'A' / 'thing' / 'work' / 'story--T-1', 'rev-list', 'HEAD').split()
    assert len(turn['past']) > 1 and turn['past'][0] == commit


def test_a_session_that_works_elsewhere_says_no_commit_of_this_folder(tmp_path: Path, repo: Path) -> None:
    turn, _ = _turn(tmp_path, repo, Elsewhere())
    assert 'commit' not in turn
    assert turn['past']  # its folder has the branch as it was fetched
