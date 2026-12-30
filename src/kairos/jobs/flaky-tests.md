name: Flaky tests
group: Tests
sentence: Tests that fail and then pass on the same code, and why
every: day
day: 0
at: 00:30
minutes: 45
cost: 2
findings: 2
needs:
board: yes
---
Tests that failed and then passed while the code stayed the same.

Read the results of checks on the tickets that moved since the session before you: `board` shows the tickets, and `ticket` gives each round of its check, with the commit and the output. Two rounds on one commit with different ends are a sign; so is a failure in a part that the ticket did not touch.

For each such test, find the root cause: a wait that is too short, an order the tests rely on, a shared file or port, the clock, chance. Show it: run that test many times, alone and beside others, or slow down the step you suspect, until it fails. Give the number of runs and of failures.

One finding for each cause, not for each failure. A longer wait or another try is no repair: say what the test should wait for. A test you cannot make fail, and whose cause you cannot name, is not shown.
