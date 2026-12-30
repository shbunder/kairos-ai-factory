name: Planted bugs
group: Tests
sentence: Small bugs planted in the newest lines, and those that no test notices
every: day
day: 0
at: 01:30
minutes: 45
cost: 3
findings: 2
needs:
new: yes
---
Rules in the newest code that no test holds.

Take the lines that came onto the main branch since the session before you; in the first session, those of the last week. Never the whole code. Choose the ones that decide something: a comparison, a limit, a refusal, a default, a branch for a rare case. Leave out logs, words and generated files.

Plant one small bug at a time in your copy: turn a comparison round, move a limit by one, leave out a condition, return early. Use the project's tool for this when it has one, else do it by hand on at most fifteen places. Run the tests that touch the file, and the whole suite once for those that survive. Put each line back before the next.

A finding is a planted bug that no test noticed and that a user or a builder would: the line, what you changed, the command that still passed, and the case a new test must hold. A change that makes no difference to what the program does is none.
