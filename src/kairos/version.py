"""Which of two versions of Kairos is the older one."""

import re


def older(one: str, than: str) -> bool:
    """A version that cannot be read is older than any. One that was never told is not called old."""
    return bool(one) and _numbers(one) < _numbers(than)


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r'\d+', version))
