name: Missing tests
group: Tests
sentence: Code that changes or breaks often and is hardly tested
every: week
day: 2
at: 02:30
minutes: 75
cost: 4
findings: 3
needs:
---
Code where the next change is likely to break something without anybody noticing.

Count which files changed most in the last three months, and in which a bug was repaired most often: the history and the tickets of type bug say so. Beside that, take which of their lines the tests reach. Use the project's own measure of that when it has one, else read the tests of those files.

The files high on both lists come first. In them, look for what matters and has no test: a refusal, what happens when something fails halfway, a limit, an old bug whose repair has no test.

A finding names the behaviour that is not held, not a percentage: the file and line, how often it changed or broke, the cases a test must cover, and a small break in your copy that all tests let through.
