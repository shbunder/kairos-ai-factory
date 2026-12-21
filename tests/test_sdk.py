"""Pages that a project makes with the kairos-sdk: what the hub takes, and how its own HTML gets the look."""

import json
import re
from pathlib import Path

import pytest

from kairos import screens, sdk
from kairos.errors import Refused
from kairos.hub import WEB
from kairos.store import Row, Store
from kairos.who import OWNER

TEXT = {'part': 'text', 'text': 'Hello'}


def page(*parts: object) -> Row:
    return {'columns': [{'panels': [{'title': 'One', 'parts': list(parts)}]}]}


def test_the_example_every_agent_is_shown_is_right(store: Store, project: str) -> None:
    saved = screens.save(store, OWNER, project, 'now', 'Now', sdk.EXAMPLE)
    assert json.loads(saved['content']) == sdk.EXAMPLE
    screens.save(store, OWNER, project, 'now', 'Now', json.dumps(page(TEXT)))
    screens.put_entry(store, OWNER, project, 'now', {'run': 1})


def test_the_document_shows_a_right_page_and_every_part() -> None:
    told = (Path(__file__).parents[1] / 'docs' / 'kairos-sdk.md').read_text()
    (example,) = re.findall(r'```json\n(.*?)```', told, re.S)
    sdk.read(example)
    assert re.findall(r'^\| `(\w+)` \|', told, re.M) == list(sdk.PARTS)


def test_the_page_draws_every_part_the_hub_takes() -> None:
    drawn = (WEB / 'js' / 'panels.js').read_text().split('const DRAW = {')[1].split('\n};')[0]
    assert set(re.findall(r'^  (\w+):', drawn, re.M)) == set(sdk.PARTS)


@pytest.mark.parametrize(
    ('content', 'said'),
    [
        ('{', 'is JSON'),
        ('[' * 100_000, 'is JSON'),
        ([], 'is an object with columns'),
        ({'columns': []}, 'a list of 1 to 2'),
        ({'columns': [{'panels': []}]}, 'a list of 1 to 3'),
        ({**page(TEXT), 'script': 'x'}, 'has no script'),
        ({'columns': [{'width': True, 'panels': page(TEXT)['columns'][0]['panels']}]}, 'width is 1, 2 or 3'),
        ({'columns': [{'panels': [{'title': 'a\nb', 'parts': []}]}]}, 'title is one line'),
        ({'columns': [{'panels': [{'tabs': [{'title': 'A'}]}]}]}, 'tab 1 misses parts'),
        (page({'part': 'button'}), 'panel 1, part 1: `part` is one of'),
        (page(TEXT, {'part': ['text']}), 'part 2: `part` is one of'),
        (page({**TEXT, 'html': '<b>'}), 'has no html'),
        (page({'part': 'text', 'text': {}}), 'text is text or a number'),
        (page({'part': 'notice', 'text': 'x', 'tone': 'loud'}), 'tone is one of'),
        (
            page({'part': 'list', 'items': [{'title': 'x', 'link': 'javascript:alert(1)'}]}),
            'link starts with',
        ),
        (page({'part': 'table', 'columns': ['a', 'b'], 'rows': [[1]]}), 'one value for each column'),
        (page({'part': 'table', 'columns': [{}], 'rows': []}), 'columns are names'),
        (page({'part': 'bars', 'items': [{'label': 'x', 'value': 'many'}]}), 'value is a number'),
        (page({'part': 'bars', 'items': [{'label': 'x', 'value': float('nan')}]}), 'ordinary numbers'),
        (page({'part': 'entries', 'most': 'all'}), 'most is a number'),
        (page({'part': 'text', 'text': 'x' * sdk.LARGEST}), 'at most'),
    ],
)
def test_what_is_not_right_is_refused_and_says_where(content: Row | str, said: str) -> None:
    with pytest.raises(Refused, match=said):
        sdk.read(content)


def test_a_picture_on_a_page_is_one_of_the_project(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='The file nothing'):
        screens.save(
            store, OWNER, project, 'p', 'P',
            page({'part': 'pictures', 'items': [{'file': 'nothing'}]}),
        )  # fmt: skip
