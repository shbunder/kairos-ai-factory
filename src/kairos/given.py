"""What comes in from outside, before anything uses it: only the fields that were asked for, each of the type
it must have."""

import re
from typing import Any

from kairos.errors import Refused
from kairos.store import Row

# The name of a field, and its type. A list with a type in it: a list of those.
type Shape = dict[str, Any]

_CALLED = {
    str: 'text',
    int: 'a whole number',
    float: 'a number',
    bool: 'yes or no',
    dict: 'a set of named values',
}


# Half of a character pair, alone: Python reads a whole pair in JSON as one character.
_HALF = re.compile('[\ud800-\udfff]')


def whole(told: Any) -> Any:
    """What a request says, with U+FFFD in place of each half of a character pair, such as half an emoji. A
    program that cuts a text at a fixed length leaves such a half. It means nothing and no database takes it,
    and nobody should lose a long text over it."""
    if isinstance(told, str):
        return _HALF.sub('\ufffd', told)
    if isinstance(told, list):
        return [whole(one) for one in told]
    if isinstance(told, dict):
        return {whole(name): whole(value) for name, value in told.items()}
    return told


def only(told: Any, shape: Shape) -> Row:
    """Fields that are not in `shape` are left out: functions also have switches that are for Kairos itself.
    One that is there but empty (null) counts as not given."""
    if type(told) is not dict:
        raise Refused(f'This takes named values: {", ".join(shape)}.')
    out = {name: told[name] for name in shape if told.get(name) is not None}
    for name, value in out.items():
        kind = shape[name]
        if isinstance(kind, list):
            if type(value) is not list or any(type(one) is not kind[0] for one in value):
                raise Refused(f'{name} is a list, and each thing in it is {_CALLED[kind[0]]}.')
        elif type(value) is not kind and (kind, type(value)) != (float, int):  # true is no number
            raise Refused(f'{name} is {_CALLED[kind]}.')
    return out
