"""The catalogue of upkeep jobs (KAI-365): its files, a job turned on for a project, its text and what only
holds there, what a machine lacks, how far an agent goes, and what came of the findings of its last runs."""

import re
from pathlib import Path

import pytest
from conftest import AGENT, REPO, Hub
from test_boundaries import call
from test_schedule import BOX, found, listed, orchestrator, why

from kairos import catalogue, docs, needs, projects, schedule, tickets_move, tickets_write, upkeep
from kairos.errors import Refused
from kairos.floor import jobs, machines
from kairos.floor import sessions as floor_sessions
from kairos.store import Row, Store, now
from kairos.who import OWNER

FULL = {**BOX, 'has': catalogue.words(), 'repos': ['github.com/*']}
JOBS = list(catalogue.jobs())
DAY = 24 * 60


@pytest.fixture
def box(store: Store, project: str) -> Store:
    """A machine of the project that has everything a job needs."""
    floor_sessions.hello(store, 'box', FULL)
    return store


def turn_on(store: Store, job: str = 'dead-code', **more: object) -> Row:
    return schedule.add(store, OWNER, 'thing', {'job': job, **more})


def prompt(store: Store, one: Row) -> Row:
    """What the next session of this line gets, once its time has come."""
    store.set('schedule', {'id': one['id']}, due=now() - 1)
    (id,) = schedule.start(store)
    (job,) = [each for each in jobs.take(store, 'box') if each['kind'] == 'start']
    floor_sessions.end(store, id, 'ended')
    return job


def shown(store: Store) -> Row:
    (one,) = schedule.every(store, OWNER, 'thing')['lines']
    return one


def bring(monkeypatch: pytest.MonkeyPatch, folder: Path, look: str) -> None:
    """A later Kairos, of which the job dead-code has this text."""
    folder.mkdir()
    text = (catalogue.FOLDER / 'dead-code.md').read_text()
    (folder / 'dead-code.md').write_text(text.partition('\n---\n')[0] + f'\n---\n{look}\n')
    monkeypatch.setattr(catalogue, 'FOLDER', folder)


# The files


def test_the_catalogue_holds_every_job_of_its_page() -> None:
    names = [one['name'] for one in catalogue.jobs().values()]
    assert names and len(names) == len(set(names)) == len(list(catalogue.FOLDER.glob('*.md'))) == 23
    assert [
        group for group in catalogue.GROUPS if group not in {j['group'] for j in catalogue.jobs().values()}
    ] == []


@pytest.mark.parametrize('id', JOBS)
def test_every_file_is_a_line_the_schedule_accepts(box: Store, id: str) -> None:
    one, job = turn_on(box, id), catalogue.get(id)
    assert (one['job'], one['role'], one['look'], one['commands']) == (id, 'sweeper', '', '')
    assert {name: one[name] for name in catalogue.PROPOSED} == {
        name: job[name] for name in catalogue.PROPOSED
    }
    assert len(job['look']) <= schedule.LOOK and one['cost'] > 0
    assert not job['sentence'].endswith('.') and len(job['sentence']) < 100
    schedule.change(box, OWNER, 'thing', one['id'], {'look': job['look'] + ' More.'})  # as long as by hand


@pytest.mark.parametrize('file', sorted(catalogue.FOLDER.glob('*.md')), ids=lambda file: file.stem)
def test_no_file_names_a_project_or_a_coding_agent(file: Path) -> None:
    named = r'kairos|marcel|claude|anthropic|codex|openai|gemini|copilot|cursor|\b[A-Z]{2,5}-\d+\b'
    assert re.findall(named, file.read_text(), re.IGNORECASE) == []


def test_all_jobs_together_stay_within_fifteen_dollars_a_day_and_never_run_at_once() -> None:
    every = list(catalogue.jobs().values())
    assert len(every) <= 25 and schedule._a_day(every) <= 15
    for one in every:
        start = _minute(one)
        for other in every:
            meets = 'day' in (one['every'], other['every']) or one['every'] != other['every']
            if one is other or not (meets or one['day'] == other['day']):
                continue
            assert not start <= _minute(other) < start + one['minutes'], (one['id'], other['id'])
        assert start + one['minutes'] < DAY


def _minute(job: Row) -> int:
    hour, minute = map(int, job['at'].split(':'))
    return hour * 60 + minute


def test_a_file_with_a_mistake_is_said_in_full() -> None:
    text = (catalogue.FOLDER / 'dead-code.md').read_text()
    for wrong in (
        text.replace('cost: 4\n', ''),
        text.replace('Code\n', 'Else\n', 1),
        text.partition('---')[0],
    ):
        with pytest.raises(ValueError, match='The job x says exactly these'):
            catalogue.read('x', wrong)


# A job that is on


def test_a_job_starts_at_its_time_with_its_text_the_own_words_and_the_role_of_kairos(box: Store) -> None:
    one = turn_on(box, own_words='Leave the folder examples alone.')
    assert one['due'] > now() and schedule.start(box) == []
    job = prompt(box, one)
    text = catalogue.get('dead-code')['look']
    assert f'from the catalogue of jobs that comes with Kairos:\n{text}' in job['prompt']
    assert 'for this project, as the owner wrote it:\nLeave the folder examples alone.' in job['prompt']
    assert (Path(schedule.__file__).parent / 'roles/sweeper.md').read_text().strip() in job['role_text']
    assert 'What one of the Horae, a session on a schedule, may do' in job['role_text']


def test_the_role_text_of_the_project_goes_first(box: Store) -> None:
    docs.save(box, OWNER, 'thing', 'roles/sweeper', 'Sweep as we do here.')
    told = prompt(box, turn_on(box))['role_text']
    assert 'Sweep as we do here.' in told and 'You are a sweeper in an AI' not in told


def test_what_is_given_goes_before_the_proposal_and_a_job_is_on_once(box: Store) -> None:
    one = turn_on(box, every='day', day=0, at='23:00', minutes=10, name='Leftovers')
    assert (one['every'], one['at'], one['minutes'], one['name']) == ('day', '23:00', 10, 'Leftovers')
    with pytest.raises(Refused, match='on already, as Leftovers'):
        turn_on(box)
    for wrong, said in (
        ({'job': 'planted-bugs'}, 'keeps the job it was made from'),
        ({'own_words': 'x' * 4001}, 'at most 4000 characters'),
    ):
        with pytest.raises(Refused, match=said):
            schedule.change(box, OWNER, 'thing', one['id'], wrong)
    with pytest.raises(Refused, match='The catalogue has no job nothing'):
        turn_on(box, 'nothing')
    with pytest.raises(Refused, match='either a role or commands'):
        turn_on(box, 'planted-bugs', role='', commands='make check')
    with pytest.raises(Refused, match='goes with a job of the catalogue'):
        schedule.add(box, OWNER, 'thing', {'name': 'By hand', 'role': 'sweeper', 'own_words': 'Here.'})
    schedule.remove(box, OWNER, 'thing', one['id'])
    turn_on(box)


# Its text, in a later version


def test_a_better_text_reaches_a_line_nobody_changed_and_not_one_that_was(
    box: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, old = turn_on(box), catalogue.get('dead-code')['look']
    # Another limit, and the same text sent back, change no text.
    schedule.change(box, OWNER, 'thing', one['id'], {'minutes': 20, 'look': f'{old}\n'})
    assert (shown(box)['look'], shown(box)['by_hand']) == (old, False)
    bring(monkeypatch, tmp_path / 'later', 'A better text.')
    assert shown(box)['look'] == 'A better text.'
    assert 'comes with Kairos:\nA better text.' in prompt(box, one)['prompt']

    schedule.change(box, OWNER, 'thing', one['id'], {'look': 'Only the scripts.'})
    bring(monkeypatch, tmp_path / 'latest', 'The best text.')
    assert (shown(box)['look'], shown(box)['by_hand']) == ('Only the scripts.', True)
    told = prompt(box, one)['prompt']
    assert 'as the owner wrote it on the schedule:\nOnly the scripts.' in told and 'best text' not in told
    schedule.change(box, OWNER, 'thing', one['id'], {'look': ''})  # and back to that of Kairos
    assert shown(box)['look'] == 'The best text.'


def test_a_text_of_only_blanks_is_that_of_kairos_and_one_with_words_is_kept(
    box: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = turn_on(box)
    schedule.change(box, OWNER, 'thing', one['id'], {'look': 'Mine.'})
    for blank in ('   ', '\n\n', ' \n\t\n '):
        schedule.change(box, OWNER, 'thing', one['id'], {'look': blank})
        assert (shown(box)['look'], shown(box)['by_hand']) == (catalogue.get('dead-code')['look'], False)
    other = turn_on(box, 'planted-bugs', look='\n  \n')
    assert box.one('SELECT look FROM schedule WHERE id = ?', other['id'])['look'] == ''
    schedule.remove(box, OWNER, 'thing', other['id'])
    bring(monkeypatch, tmp_path / 'later', 'A better text.')
    assert 'comes with Kairos:\nA better text.' in prompt(box, one)['prompt']
    schedule.change(box, OWNER, 'thing', one['id'], {'look': '  Only the scripts.\n'})
    assert (shown(box)['look'], shown(box)['by_hand']) == ('  Only the scripts.\n', True)


def test_a_line_whose_job_is_gone_waits_and_says_so(
    box: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = turn_on(box, 'planted-bugs')
    box.set('schedule', {'id': one['id']}, due=now() - 1)
    bring(monkeypatch, tmp_path / 'later', 'Only this one is left.')
    assert schedule.start(box) == []
    assert why(box).startswith('Kairos no longer brings the job planted-bugs: write what it looks for')
    schedule.change(box, OWNER, 'thing', one['id'], {'look': 'Plant bugs.'})
    assert len(schedule.start(box)) == 1


# What it needs


def test_a_job_whose_need_no_machine_of_the_project_has_cannot_be_turned_on(
    store: Store, project: str
) -> None:
    def whys() -> dict[str, str]:
        return {one['id']: one['why'] for one in upkeep.offered(store, project)}

    said = 'It needs xcodebuild, and no machine of this project has that.'
    floor_sessions.hello(store, 'box', {**BOX, 'has': ['chromium'], 'repos': ['github.com/*']})
    assert whys()['crash-iphone'].startswith('The machines are being asked whether they have xcodebuild')
    assert machines.ask_words(store, 'box') == ['chromium', 'xcodebuild']
    floor_sessions.report(
        store, 'box', {**BOX, 'has': ['chromium'], 'repos': ['github.com/*'], 'sessions': []}
    )
    assert {id for id, no in whys().items() if no} == {'crash-iphone'}
    assert whys()['crash-iphone'] == said
    with pytest.raises(Refused, match=f'Crash search, iPhone cannot be turned on. {said}'):
        turn_on(store, 'crash-iphone')
    # A machine that has it and does not take this project is no help; one that is off only now is.
    floor_sessions.hello(store, 'mac', {**FULL, 'name': 'Mac', 'repos': ['github.com/else/*']})
    assert whys()['crash-iphone'] == said
    floor_sessions.hello(store, 'mac', {**FULL, 'name': 'Mac'})
    store.run("UPDATE machines SET seen = 0 WHERE id = 'mac'")
    one = turn_on(store, 'crash-iphone')
    store.set('schedule', {'id': one['id']}, due=now() - 1)
    assert schedule.start(store) == []  # the one that is on has no xcodebuild
    assert why(store) == 'No machine that is on has xcodebuild: it can start when one is.'
    floor_sessions.hello(store, 'mac', {**FULL, 'name': 'Mac'})
    (id,) = schedule.start(store)
    assert store.one('SELECT machine FROM sessions WHERE id = ?', id) == {'machine': 'mac'}


def test_a_machine_is_asked_for_no_more_words_than_it_may_answer(box: Store) -> None:
    for n in range(26):
        tickets_write.add(box, OWNER, 'thing', 'x', key=f'T-{n}', needs=[f'p{n}-{m}' for m in range(20)])
    asked = machines.ask_words(box, 'box')
    assert len(asked) == needs.TOTAL and {*catalogue.words()} <= {*asked}


# Agents


def test_an_agent_turns_a_job_on_within_the_numbers_of_the_owner(hub: Hub, project: str) -> None:
    store, key = hub.store, hub.key('agent')
    floor_sessions.hello(store, 'box', FULL)
    ok, said = call(hub, 'schedule', key, project=project, job='dead-code')
    assert not ok and 'Only the owner changes the schedule' in said
    projects.update(store, OWNER, project, settings={'schedule_lines': 2, 'schedule_dollars': 3})
    ok, said = call(hub, 'schedule', key, project=project, job='dead-code', own_words='Not examples.')
    (one,) = listed(said)['lines']
    assert ok and (one['name'], one['cost'], one['own_words']) == ('Dead code', 4, 'Not examples.')
    offers = listed(said)['catalogue']
    assert [each['id'] for each in offers] == JOBS and all('look' not in each for each in offers)
    ok, said = call(hub, 'schedule', key, project=project, job='planted-bugs')  # $3 a day more
    assert not ok and 'the owner lets agents keep it at $3 a day' in said
    ok, said = call(hub, 'schedule', key, project=project, job='dead-code', minutes=20)
    assert ok and listed(said)['lines'][0]['minutes'] == 20
    assert call(hub, 'schedule', key, project=project, job='libraries')[0]
    ok, said = call(hub, 'schedule', key, project=project, job='wordy-text')
    assert not ok and 'That would be 3 lines' in said
    ok, said = call(hub, 'schedule', key, project=project, job='dead-code', remove=True)
    assert ok and [each['job'] for each in listed(said)['lines']] == ['libraries']


def test_the_words_of_an_agent_are_never_told_as_those_of_the_owner(box: Store) -> None:
    projects.update(box, OWNER, 'thing', settings={'schedule_lines': 5, 'schedule_dollars': 5})
    lead = orchestrator(box)
    jobs.take(box, 'box')
    one = turn_on(box)
    schedule.change(box, lead, 'thing', one['id'], {'own_words': 'Not the scripts.'})
    schedule.change(box, OWNER, 'thing', one['id'], {'look': 'Old routes.'})
    told = prompt(box, one)['prompt']
    assert 'for this project, as orchestrator wrote it:\nNot the scripts.' in told
    assert 'as the owner wrote it on the schedule:\nOld routes.' in told
    assert schedule.add(box, AGENT, 'thing', {'job': 'libraries'})['own_by'] != 'the owner'


# What came of it


def test_the_list_counts_what_became_of_the_findings_of_the_last_runs(box: Store) -> None:
    one, other = turn_on(box, findings=5), turn_on(box, 'libraries')

    def run(line: Row, *titles: str) -> list[str]:
        box.set('schedule', {'id': line['id']}, due=now() - 1)
        (id,) = schedule.start(box)
        keys = found(box, {'id': id}, *titles) if titles else []
        floor_sessions.end(box, id, 'ended')
        return keys

    def counts(line: Row) -> Row | None:
        lines = schedule.every(box, OWNER, 'thing')['lines']
        return next(each['found'] for each in lines if each['id'] == line['id'])

    assert counts(one) is None  # it never ran
    first = run(one, 'Oldest')
    ready, written, dropped, done, _ = run(one, 'Ready', 'Written on', 'Dropped', 'Done', 'Waits')
    run(other, 'Of the other line')
    assert counts(one) == {'runs': 2, 'added': 6, 'last': 5, 'taken': 0, 'dropped': 0}
    tickets_move.move(box, OWNER, 'thing', ready, 'ready')
    tickets_write.comment(box, OWNER, 'thing', written, 'I will look at this.')
    tickets_move.move(box, OWNER, 'thing', dropped, 'dropped', 'Not worth it.')
    box.set('tickets', {'key': done}, state='done')
    assert counts(one) == {'runs': 2, 'added': 6, 'last': 5, 'taken': 3, 'dropped': 1}
    assert counts(other) == {'runs': 1, 'added': 1, 'last': 1, 'taken': 0, 'dropped': 0}
    box.set('tickets', {'key': first[0]}, state='dropped')
    assert counts(one) == {'runs': 2, 'added': 6, 'last': 5, 'taken': 3, 'dropped': 2}
    for _ in range(upkeep.RUNS - 1):  # the first run is no longer one of the last
        run(one)
    assert counts(one) == {'runs': 10, 'added': 5, 'last': 0, 'taken': 3, 'dropped': 1}


def test_the_project_of_these_tests_is_taken_by_the_machine() -> None:
    assert projects.allowed(REPO, FULL['repos'])
