"""Which lines of `repos` in runner.toml allow which repositories. A line written as a whole address means the
same repository and no other. Every other line means what it always meant."""

import pytest

from kairos.projects import allowed

# Addresses of repositories, to be tried against older lines.
ADDRESSES = [
    'https://github.com/me/x.git',  # 0
    'git@github.com:me/x.git',  # 1
    'https://github.com/me/x',  # 2
    'github.com/me/x',  # 3
    'ssh://git@github.com/me/x',  # 4
    'ssh://git@host:2222/team/x',  # 5
    'git@host:2222/team/x',  # 6
    'https://host/me/x:y',  # 7
    'https://host/me/x/y',  # 8
    'git@host:me/x:y',  # 9
    'https://evil.com/me/x',  # 10
    'https://github.com@evil.com/me/x',  # 11
    'https://github.com/me/x2',  # 12
    'https://github.com/me/x.gitfoo',  # 13
    'https://tok@github.com/me/x.git',  # 14
    'https://github.com/me/x.git.git',  # 15
    'HTTPS://GitHub.com/Me/X',  # 16
    'https://github.com/me/x/',  # 17
    'github.com/me/x:y',  # 18
    'ext::sh -c evil github.com/me/x',  # 19
]

# The table: each older line, and one character per address above, in order: `y` where the line allowed it,
# `.` where it did not. Written out from how a line allowed things before a whole address could be a line.
# The answers must not change.
OLDER_LINES = [
    ('github.com/me/*', 'yyyyy.......yyyy.yy.'),
    ('github.com/me/x', 'yyyyy.........y..y..'),
    ('github.com/me/x/*', '..................y.'),
    ('github.com/*/x', 'yyyyy.........y..y..'),
    ('*', 'yyyyyyyyyyyyyyyyyyy.'),
    ('github.com/me/*.git', '...............y....'),
    ('github.com/me/*/', '....................'),
    ('github.com/me/x.git', '...............y....'),
    ('github.com/me/x/', '....................'),
    ('github.com/me/x2', '............y.......'),
    ('github.com/me/x:y', '....................'),
    ('github.com:me/x', '....................'),
    ('github.com/me/x?', '............y.......'),
    ('me/x', '....................'),
    ('me@github.com/x', '....................'),
    ('github.com@evil.com/me/x', '....................'),
    ('HTTPS://github.com/me/x', '....................'),
    ('ext::sh -c evil github.com/me/x', '....................'),
    ('host/me/x/*', '.......yy...........'),
    ('host/2222/team/*', '.....yy.............'),
]


@pytest.mark.parametrize('line, answers', OLDER_LINES, ids=[line for line, _ in OLDER_LINES])
def test_an_older_line_allows_what_it_always_did(line: str, answers: str) -> None:
    got = ''.join('y' if allowed(address, [line]) else '.' for address in ADDRESSES)
    wrong = [address for address, one, want in zip(ADDRESSES, got, answers, strict=True) if one != want]
    assert not wrong, wrong


@pytest.mark.parametrize(
    'line, address',
    [
        # Two pairs the review named: a port is not a piece of the path, and a colon in a path is not a slash.
        ('ssh://git@host:2222/team/*', 'git@host:2222/team/x'),
        ('git@host:2222/team/*', 'ssh://git@host:2222/team/x'),
        ('https://host/me/x/y', 'https://host/me/x:y'),
        ('https://host/me/x:y', 'https://host/me/x/y'),
        # A whole address is the same repository, not a repository somewhere else on the same host.
        ('https://github.com/me/x.git', 'https://github.com/me/x.git.git'),
        ('https://github.com/me/x.git', 'https://github.com/me/x2'),
        ('https://github.com/me/x.git', 'https://github.com@evil.com/me/x.git'),
        ('https://github.com/me/x.git', 'https://github.com:8443/me/x.git'),
        ('git@github.com:me/x.git', 'https://github.com/me/x.git/y'),
        # A repository written as a plain address does not match a whole address: its port is not known.
        ('https://github.com/me/x.git', 'github.com/me/x'),
    ],
)
def test_a_whole_address_line_does_not_allow_another_repository(line: str, address: str) -> None:
    assert not allowed(address, [line])


@pytest.mark.parametrize(
    'line, address',
    [
        ('ssh://git@host:2222/team/*', 'ssh://git@host:2222/team/x'),
        ('ssh://git@host:2222/team/*', 'ssh://git@host:2222/team/x.git'),
        ('git@host:2222/team/*', 'git@host:2222/team/x'),
        ('https://github.com/someone/thing.git', 'git@github.com:someone/thing.git'),
        ('https://github.com/me/x.git', 'https://github.com/me/x'),
        ('git@github.com:someone/*', 'https://github.com/someone/thing.git'),
        ('https://github.com/me/x:y', 'https://github.com/me/x:y'),
    ],
)
def test_a_whole_address_line_allows_the_same_repository(line: str, address: str) -> None:
    assert allowed(address, [line])


@pytest.mark.parametrize(
    'line, address',
    [
        ('https://*/me/x', 'https://github.com/me/x'),  # a host that is a pattern cannot be read for certain
        ('https://github.com', 'https://github.com/me/x'),  # no path
        ('https://github.com/', 'https://github.com/me/x'),  # an empty path
        ('git@github.com:', 'git@github.com:me/x'),
        ('https://github.com/me/x?', 'https://github.com/me/x'),  # a ? is not plain: not read at all
    ],
)
def test_a_whole_address_that_cannot_be_read_allows_nothing(line: str, address: str) -> None:
    assert not allowed(address, [line])
