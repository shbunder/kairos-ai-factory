name: Speed of the check
group: Tests
sentence: What makes the project's check slow, and what got slower
every: week
day: 0
at: 02:30
minutes: 45
cost: 2
findings: 2
needs:
---
Time that the project's own check wastes.

Run the check once, and take the time of each of its parts and of the twenty slowest tests. Compare with the target, when the project's rules name one, and with the numbers in the earlier findings and the results of checks on the tickets.

Look for: a wait of a fixed time, the same costly preparation in many tests, a program started again for every test, work done twice in two parts of the check, parts that could run side by side, one test that takes longer than hundreds of others.

A finding has the time before and the time after a trial of the repair in your copy, on this machine, each measured more than once. It never leaves out a test or makes one weaker to win time.
