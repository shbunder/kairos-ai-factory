name: What the review missed
group: The factory
sentence: Bugs found after the work had landed, and why nobody saw them before
every: month
day: 23
at: 05:45
minutes: 60
cost: 4
findings: 2
needs:
board: yes
---
Why bugs get past the check and the review.

Take the bugs that were added in the last month about work that had landed. For each, find the change that brought it in, through the history and the tickets, and then the review of that change and its tests.

Ask what would have shown it: a test that was missing or could not fail, a question the ticket left open, a part the reviewer did not say they looked at, a check that does not run on that kind of change, a difference between the test and real use.

One bug proves little. A finding is a cause behind at least two of them, with the tickets, the changes and the reviews named, and the smallest change in the check, in the tests or in what a reviewer is told that would have caught them. It is about the way of working, never about who did it.
