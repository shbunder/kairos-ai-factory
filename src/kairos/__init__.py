"""Kairos: an AI factory for software projects."""

from importlib.metadata import version

__version__ = version('kairos')  # build_version.py makes it
# The protocol: what hub and runner say to each other. It goes up only when they would misunderstand each
# other (the rule is in CLAUDE.md). A runner with the same number works, whatever its commit.
# 2: a runner over leaves a job it will not start with `left`. A hub of 1 does not read it, so it would mark
# the job done: the two are refused to each other.
# 3: a job of kind `command` (a project's command, run without a session) and its `result`. A runner of 2
# reads neither, so it gets no work, and its page says to upgrade (machines.refusal).
# 4: a phase's command of a branch (`ref`) the job runs in. A runner of 3 reads no `ref` and checks out the
# project's main branch, so it would judge a ticket's command on main: the two are refused to each other.
# 6: a command's `commit`: a step after another runs on the exact commit that one passed. A runner of 5 reads
# none and runs the branch's tip, so it would judge the wrong commit: the two are refused to each other.
PROTOCOL = 6

# A session at work that says no line for this long is named as silent on the page, and told to the
# orchestrator once (floor/sessions.py). A program that says nothing for this long after its input was closed
# is ended by its runner (runner/session.py). One number for both, and not a setting.
SILENT = 45 * 60.0
