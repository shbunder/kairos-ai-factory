"""The kairos-sdk: what a project makes its own pages of.

A page is panels in columns, and a panel holds parts from one small set. It is data, not code: the hub
checks it and the web page draws it, so every page of every project looks and works like Kairos itself. The
set is also what an agent is shown before it makes one. docs/kairos-sdk.md says the same for people.
"""

import json
import re
from typing import Any

from kairos.errors import Refused
from kairos.store import Row

PARTS: dict[str, Row] = {
    'text': {'for': 'Words, in Markdown', 'fields': ['text']},
    'notice': {'for': 'One thing to know first', 'fields': ['text'], 'may': ['tone']},
    'facts': {'for': 'A name with its value, a few of them', 'items': ['label', 'value'], 'may': ['note']},
    'table': {'for': 'Rows: lists with one value for each column', 'fields': ['columns', 'rows']},
    'list': {'for': 'Things to open or to go through', 'items': ['title'], 'may': ['text', 'link', 'tone']},
    'bars': {'for': 'Numbers beside each other', 'items': ['label', 'value'], 'may': ['of', 'note']},
    'pictures': {'for': 'Uploaded, by their id', 'items': ['file'], 'may': ['title', 'text', 'link']},
    'tickets': {
        'for': 'Tickets as they are on the board now. Empty: all that are open',
        'may': ['state', 'type', 'area', 'milestone'],
    },
    'entries': {
        'for': 'What was added to this page with post_to_screen, the newest first',
        'may': ['columns', 'most'],
    },
}  # fmt: skip
TONES = ('good', 'wait', 'trouble')
COLUMNS, PANELS, TABS, PARTS_IN, LARGEST = 2, 3, 4, 12, 200_000  # with the chat, three panes at most
RULES = [
    'One page answers one question. The answer stands first, at the left, and what supports it beside it.',
    'One panel is enough for most pages. Take a second for what is read by itself, not to group things.',
    'A panel stands out by its tone, and nothing in it has a line around it: group with a title and space.',
    'Tabs are for things of the same kind, of which you need one at a time. Not for steps.',
    'Say each thing once. Leave out what is empty, what never changes and what nobody acts on.',
    'Colour is for what needs somebody: a tone, with words beside it.',
    'Titles are one to three words, with a capital only at the beginning.',
]
EXAMPLE = {
    'columns': [
        {'width': 2, 'panels': [{'title': 'Open now', 'parts': [{'part': 'tickets', 'type': 'bug'}]}]},
        {
            'panels': [
                {
                    'title': 'Last run',
                    'parts': [
                        {'part': 'facts', 'items': [{'label': 'Passed', 'value': '41 of 44'}]},
                        {'part': 'text', 'text': 'Three fail on the **new** importer.'},
                    ],
                },
                {'tabs': [{'title': 'Runs', 'parts': [{'part': 'entries'}]}, {'title': 'Why', 'parts': []}]},
            ]
        },
    ]
}
WHAT = {
    'page': 'columns: 1 or 2, each with panels: 1 to 3 under each other, and perhaps a width of 1, 2 or 3',
    'panel': 'a title and parts; or tabs: 1 to 4, each with a title and parts',
    'parts': PARTS,
    'tones': TONES,
    'rules': RULES,
    'example': EXAMPLE,
}


def read(content: str | Row) -> str:
    """The content of a page as it is kept, once every part of it is right."""
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except (ValueError, RecursionError) as problem:
            raise Refused(f'A page of panels is JSON: {problem}.') from None
    try:
        kept = json.dumps(content, ensure_ascii=False, allow_nan=False)
    except (ValueError, RecursionError):
        raise Refused('A page of panels is JSON, with ordinary numbers.') from None
    if len(kept) > LARGEST:
        raise Refused(
            f'A page of panels is at most {LARGEST} characters. Use entries for what keeps growing.'
        )
    columns = _many(_fields(content, 'The page', ['columns']), 'columns', 'The page', COLUMNS)
    for n, column in enumerate(columns, 1):
        where = f'Column {n}'
        _fields(column, where, ['panels'], ['width'])
        if type(column.get('width', 1)) is not int or column.get('width', 1) not in (1, 2, 3):
            raise Refused(f'{where}: its width is 1, 2 or 3.')
        for m, panel in enumerate(_many(column, 'panels', where, PANELS), 1):
            _panel(panel, f'{where}, panel {m}')
    return kept


def _panel(panel: Any, where: str) -> None:
    if not (isinstance(panel, dict) and 'tabs' in panel):
        _tab(panel, where)
        return
    for n, tab in enumerate(_many(_fields(panel, where, ['tabs']), 'tabs', where, TABS), 1):
        _tab(tab, f'{where}, tab {n}')


def _tab(tab: Any, where: str) -> None:
    _fields(tab, where, ['title', 'parts'])
    title = tab['title']
    if not isinstance(title, str) or not title.strip() or len(title) > 60 or not title.isprintable():
        raise Refused(f'{where}: its title is one line of at most 60 characters.')
    for n, part in enumerate(_many(tab, 'parts', where, PARTS_IN, least=0), 1):
        _part(part, f'{where}, part {n}')


def _part(part: Any, where: str) -> None:
    kind = part.get('part') if isinstance(part, dict) else None
    if not isinstance(kind, str) or kind not in PARTS:
        raise Refused(f'{where}: `part` is one of {", ".join(PARTS)}.')
    known = PARTS[kind]
    if 'items' in known:
        _fields(part, where, ['part', 'items'])
        for n, item in enumerate(_many(part, 'items', where, 500, least=0), 1):
            its = f'{where}, item {n}'
            _values(_fields(item, its, known['items'], known['may']), its)
            if kind == 'bars':
                _numbers(item, its, 'value', 'of')
        return
    _fields(part, where, ['part', *known.get('fields', [])], known.get('may', []))
    if 'columns' in part and not all(isinstance(one, str) for one in _many(part, 'columns', where, 20)):
        raise Refused(f'{where}: columns are names.')
    for row in _many(part, 'rows', where, 500, least=0) if 'rows' in part else []:
        if not isinstance(row, list) or len(row) != len(part['columns']) or not all(_plain(v) for v in row):
            raise Refused(f'{where}: each row is a list with one value for each column, text or a number.')
    _numbers(part, where, 'most')
    _values({k: v for k, v in part.items() if k not in ('columns', 'rows')}, where)


def _plain(value: Any) -> bool:
    return value is None or isinstance(value, str | int | float)


def _values(given: Row, where: str) -> None:
    for name, value in given.items():
        if not _plain(value):
            raise Refused(f'{where}: {name} is text or a number.')
    if given.get('tone') not in (None, *TONES):
        raise Refused(f'{where}: its tone is one of {", ".join(TONES)}.')
    if given.get('link') and not re.fullmatch(r'https?://\S+', str(given['link'])):
        raise Refused(f'{where}: a link starts with https:// or http://.')


def _numbers(given: Row, where: str, *names: str) -> None:
    for name in names:
        if name in given and (type(given[name]) not in (int, float) or given[name] < 0):
            raise Refused(f'{where}: {name} is a number, 0 or more.')


def _fields(given: Any, where: str, must: list[str], may: list[str] | None = None) -> Row:
    if not isinstance(given, dict):
        raise Refused(f'{where} is an object with {", ".join(must)}.')
    if missing := [name for name in must if name not in given]:
        raise Refused(f'{where} misses {", ".join(missing)}.')
    if more := set(given) - {*must, *(may or [])}:
        raise Refused(
            f'{where} has no {", ".join(sorted(more))}. It takes {", ".join([*must, *(may or [])])}.'
        )
    return given


def _many(given: Row, name: str, where: str, most: int, least: int = 1) -> list[Any]:
    many = given[name]
    if not isinstance(many, list) or not least <= len(many) <= most:
        raise Refused(f'{where}: {name} is a list of {least} to {most}.')
    return many


def files(content: str) -> set[str]:
    """The pictures a page shows."""
    found: set[str] = set()

    def look(one: Any) -> None:
        if isinstance(one, dict):
            if one.get('part') == 'pictures':
                found.update(str(item['file']) for item in one['items'])
            else:
                look(list(one.values()))
        elif isinstance(one, list):
            for each in one:
                look(each)

    look(json.loads(content))
    return found
