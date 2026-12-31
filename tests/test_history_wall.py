"""The wall of days above History on a phone (KAI-429): all fourteen days are there, no name of a day
touches the next, and each count stands under its own day: two weeks, one above the other. A wide screen has
them in one row. The names follow the date, so the test sets it: on the narrowest phone today is each day of
the week in turn, as "Today" is the widest name and what stands beside it changes (KAI-444). And the pictures
of it, light and dark: with KAIROS_PICTURES set they are kept in that folder."""

from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path

import board_data
import pytest
from chrome import Chromium
from hub_page import HubPage
from test_asks_stay import needs_chromium
from test_ticket_drawn import CLOSEST, _picture

from kairos import clock
from kairos.store import Store

pytestmark = needs_chromium

# Of each day: the text of its name and of its count, and where each is drawn. The text is measured, not its
# box: a name wider than its box is what ran into the next one.
DAYS = """[...document.querySelectorAll('.wall-of-days .day')].map((day) => {
  const drawn = (el) => { const r = document.createRange(); r.selectNodeContents(el);
    const { left, right, top, bottom } = r.getBoundingClientRect();
    return { text: el.textContent.trim(), left, right, top, bottom }; };
  return { said: day.getAttribute('aria-label'), name: drawn(day.querySelector('.name')),
    count: drawn(day.lastElementChild) }; })"""
WALL = """(() => { const { left, right } = document.querySelector('.wall-of-days').getBoundingClientRect();
  return [left, right]; })()"""
# A quiet week, then one with days of one and of two digits, and more than the wall has stones for.
COUNTS = [0, 1, 0, 2, 0, 0, 1, 3, 12, 0, 40, 7, 1, 11]
WEEK = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
MONDAY = datetime(2026, 1, 5, 12)  # noon, so that all that `finished` puts on a day falls on that day
SIZES = [(1440, 900, 1, 'Thu'), (1000, 800, 1, 'Thu'), (390, 844, 2, 'Thu')]
SIZES += [(320, 640, 2, today) for today in WEEK]


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('width,height,rows,today', SIZES)
def test_each_day_on_the_wall_of_history_is_told_from_the_next_with_its_count_under_it(
    tmp_path: Path, store: Store, project: str, address: str, chromium: Chromium,
    monkeypatch: pytest.MonkeyPatch, width: int, height: int, rows: int, today: str, theme: str,
) -> None:  # fmt: skip
    moment = (MONDAY + timedelta(days=WEEK.index(today))).timestamp()
    monkeypatch.setattr(clock, 'now', lambda: moment)
    board_data.flow(store, project)
    board_data.finished(store, project, COUNTS, moment)
    page = HubPage(chromium, address, store, width, height, theme)
    try:
        page.open('/p/thing/history', '.wall-of-days .day')
        page.settle()
        days = page.js(DAYS)
        left, right = page.js(WALL)
        _picture(page, f'history-wall-{width}-{today}-{theme}', tmp_path)
    finally:
        page.close()
    assert [int(d['count']['text'] or 0) for d in days] == COUNTS
    assert [d['said'] for d in days] == [
        f'{d["name"]["text"]}: {n} finished' for d, n in zip(days, COUNTS, strict=True)
    ]
    before = [WEEK[(WEEK.index(today) - back) % 7] for back in range(13, 0, -1)]
    assert [d['name']['text'] for d in days] == [*before, 'Today']
    for one, two in pairwise(days):
        beside = abs(one['name']['top'] - two['name']['top']) < 1
        room = two['name']['left'] - one['name']['right']
        assert not beside or room >= CLOSEST, (one['name'], two['name'])
    for day in days:
        name, count = day['name'], day['count']
        assert left <= name['left'] and name['right'] <= right, name
        assert count['top'] >= name['bottom'] - 1, day
        assert abs((count['left'] + count['right']) - (name['left'] + name['right'])) <= 2, day
        middle = (count['left'] + count['right']) / 2
        above = [d['name'] for d in days if d['name']['left'] <= middle <= d['name']['right']]
        assert name == max((n for n in above if n['top'] < count['top']), key=lambda n: n['top']), day
    assert len({round(d['name']['top']) for d in days}) == rows
