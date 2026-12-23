"""What one person changed beside what others changed meanwhile (web/js/mine.js): mine stays, the
rest is theirs."""

import json
import subprocess
from typing import Any

import pytest

from kairos.hub import WEB

ONE = {'a': 1, 'most': {'building': 4, 'built': 2}, 'agents': [{'id': 'builder'}]}


def _run(call: str) -> Any:
    # The file's own text, not an import of it: Node before 22 takes a .js file without a package.json for the
    # old kind of module.
    program = f'{(WEB / "js" / "mine.js").read_text()}\nconsole.log(JSON.stringify({call}));'
    done = subprocess.run(
        ['node', '--input-type=module'], input=program, capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout)


@pytest.mark.parametrize(
    'mine,now,comes',
    [
        ({}, {'a': 2}, {'a': 2}),  # only they changed it
        ({'a': 3}, {}, {'a': 3}),  # only I did
        ({'a': 3}, {'a': 2}, {'a': 3}),  # both: mine stays
        ({'most': {'building': 9, 'built': 2}}, {'most': {'building': 4, 'built': 7}},
         {'most': {'building': 9, 'built': 7}}),  # each another entry
        # I took one out; then they did.
        ({'most': {'built': 2}}, {'most': {'building': 4, 'built': 7}}, {'most': {'built': 7}}),
        ({'most': {'building': 9, 'built': 2}}, {'most': {'building': 4}}, {'most': {'building': 9}}),
        ({'agents': []}, {'agents': [{'id': 'other'}]}, {'agents': []}),  # a list counts as one
    ],
)  # fmt: skip
def test_mine_stays_and_the_rest_is_theirs(
    mine: dict[str, Any], now: dict[str, Any], comes: dict[str, Any]
) -> None:
    said = ', '.join(json.dumps({**ONE, **one}) for one in ({}, mine, now))
    assert _run(f'newest({said})') == {**ONE, **comes}


def test_only_a_part_that_both_changed_in_another_way_is_a_clash() -> None:
    was, mine, now = {'a': 1, 'b': 1, 'c': 1}, {'a': 2, 'b': 2, 'c': 1}, {'a': 3, 'b': 2, 'c': 5}
    said = ', '.join(json.dumps(one) for one in (was, mine, now))
    assert _run(f'both({said})') == ['a']
    assert _run(f'changed({json.dumps(was)}, {json.dumps(mine)})') == {'a': 2, 'b': 2}
