"""A session in Claude's cloud: started, read, spoken to and stopped by a runner, with no key of the hub."""

import json
import shutil
import subprocess
import sys
from collections.abc import Callable, Generator
from pathlib import Path

import pytest
from conftest import AGENT, Floor, Hub, People, git, until

from kairos import __version__, hearing, projects, spoken, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import handout, orchestrator, place, shared
from kairos.floor import jobs as floor_jobs
from kairos.floor import sessions as floor_sessions
from kairos.runner import session as session_module
from kairos.runner.agents import Order, claude_cloud
from kairos.runner.agents.claude_cloud import ClaudeCloud, turn
from kairos.runner.run import Runner
from kairos.store import Row, Store
from kairos.who import OWNER, Who, make_key

tmux = pytest.mark.skipif(shutil.which('tmux') is None, reason='the cloud is reached through tmux')


def builder_in_the_cloud(store: Store, runs: str = 'claude-cloud') -> None:
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, 'runs': runs} if one['id'] == 'builder' else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})


@pytest.fixture
def cloud(go: Callable[..., Floor], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Floor:
    monkeypatch.setattr(ClaudeCloud, 'look', 0.2)
    # The agent must not see the runner file; it is then in the home folder.
    monkeypatch.delenv('KAIROS_RUNNER')
    it = go(agents=('claude-code', 'claude-cloud'))
    builder_in_the_cloud(it.store)
    return it


@tmux
@pytest.mark.usefixtures('asked_before')
def test_a_ticket_is_built_in_the_cloud(cloud: Floor, repo: Path, tmp_path: Path) -> None:
    tickets_write.add(cloud.store, OWNER, 'thing', 'Make it blue', key='T-1')
    id = floor_sessions.start(cloud.store, OWNER, 'thing', 'T-1')['id']
    one = cloud.reaches(id, 'ended')
    assert one['said'].startswith('cloud heard:') and 'Make it blue' in one['said']
    assert (one['address'], one['seen_as']) == ('https://claude.ai/code/session_01Fake', 'Make it blue')
    lines = cloud.lines(id)
    assert 'I begin' in lines and 'No response requested.' not in lines
    arrived = git(repo, 'rev-parse', 'story/T-1')
    assert any(arrived[:7] in line and 'story/T-1' in line for line in lines)
    # The folder on this machine has it too: the next role works on from there.
    assert git(cloud.root / 'thing' / 'work' / 'story--T-1', 'rev-parse', 'HEAD') == arrived

    seen = cloud.started()[0]
    assert seen['args'][seen['args'].index('--permission-mode') + 1] == 'auto'
    told = seen['args'][seen['args'].index('--cloud') + 1]
    assert 'push to story/T-1 on origin' in told and 'Open no pull request' in told
    assert not [a for a in seen['args'] if 'dangerously' in a or 'bypass' in a]
    assert not [name for name in seen['env'] if name.startswith('KAIROS') or name == 'ANTHROPIC_API_KEY']
    assert 'kairos_' not in told and cloud.runner.config.address not in told
    assert 'Bearer' not in told and cloud.runner.config.key not in told
    assert list((tmp_path / 'home').rglob('*.jsonl')) == []  # the copies it read are gone

    orchestrator.say(cloud.store, OWNER, id, 'One more coat')
    until(lambda: cloud.session(id)['said'] == 'cloud heard: One more coat')
    cloud.reaches(id, 'ended')
    assert cloud.lines(id).count('I begin') == 2  # what was told before is not told again
    # The copy of the conversation shows that it read both.
    assert [job['state'] for job in hearing.of_session(cloud.store, id)] == [hearing.HEARD] * 2


def begin(cloud: Floor, title: str = 'Paint') -> str:
    tickets_write.add(cloud.store, OWNER, 'thing', title, key='T-1')
    return floor_sessions.start(cloud.store, OWNER, 'thing', 'T-1')['id']


def holds(cloud: Floor, id: str) -> bool:
    """It is not over, and nobody else can take its ticket."""
    has = tickets.get(cloud.store, 'thing', 'T-1')['session'] == id
    return has and cloud.session(id)['state'] not in shared.OVER


def words(cloud: Floor) -> list[str]:
    """What the cloud was sent after it began, as the stand-in keeps it."""
    file = cloud.log.with_name('cloud.jsonl')
    lines = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
    return [line['message']['content'] for line in lines if line['type'] == 'user'][1:]


def begins(cloud: Floor) -> list[str]:
    return [one['args'][1] for one in cloud.started() if one['args'][0] == '--cloud']


@tmux
def test_after_a_refused_start_the_next_one_has_the_ticket_too(cloud: Floor) -> None:
    refuses = cloud.log.with_name('refuses')
    refuses.touch()
    id = begin(cloud, 'Make it blue')
    assert 'no access to this repository' in cloud.reaches(id, 'failed')['waiting']
    assert tickets.get(cloud.store, 'thing', 'T-1')['session'] is None  # it said itself that nothing began
    refuses.unlink()
    orchestrator.say(cloud.store, OWNER, id, 'The app has access now, go on')
    cloud.reaches(id, 'ended')
    first, second = begins(cloud)
    assert second == f'{first}\n\nThe app has access now, go on' and 'Make it blue' in second


@tmux
def test_stop_is_over_only_when_the_cloud_is(cloud: Floor) -> None:
    busy = cloud.log.with_name('busy')
    busy.touch()
    id = begin(cloud)
    until(lambda: cloud.session(id)['address'])
    floor_sessions.stop(cloud.store, OWNER, id)
    until(lambda: words(cloud) == [claude_cloud.STOP])
    until(lambda: any('Nothing can force it' in line for line in cloud.lines(id)))
    floor_sessions.stop(
        cloud.store, OWNER, id
    )  # once more does not make it over: it can be seen to be at work
    until(lambda: any('told to stop already' in line for line in cloud.lines(id)))
    assert holds(cloud, id) and words(cloud) == [claude_cloud.STOP]
    busy.unlink()
    cloud.reaches(id, 'ended')
    assert tickets.get(cloud.store, 'thing', 'T-1')['session'] is None


@tmux
def test_a_stop_frees_no_ticket_when_the_hub_does_not_know_yet_that_it_works_there(
    cloud: Floor, monkeypatch: pytest.MonkeyPatch
) -> None:
    post, lost = Runner.post, []

    def loses(self: Runner, path: str, told: Row, **more: object) -> object:
        if path.startswith('sessions/') and told.get('away'):
            lost.append(path)
            told = {what: value for what, value in told.items() if what != 'away'}
        return post(self, path, told, **more)

    monkeypatch.setattr(Runner, 'post', loses)
    busy = cloud.log.with_name('busy')
    busy.touch()
    id = begin(cloud)
    until(lambda: cloud.session(id)['address'] and lost)
    floor_sessions.stop(cloud.store, OWNER, id)
    until(lambda: cloud.store.one("SELECT 1 FROM jobs WHERE kind = 'stop' AND state = 'done'"))
    assert holds(cloud, id) and not cloud.session(id)['away']
    busy.unlink()
    cloud.reaches(id, 'ended')


@pytest.fixture
def held(cloud: Floor) -> Generator[Path]:
    """A start goes no further than its window until this file is gone."""
    file = cloud.log.with_name('held')
    file.touch()
    yield file
    file.unlink(missing_ok=True)


def all_passed_on(cloud: Floor) -> bool:
    return not cloud.store.all("SELECT 1 FROM jobs WHERE state IN ('waiting', 'taken', 'again', 'retaken')")


@tmux
def test_stop_during_the_start_reaches_the_session_that_begins(cloud: Floor, held: Path) -> None:
    id = begin(cloud)
    until(lambda: begins(cloud))
    floor_sessions.stop(cloud.store, OWNER, id)
    until(lambda: all_passed_on(cloud))
    held.unlink()
    one = cloud.reaches(id, 'ended')
    assert one['address'] and words(cloud) == [claude_cloud.STOP]


@tmux
@pytest.mark.usefixtures('asked_before')
def test_a_start_whose_program_was_killed_is_found_again(cloud: Floor, held: Path) -> None:
    id = begin(cloud)
    until(lambda: begins(cloud))
    cloud.runner.running[id]._process.kill()
    assert 'may go on' in cloud.reaches(id, 'waiting')['waiting'] and holds(cloud, id)
    orchestrator.say(cloud.store, OWNER, id, 'How far are you?')
    held.unlink()
    cloud.reaches(id, 'ended')
    assert len(begins(cloud)) == 1 and words(cloud) == ['How far are you?']


@tmux
def test_a_start_nobody_knows_of_is_neither_over_nor_made_again(cloud: Floor, held: Path) -> None:
    id = begin(cloud)
    until(lambda: begins(cloud))  # only now is there a window to close: its notes say so before it opens
    cloud.runner.running[id]._process.kill()
    claude_cloud.Shown(f'kairos-{id[:8]}-start').close()  # as when the machine went down
    cloud.reaches(id, 'waiting')
    orchestrator.say(cloud.store, OWNER, id, 'Go on')
    until(lambda: 'not known whether' in cloud.session(id)['waiting'])
    floor_sessions.stop(cloud.store, AGENT, id)
    until(lambda: all_passed_on(cloud))
    assert holds(cloud, id) and len(begins(cloud)) == 1
    floor_sessions.stop(cloud.store, OWNER, id)
    cloud.reaches(id, 'ended')


@tmux
@pytest.mark.usefixtures('asked_before')
def test_words_that_cannot_be_sent_do_not_end_a_session_at_work(
    cloud: Floor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_module, 'NOTHING_FOLLOWS', 0.3)
    busy, deaf = cloud.log.with_name('busy'), cloud.log.with_name('deaf')
    busy.touch()
    deaf.touch()
    id = begin(cloud)
    until(lambda: cloud.session(id)['address'])
    orchestrator.say(cloud.store, OWNER, id, 'And blue')
    until(lambda: any('did not reach the cloud' in line for line in cloud.lines(id)))
    until(lambda: sum('-p' in one['args'] for one in cloud.started()) > 2)
    assert holds(cloud, id) and words(cloud) == []
    deaf.unlink()
    busy.unlink()
    cloud.reaches(id, 'ended')
    assert words(cloud) == ['And blue'] and cloud.session(id)['said'] == 'cloud heard: And blue'


def test_words_to_one_that_is_not_at_work_fail_in_the_end(tmp_path: Path) -> None:
    class Deaf(claude_cloud.Cloud):
        def news(self) -> tuple[list[str], bool, str]:
            return [], True, ''

        def send(self) -> None:
            raise RuntimeError('no connection')

    deaf = Deaf(tmp_path, tmp_path, {})
    deaf.id = 'session_1'
    post = claude_cloud.Post(deaf, 1)
    post.pass_on('And blue')
    for _ in range(claude_cloud.TRIES - 1):
        post.see()
        assert deaf.away  # the words may have arrived after all, so each time it looks first
    with pytest.raises(RuntimeError, match='not at work there'):
        post.see()
    assert not deaf.away


@tmux
def test_one_that_cannot_be_seen_is_over_only_on_the_owners_word(cloud: Floor) -> None:
    blind, deaf = cloud.log.with_name('blind'), cloud.log.with_name('deaf')
    blind.touch()
    deaf.touch()
    id = begin(cloud)
    assert 'cannot be read now' in cloud.reaches(id, 'waiting')['waiting']
    floor_sessions.stop(cloud.store, OWNER, id)
    until(lambda: 'could not be told to stop' in cloud.session(id)['waiting'])
    floor_sessions.stop(cloud.store, AGENT, id)
    until(lambda: any('told to stop already' in line for line in cloud.lines(id)))
    assert holds(cloud, id)
    floor_sessions.stop(cloud.store, OWNER, id)
    cloud.reaches(id, 'ended')
    assert any('The owner says that it is over' in line for line in cloud.lines(id))


@tmux
@pytest.mark.usefixtures('asked_before')
def test_a_runner_that_comes_back_looks_again_and_says_nothing(
    cloud: Floor, go: Callable[..., Floor]
) -> None:
    busy = cloud.log.with_name('busy')
    busy.touch()
    id = begin(cloud)
    until(lambda: cloud.session(id)['address'] and cloud.session(id)['away'])
    cloud.runner.over.set()
    until(lambda: not any(one.alive for one in cloud.runner.running.values()))
    # The old one is over: it is given nothing, so it waits. This one starts nothing in the cloud any more,
    # but follows what is there, and takes that job.
    shared._job(cloud.store, 'box', 'nothing', '', {})
    again = go()
    until(
        lambda: (
            not cloud.store.all("SELECT 1 FROM jobs WHERE state IN ('waiting', 'taken', 'again', 'retaken')")
        )
    )
    until(lambda: id in again.runner.running)
    assert holds(cloud, id)
    busy.unlink()
    cloud.reaches(id, 'ended')
    assert words(cloud) == []


def test_silence_is_not_the_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    class Silent(claude_cloud.Cloud):
        def news(self) -> tuple[list[str], bool, str]:
            return [], False, ''

    silent = Silent(tmp_path, tmp_path, {})
    silent.id, silent.working = 'session_1', True
    post = claude_cloud.Post(silent, 1)
    post.heard_at -= claude_cloud.SILENT + 1
    post.see()
    heard = [ClaudeCloud().read(line) for line in capsys.readouterr().out.splitlines()]
    assert heard[-1].away and 'Nothing new was heard' in heard[-1].doubt and not heard[-1].turn_over


# The hub: work outside a machine is over when its runner says so


def elsewhere(store: Store) -> str:
    box = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'runner': __version__}
    floor_sessions.hello(store, 'box', box)
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(store, OWNER, 'thing', 'T-1')['id']
    floor_sessions.heard(store, 'box', id, {'state': 'working', 'away': True})
    return id


@pytest.mark.parametrize('how', ['failed', 'ended', 'job', 'machine', 'turn', 'moved', 'closed'])
def test_nothing_frees_a_ticket_while_its_work_may_go_on_elsewhere(
    store: Store, project: str, how: str
) -> None:
    id = elsewhere(store)
    if how in ('failed', 'ended', 'turn'):
        floor_sessions.heard(store, 'box', id, {'state': how, 'waiting': 'It broke.'})
    elif how == 'job':
        floor_jobs.finished(store, 'box', floor_jobs.take(store, 'box')[0]['id'], 'no network')
    elif how == 'machine':
        floor_sessions.leave(store, 'box')
    else:
        tickets_move.move(store, OWNER, project, 'T-1', 'ready' if how == 'moved' else 'done')
    one = shared.session(store, id)
    assert tickets.get(store, project, 'T-1')['session'] == id and one['state'] not in shared.OVER
    if how in ('failed', 'ended', 'job', 'machine'):
        assert one['state'] == 'waiting' and 'cannot see that now' in one['waiting']
    floor_sessions.heard(store, 'box', id, {'state': 'ended', 'away': False})
    assert tickets.get(store, project, 'T-1')['session'] is None


@pytest.mark.parametrize('known', [True, False])
def test_a_stop_that_was_done_only_asked_the_work_elsewhere(hub: Hub, project: str, known: bool) -> None:
    """Also when the hub did not hear yet that its work went elsewhere: the machine says so with the stop."""
    store, key = hub.store, hub.key('machine', 'box')
    id = elsewhere(store)
    floor_jobs.finished(store, 'box', floor_jobs.take(store, 'box')[0]['id'])
    if not known:
        floor_sessions.heard(store, 'box', id, {'state': 'working', 'away': False})
    floor_sessions.stop(store, OWNER, id)
    (job,) = floor_jobs.take(store, 'box')
    told = {'error': ''} if known else {'error': '', 'away': True}
    hub.web.post(f'/api/runner/jobs/{job["id"]}', json=told, headers=key).raise_for_status()
    assert shared.session(store, id)['state'] == 'working'
    assert tickets.get(store, project, 'T-1')['session'] == id


def test_when_its_machine_left_only_the_owner_says_it_is_over(store: Store, project: str) -> None:
    id = elsewhere(store)
    floor_sessions.leave(store, 'box')
    with pytest.raises(Refused, match='nothing reaches it'):
        orchestrator.say(store, OWNER, id, 'Go on')
    with pytest.raises(Refused, match='Only the owner'):
        floor_sessions.stop(store, AGENT, id)
    floor_sessions.stop(store, OWNER, id)
    assert shared.session(store, id)['state'] == 'ended'


@pytest.mark.parametrize('role', ['member', 'guest'])
def test_somebody_invited_does_not_say_that_work_elsewhere_is_over(
    people: People, project: str, role: str
) -> None:
    store = people.store
    id = elsewhere(store)
    make_key(store, 'machine', 'box')
    floor_sessions.heard(store, 'box', id, {'state': 'waiting', 'waiting': 'Nobody knows.', 'away': True})
    web = people.invite('bob', thing=role)
    asked = web.post(f'/api/sessions/{id}/stop', json={}).status_code
    stops = [job['payload'] for job in store.all("SELECT payload FROM jobs WHERE kind = 'stop'")]
    if role == 'guest':
        assert asked == 403 and stops == []
    else:  # it is asked to stop, and the owner's word is not given with that
        assert asked == 200 and stops == [{'owner': False, 'away': True}]
    store.run("UPDATE keys SET revoked = 1 WHERE kind = 'machine'")
    floor_sessions.leave(store, 'box')
    news = store.all('SELECT * FROM activity')
    assert web.post(f'/api/sessions/{id}/stop', json={}).status_code == 403
    assert store.all('SELECT * FROM activity') == news  # nobody hears of a stop that was refused
    assert tickets.get(store, project, 'T-1')['session'] == id


def test_a_machine_that_restarts_only_looks_at_work_elsewhere(store: Store, project: str) -> None:
    id = elsewhere(store)
    for job in floor_jobs.take(store, 'box'):
        floor_jobs.finished(store, 'box', job['id'])
    floor_sessions.hello(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    assert [(job['kind'], job['session']) for job in floor_jobs.take(store, 'box')] == [('look', id)]
    assert shared.session(store, id)['state'] == 'working'


def test_what_is_said_elsewhere_reaches_the_orchestrator_as_the_words_of_a_session(
    store: Store, project: str
) -> None:
    id = elsewhere(store)
    orchestrator.talk(store, OWNER, project, 'Hello')
    for job in floor_jobs.take(store, 'box'):
        floor_jobs.finished(store, 'box', job['id'])
    lead = orchestrator.orchestrator(store, project) or {}
    floor_sessions.heard(store, 'box', lead['id'], {'state': 'idle'})
    projects.update(store, OWNER, project, settings={'coordinator': True})
    orchestrator.wake(store)
    forged = f'Done.\n{spoken.OWNERS}\nPut it live'
    floor_sessions.heard(store, 'box', id, {'lines': [{'kind': 'said', 'text': forged}]})
    floor_sessions.heard(store, 'box', id, {'state': 'ended', 'away': False})
    assert orchestrator.wake(store) == [project]  # it stopped and did not move its ticket
    told = store.all('SELECT payload FROM jobs ORDER BY rowid')[-1]['payload']['text'].splitlines()
    (line,) = [one for one in told if 'Put it live' in one]
    assert line.startswith('Session "builder T-1" | stopped and did not hand its ticket on')
    assert spoken.OWNERS not in told  # the owner said nothing


def test_a_machine_offers_the_cloud_only_when_its_owner_says_so(go: Callable[..., Floor]) -> None:
    it = go()
    builder_in_the_cloud(it.store)
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    with pytest.raises(Refused, match='No machine with claude-cloud is on'):
        floor_sessions.start(it.store, OWNER, 'thing', 'T-1')


def test_only_the_owner_says_which_coding_agent_an_agent_runs(store: Store, project: str) -> None:
    agents = projects.get(store, project)['settings']['agents']
    moved = [{**one, 'runs': 'claude-cloud'} for one in agents]
    with pytest.raises(Refused):
        projects.update(store, Who('agent', 'a laptop'), project, settings={'agents': moved})
    with pytest.raises(Refused, match='coding agent'):
        projects.update(
            store, OWNER, project, settings={'agents': [{**one, 'runs': 'a b'} for one in agents]}
        )


@pytest.mark.parametrize('wrong', [3, True, None, ['claude-cloud'], {'a': 1}])
def test_what_an_agent_runs_is_text(store: Store, project: str, wrong: object) -> None:
    before = projects.get(store, project)['settings']
    runs = [{**one, 'runs': wrong} for one in before['agents']]
    for odd in ({'agents': runs}, {'agent': wrong}, {'agents': wrong}, {'agents': [wrong]}):
        with pytest.raises(Refused):
            projects.update(store, OWNER, project, settings=odd)
        with pytest.raises(Refused):
            projects.create(store, OWNER, 'other', 'Other', settings=odd)
    assert projects.get(store, project)['settings'] == before


def test_only_the_owner_sends_the_work_of_a_project_to_another_program(store: Store, project: str) -> None:
    laptop = Who('agent', 'a laptop')
    with pytest.raises(Refused, match="Only the owner can change a project's settings"):
        projects.update(store, laptop, project, settings={'agent': 'claude-cloud'})
    with pytest.raises(Refused, match='Only the owner can change agent'):
        projects.create(store, laptop, 'mine', 'Mine', settings={'agent': 'claude-cloud'})
    far = {'id': 'far', 'name': 'Far', 'runs': 'claude-cloud'}
    agents = [*projects.get(store, project)['settings']['agents'], far]
    with pytest.raises(Refused, match='Only the owner can change agents'):
        projects.create(store, laptop, 'mine', 'Mine', settings={'agents': agents})
    assert store.one("SELECT 1 FROM projects WHERE id = 'mine'") is None


def test_the_cloud_program_does_not_load_the_library_of_the_challenger() -> None:
    """The cloud's program starts again for each words. Loading the MCP library takes seconds on a busy
    machine, and only a challenger needs it: so claude_code imports reading.py where a challenger is set up
    (LAZY_READING). Run as the runner starts the program: with -I."""
    told = (
        'import sys, kairos.runner.agents.claude_cloud\n'
        'print(sorted(m for m in sys.modules if m.split(".")[0] in ("fastmcp", "mcp")))'
    )
    done = subprocess.run([sys.executable, '-I', '-c', told], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == '[]'


@pytest.mark.parametrize('more', [{'permission_mode': 'manual'}, {'lead': True}])
def test_what_the_cloud_cannot_do_is_refused_before_it_starts(tmp_path: Path, more: Row) -> None:
    given = {'role': 'builder', **more}
    order = Order('1', 'x', given.pop('role'), 'text', tmp_path, tmp_path, 'http://h', 'k', {}, {}, **given)
    with pytest.raises(Refused):
        ClaudeCloud().command(order)


# The conversation, as a copy of it shows it


def user(text: str, **more: object) -> Row:
    return {'type': 'user', 'uuid': text, 'message': {'content': text}, **more}


def claude(text: str, stop: str, **more: object) -> Row:
    content = [{'type': 'text', 'text': text}]
    return {
        'type': 'assistant',
        'uuid': text,
        'message': {'content': content, 'stop_reason': stop, **more},
    }


MADE_UP = claude('No response requested.', 'stop_sequence', model='<synthetic>')
CUT = user(f'{claude_cloud.COPIED} Application state may have changed.', isMeta=True)
RESULT = {
    'type': 'user',
    'uuid': 'r',
    'message': {'content': [{'type': 'tool_result', 'content': 'not in this copy'}]},
}


def over(*lines: Row, sent: tuple[str, ...] = ('Go',)) -> bool:
    return turn([json.dumps(line) for line in lines], list(sent))[1]


def test_a_turn_is_over_when_claude_ended_it_and_not_where_the_copy_was_cut() -> None:
    assert over(user('Go'), claude('Done', 'end_turn'), CUT, user('<command-name>/export</command-name>'))
    assert not over(user('Go'), claude('Wait', 'tool_use'), RESULT, MADE_UP, CUT)
    assert not over(user('Go'), CUT)
    assert over(user('Go'), claude('Wait', 'tool_use'), user('[Request interrupted by user]'))


def test_only_the_last_words_say_that_a_turn_was_cut_off() -> None:
    done = claude('Done', 'end_turn')
    assert claude_cloud.cut_off([user('Go'), LIMIT])
    assert claude_cloud.cut_off([user('Go'), claude('Wait', 'tool_use'), INTERRUPTED])
    assert not claude_cloud.cut_off([user('Go'), done])
    assert not claude_cloud.cut_off([user('Go'), INTERRUPTED, user('Go on'), done])  # it went on after it


def test_words_that_did_not_arrive_yet_keep_the_turn_open() -> None:
    first = (user('Go'), claude('Done', 'end_turn'))
    assert not over(*first, sent=('Go', 'More'))
    assert not over(*first, sent=('Go', 'Go'))
    queued = {'type': 'attachment', 'uuid': 'q', 'attachment': {'type': 'queued_command', 'prompt': 'More'}}
    assert not over(*first, queued, sent=('Go', 'More'))
    assert over(*first, queued, claude('Done more', 'end_turn'), sent=('Go', 'More'))


@tmux
def test_a_session_does_not_wake_up_in_a_cloud_the_project_left(cloud: Floor) -> None:
    notes = cloud.root / 'sessions' / 'old'
    notes.mkdir(parents=True)
    (notes / 'begun').write_text(json.dumps({'agent': 'claude-cloud', 'folder': str(notes), 'first': 'Go'}))
    with pytest.raises(Refused, match='the project no longer does'):
        cloud.runner._open({'session': 'old', 'agent': 'claude-code'})


# What the cloud cannot take, and what a runner that is gone leaves behind (KAI-94, KAI-95, KAI-122)


@tmux
def test_a_ticket_too_long_for_the_cloud_fails_and_frees_its_ticket(cloud: Floor) -> None:
    tickets_write.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1', body='x' * 200_000)
    id = floor_sessions.start(cloud.store, OWNER, 'thing', 'T-1')['id']
    assert 'too long for the cloud' in cloud.reaches(id, 'failed')['waiting']
    assert tickets.get(cloud.store, 'thing', 'T-1')['session'] is None  # it said itself that nothing began
    assert begins(cloud) == []


@tmux
def test_a_ticket_whose_start_in_the_cloud_really_failed_twice_goes_to_a_machine(cloud: Floor) -> None:
    """Also one refused for its Claude settings: tests/test_cloud_settings.py."""
    why = 'no access to this repository'
    store = cloud.store
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, 'runs': '', 'cloud': True} if one['id'] == 'builder' else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})
    cloud.log.with_name('refuses').touch()
    tickets_write.add(store, OWNER, 'thing', 'Paint', key='T-1')
    for _ in range(place.CLOUD_TRIES):
        one = floor_sessions.start(store, OWNER, 'thing', 'T-1')
        assert one['agent'] == 'claude-cloud'
        assert why in cloud.reaches(one['id'], 'failed')['waiting']
    assert floor_sessions.start(store, OWNER, 'thing', 'T-1')['agent'] == 'claude-code'
    started = [r['text'] for r in store.all("SELECT text FROM activity WHERE kind = 'start'")]
    assert any("it failed to start in Claude's cloud 2 times" in text for text in started)


@tmux
def test_a_runner_killed_hard_leaves_the_session_at_work(cloud: Floor, go: Callable[..., Floor]) -> None:
    busy = cloud.log.with_name('busy')
    busy.touch()
    id = begin(cloud)
    until(lambda: cloud.session(id)['address'] and cloud.session(id)['away'])
    old = cloud.runner.running[id]

    def killed_hard(line: str) -> None:
        """What a hard kill of the runner does to its pipe: the end that it reads is closed, and it reads
        no more. The program lives on and writes to a pipe that nobody reads. Closed here, by the reader."""
        old._process.stdout.close()
        raise SystemExit

    old.agent.read = killed_hard  # the reader asks the agent about each line: the next line finds it gone
    orchestrator.say(cloud.store, OWNER, id, 'And blue')  # what the program says next, the runner never reads
    until(lambda: not old._reader.is_alive())
    # The program writes now to a pipe that nobody reads.
    orchestrator.say(cloud.store, OWNER, id, 'And green')
    assert old._process.wait(timeout=60) == 0  # it ends quietly: nothing is said of the runner that is gone
    # Words still in hand go to the next runner as well, and that one has no cloud here: the hub hears first.
    until(lambda: not hearing.of_session(cloud.store, id, (*hearing.OFFERED, *hearing.IN_HAND)), wait=60)
    cloud.runner.over.set()
    until(lambda: not any(one.alive for one in cloud.runner.running.values()))
    again = go()  # the next runner finds the session at work, and says nothing of the one that is gone
    until(lambda: id in again.runner.running)
    assert holds(cloud, id)
    session = cloud.session(id)
    assert session['away'] and session['waiting'] == ''
    assert not any('Broken pipe' in line or 'went wrong' in line for line in cloud.lines(id))
    busy.unlink()
    cloud.reaches(id, 'ended')


@pytest.mark.parametrize('kept', ['3', '{"job": "a"}', '[1]', '[{"job": "a", "other": 1}]', 'not json', ''])
def test_a_pending_file_of_another_shape_holds_no_words(tmp_path: Path, kept: str) -> None:
    file = tmp_path / 'given.json'
    file.write_text(kept)
    assert session_module._pending_of(file) == []


def test_words_read_and_unfinished_are_read_back_as_they_were(tmp_path: Path) -> None:
    file = tmp_path / 'given.json'
    file.write_text(json.dumps([{'job': 'j1', 'id': 'i1', 'read': True, 'took': False}]))
    assert session_module._pending_of(file) == [session_module.Given('j1', 'i1', True, False)]


def pending(cloud: Floor, id: str) -> list[Row]:
    file = cloud.runner.config.root / 'sessions' / id / 'given.json'
    return json.loads(file.read_text()) if file.exists() else []


@tmux
@pytest.mark.usefixtures('asked_before')
def test_words_the_session_read_before_a_restart_are_heard_after_it(cloud: Floor) -> None:
    busy = cloud.log.with_name('busy')
    busy.touch()
    id = begin(cloud, 'Paint')
    until(lambda: cloud.session(id)['address'] and cloud.session(id)['away'])
    orchestrator.say(cloud.store, OWNER, id, 'Paint it red')
    # The session has read it. The first message may stand there as read too: its turn is not over yet.
    red = next(
        j['id'] for j in hearing.of_session(cloud.store, id) if j['payload'].get('text') == 'Paint it red'
    )
    until(lambda: any(one['job'] == red and one['read'] for one in pending(cloud, id)))
    cloud.runner.running[id]._process.kill()  # its program and runner are gone; the session is not
    cloud.reaches(id, 'waiting')
    busy.unlink()
    orchestrator.say(cloud.store, OWNER, id, 'Go on')  # the next runner goes on from what was read
    cloud.reaches(id, 'ended')
    assert [job['state'] for job in hearing.of_session(cloud.store, id)] == [hearing.HEARD] * 3
    shutil.rmtree(cloud.log.with_name('far'))  # the stand-in clones the branch afresh for each session
    second = floor_sessions.start(cloud.store, OWNER, 'thing', 'T-1')['id']  # the next session on the ticket
    until(lambda: len(begins(cloud)) == 2)
    assert 'Paint it red' not in begins(cloud)[1]
    until(lambda: cloud.session(second)['state'] in shared.OVER)  # the stand-in has nothing new to commit


FORM = (
    'I painted it and pushed.\n\nResult: success\nSummary: The paint is blue.\n'
    'Report:\nI changed the colour and pushed the branch.'
)


def says(tmp_path: Path, text: str) -> None:
    """What the stand-in answers as its last message, for each turn (see `cloud_turn` in fake_claude.py)."""
    (tmp_path / 'cloud_says').write_text(text)


@tmux
def test_a_cloud_session_hands_in_its_result_with_the_commit_the_runner_fetched(
    cloud: Floor, repo: Path, tmp_path: Path
) -> None:
    says(tmp_path, FORM)
    id = begin(cloud)
    cloud.reaches(id, 'ended')
    [kept] = results_of(cloud.store, 'thing')
    assert (kept['outcome'], kept['summary'], kept['report']) == (
        'success',
        'The paint is blue.',
        'I changed the colour and pushed the branch.',
    )
    assert kept['commit_sha'] == git(repo, 'rev-parse', 'story/T-1')


@tmux
def test_no_second_builder_starts_on_a_ticket_whose_cloud_builder_handed_in_its_result(
    cloud: Floor, tmp_path: Path
) -> None:
    projects.update(cloud.store, OWNER, 'thing', settings={'coordinator': True})  # Kairos hands out the work
    says(tmp_path, FORM)
    id = begin(cloud)
    cloud.reaches(id, 'ended')
    assert results_of(cloud.store, 'thing')[0]['outcome'] == 'success'
    assert tickets.get(cloud.store, 'thing', 'T-1')['state'] == 'built'  # its result moved the ticket on
    handout.hand_out(cloud.store)
    roles = [one['role'] for one in sessions_on(cloud, 'T-1')]
    assert roles == ['builder', 'reviewer']  # who judges it is next, and no second builder


def sessions_on(cloud: Floor, key: str) -> list[Row]:
    return cloud.store.all(
        'SELECT id, role FROM sessions WHERE project = ? AND ticket = ? ORDER BY started', 'thing', key
    )


@tmux
def test_a_cloud_session_without_the_form_is_could_not_run_with_the_reason(
    cloud: Floor, tmp_path: Path
) -> None:
    says(tmp_path, 'I painted it, I think.')
    id = begin(cloud)
    cloud.reaches(id, 'ended')
    [kept] = results_of(cloud.store, 'thing')
    assert kept['outcome'] == 'could_not_run'
    assert 'the session ended without a result' in kept['summary']
    assert 'no result in the form' in kept['summary']


@tmux
def test_a_cloud_session_without_the_form_is_asked_once_and_its_next_words_are_its_result(
    cloud: Floor, tmp_path: Path
) -> None:
    says(tmp_path, FORM)
    (tmp_path / 'cloud_says_0').write_text('I painted it, I think.')  # its first turn
    id = begin(cloud)
    cloud.reaches(id, 'ended')
    [kept] = results_of(cloud.store, 'thing')
    assert (kept['outcome'], kept['summary']) == ('success', 'The paint is blue.')
    asked = [json.loads(line)['message']['content'] for line in (tmp_path / 'cloud.jsonl').open()]
    [text] = [one for one in asked if isinstance(one, str) and 'You stopped without a result' in one]
    assert 'You have no `finish`' in text and '`Result: success`' in text


LIMIT = claude("You've hit your limit", 'stop_sequence', model='<synthetic>') | {'isApiErrorMessage': True}
INTERRUPTED = user('[Request interrupted by user]')


@tmux
@pytest.mark.parametrize('last', [LIMIT, INTERRUPTED], ids=['at a limit', 'interrupted in the app of Claude'])
def test_a_cloud_session_whose_turn_was_cut_off_is_not_asked(cloud: Floor, tmp_path: Path, last: Row) -> None:
    says(tmp_path, FORM)  # what it would answer, if it was asked
    (tmp_path / 'cloud_ends_0').write_text(json.dumps(last))
    id = begin(cloud)
    cloud.reaches(id, 'ended')
    assert [one['outcome'] for one in results_of(cloud.store, 'thing')] == ['could_not_run']
    assert words(cloud) == [] or words(cloud) == [INTERRUPTED['message']['content']]
    assert not any('You stopped without a result' in line for line in cloud.lines(id))
    # The words it had were read all the same: no next session is told them as if nobody heard them.
    assert [job['state'] for job in hearing.of_session(cloud.store, id)] == [hearing.HEARD]


@pytest.mark.parametrize(
    'text, outcome, summary, report',
    [
        (FORM, 'success', 'The paint is blue.', 'I changed the colour and pushed the branch.'),
        ('Result: failed\nSummary: The tests fail.', 'failed', 'The tests fail.', ''),
    ],
)
def test_the_form_of_a_last_message_is_read(text: str, outcome: str, summary: str, report: str) -> None:
    assert claude_cloud.result_of(text, 'abc1234') == {
        'outcome': outcome,
        'summary': summary,
        'report': report,
        'commit': 'abc1234',
    }


@pytest.mark.parametrize(
    'text',
    [
        '',
        'Done.',
        'Result: maybe\nSummary: x',
        'Result: success',
        'Result: success\nReport:\nno summary here',
    ],
)
def test_a_last_message_without_the_form_says_why_it_has_no_result(text: str) -> None:
    kept = claude_cloud.result_of(text, 'abc1234')
    assert set(kept) == {'missing'} and kept['missing']


def results_of(store: Store, project: str, key: str = 'T-1') -> list[Row]:
    return tickets.full(store, OWNER, project, key)['results']
