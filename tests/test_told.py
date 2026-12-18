"""Which questions an open page gives a notification for: the page's own code, in Preact without a browser."""

import json
import shutil
import subprocess
from pathlib import Path

from kairos.hub import WEB

PROGRAM = """
import { html, render, useEffect } from './vendor/preact-htm.js';
import { useNew } from './js/told.js';
const told = [], page = { childNodes: [] };
let after;
const Page = ({ waiting }) => {
  useNew(waiting && waiting.map((id) => ({ id })), (a) => told.push(a.id));
  useEffect(() => after()); // Preact runs the effects of one drawing in their order: this one is the last
  return null;
};
for (const waiting of JSON.parse(process.argv[2])) {
  const over = new Promise((done) => { after = done; });
  render(html`<${Page} waiting=${waiting} />`, page);
  await over; // Preact runs effects a moment after it draws, on a busy machine a longer one
}
console.log(JSON.stringify(told));
"""


def told(tmp_path: Path, *waiting: list[str] | None) -> list[str]:
    """`waiting`: what the page knows, one after the other; None is before the hub answered."""
    folder = tmp_path / 'web'
    shutil.copytree(WEB, folder)
    (folder / 'package.json').write_text('{"type": "module"}')
    (folder / 'run.js').write_text(PROGRAM)
    node = ['node', str(folder / 'run.js'), json.dumps(waiting)]
    return json.loads(subprocess.run(node, capture_output=True, text=True, check=True).stdout)


def test_the_first_question_on_an_open_page_is_told(tmp_path: Path) -> None:
    assert told(tmp_path, None, [], ['a'], ['a', 'b']) == ['a', 'b']


def test_what_was_there_when_the_page_opened_is_not_told(tmp_path: Path) -> None:
    assert told(tmp_path, None, ['a'], ['a', 'b']) == ['b']


def test_the_same_questions_again_are_not_told_twice(tmp_path: Path) -> None:
    assert told(tmp_path, None, [], ['a'], ['a'], ['a', 'b'], ['a', 'b']) == ['a', 'b']
