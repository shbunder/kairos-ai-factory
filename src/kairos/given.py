"""What comes in from outside, before anything uses it: only the fields that were asked for, each of the type
it must have."""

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
