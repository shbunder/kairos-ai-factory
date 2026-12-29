"""What the page sends to the hub, and when it asks again: its own code, without a browser."""

import shutil
import subprocess
from pathlib import Path

import pytest

from kairos.hub import WEB

# As much of a browser as lib.js needs. `sent` is what reached the hub, `reply` what the hub does with it.
BROWSER = """
globalThis.addEventListener = globalThis.removeEventListener = () => {};
globalThis.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
globalThis.EventSource = class {
  static CLOSED = 2;
  constructor() { this.readyState = 0; globalThis.source = this; }
  addEventListener() {}
  close() { this.readyState = 2; }
};
const sent = [];
let reply = async () => ({});
const answer = (status, told = {}) => ({ ok: status < 400, status, json: async () => told });
globalThis.fetch = async (path, { method, body }) => {
  sent.push(`${method} ${path} ${body || ''}`.trim());
  return answer(200, await reply());
};
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const same = (is, must) => { if (JSON.stringify(is) !== JSON.stringify(must)) throw new Error(`${JSON.stringify(is)} is not ${JSON.stringify(must)}`); };
const { call, listen, onSignedOut } = await import('./js/lib.js');
"""  # noqa: E501


def page(tmp_path: Path, does: str) -> None:
    folder = tmp_path / 'web'
    shutil.copytree(WEB, folder)
    (folder / 'package.json').write_text('{"type": "module"}')
    (folder / 'vendor' / 'purify.js').write_text('export default { addHook() {} };')  # it needs a real page
    (folder / 'run.js').write_text(BROWSER + does)
    done = subprocess.run(['node', str(folder / 'run.js')], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize('between', [0, 150])
@pytest.mark.parametrize('takes', [0, 300])
def test_a_double_click_sends_once_and_both_get_the_answer(tmp_path: Path, between: int, takes: int) -> None:
    page(
        tmp_path,
        f"""
        reply = async () => {{ await wait({takes}); return {{ key: 'T-1' }}; }};
        const one = call('POST', 'comment', {{ text: 'Hello' }});
        await wait({between});
        const two = call('POST', 'comment', {{ text: 'Hello' }});
        same([await one, await two], [{{ key: 'T-1' }}, {{ key: 'T-1' }}]);
        same(sent.length, 1);
        """,
    )


def test_a_slow_request_is_not_sent_again_while_it_is_under_way(tmp_path: Path) -> None:
    page(
        tmp_path,
        """
        reply = () => wait(900);
        const one = call('POST', 'comment', { text: 'Hello' });
        await wait(700);
        await Promise.all([one, call('POST', 'comment', { text: 'Hello' })]);
        same(sent.length, 1);
        """,
    )


def test_the_same_words_later_and_a_change_and_its_way_back_all_arrive(tmp_path: Path) -> None:
    page(
        tmp_path,
        """
        for (const role of ['guest', 'member', 'guest']) await call('PUT', 'people/1', { role });
        same(sent.length, 3);
        await wait(600);
        await call('PUT', 'people/1', { role: 'guest' });
        same(sent.length, 4);
        await Promise.all([call('GET', 'overview'), call('GET', 'overview')]);
        same(sent.length, 6);
        """,
    )


def test_what_failed_can_be_sent_again_at_once(tmp_path: Path) -> None:
    page(
        tmp_path,
        """
        reply = async () => { throw new TypeError('no network'); };
        const said = () => call('POST', 'comment', { text: 'Hello' }).then(() => 'fine', (problem) => problem.status);
        same(await said(), 0);
        reply = async () => ({});
        same(await said(), 'fine');
        same(sent.length, 2);
        """,  # noqa: E501
    )


def test_a_page_whose_invitation_ended_hears_so_when_the_news_stops(tmp_path: Path) -> None:
    """An EventSource does not say why it stopped, so the page asks the hub once."""
    page(
        tmp_path,
        """
        const why = [], live = [];
        onSignedOut((said) => why.push(said));
        const stop = listen((on) => live.push(on), () => {});
        globalThis.fetch = async () => { throw new TypeError('the hub restarts'); };
        source.onerror();
        await wait(50);
        same([why, live], [[], [false]]);
        globalThis.fetch = async () => answer(503, { said: 'Kairos cannot check who you are just now.' });
        source.onerror();
        await wait(50);
        same(why, []);
        globalThis.fetch = async () => answer(401, { said: 'This address was not invited.' });
        source.onerror();
        await wait(50);
        same(why, ['This address was not invited.']);
        stop();
        """,
    )


def test_a_tab_that_opens_while_the_shared_connection_waits_makes_it_try_at_once(tmp_path: Path) -> None:
    """The pause between two tries grows to half a minute: a new tab does not wait out that of the others."""
    page(
        tmp_path,
        """
        let come;
        globalThis.addEventListener = (_, does) => { come = does; };
        await import('./js/newsroom.js');
        const tab = () => {
          const heard = [], port = { postMessage: (said) => heard.push(said) };
          come({ ports: [port] });
          port.onmessage({ data: 'join' });
          return heard;
        };
        tab();
        const first = source;
        tab();
        same(source === first, true);  // it is on its way: one connection for both
        first.readyState = EventSource.CLOSED;
        first.onerror();
        same(source === first, true);  // it waits
        same(tab(), [{ lost: true }]);
        same(source === first, false);
        process.exit(0);
        """,
    )
