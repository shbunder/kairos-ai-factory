"""Starts a program that hears nothing of the machine's network addresses: `still_network.py PROGRAM ARGS...`.

Chromium drops every connection it has, those to 127.0.0.1 too, when any address of the machine comes or goes
(ERR_NETWORK_CHANGED). Docker does that each time it starts or ends a container. A page of a test that then
loses one of its scripts never draws, and its test fails (KAI-394). Chromium has no switch for it.

On Linux it hears of the addresses on a netlink socket, and one that gets none goes on as if the network never
changes. So this refuses that one kind of socket, by a rule in the kernel that the program and all it starts
keep, and then becomes the program: the same process, with the same number.

Elsewhere, or where the kernel takes no such rule, the program starts as it is.
"""

import ctypes
import errno
import os
import platform
import socket
import struct
import sys

# The kernel's names, from linux/prctl.h, linux/seccomp.h, linux/bpf_common.h and linux/audit.h.
PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 38, 22, 2
LOAD, SAME, GIVE = 0x20, 0x15, 0x06  # load a word of the call, jump when it is equal, give the verdict
ALLOW, REFUSE = 0x7FFF0000, 0x00050000
# Of each kind of processor: its number in the kernel, and that of its call `socket`.
KINDS = {'x86_64': (0xC000003E, 41), 'aarch64': (0xC00000B7, 198)}


def _rule(kind: int, call: int) -> bytes:
    """Refuses `socket(AF_NETLINK, ...)` with EACCES, and allows all else."""
    steps = [
        (LOAD, 0, 0, 4),  # the kind of processor the call is for
        (SAME, 0, 5, kind),
        (LOAD, 0, 0, 0),  # the number of the call
        (SAME, 0, 3, call),
        (LOAD, 0, 0, 16),  # its first argument
        (SAME, 0, 1, getattr(socket, 'AF_NETLINK', 16)),
        (GIVE, 0, 0, REFUSE | errno.EACCES),
        (GIVE, 0, 0, ALLOW),
    ]
    return b''.join(struct.pack('HBBI', *step) for step in steps)


def still() -> bool:
    """Puts the rule on this process. False where the machine or its kernel has none."""
    kind = KINDS.get(platform.machine())
    if not sys.platform.startswith('linux') or kind is None:
        return False
    rule = _rule(*kind)
    held = ctypes.create_string_buffer(rule, len(rule))
    program = struct.pack('HP', len(rule) // 8, ctypes.addressof(held))
    libc = ctypes.CDLL(None)
    word = ctypes.c_ulong
    return (
        libc.prctl(PR_SET_NO_NEW_PRIVS, word(1), word(0), word(0), word(0)) == 0
        and libc.prctl(PR_SET_SECCOMP, word(SECCOMP_MODE_FILTER), program, word(0), word(0)) == 0
    )


if __name__ == '__main__':
    still()
    os.execv(sys.argv[1], sys.argv[1:])  # noqa: S606 (it is to become the program, with no shell between)
