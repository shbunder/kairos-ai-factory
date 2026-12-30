name: Mistakes that come back
group: The factory
sentence: The same remark in several reviews, and the check that would end it
every: week
day: 6
at: 04:15
minutes: 45
cost: 3
findings: 2
needs:
board: yes
---
Mistakes that a review catches again and again, and that a check could catch for good.

Read the tickets that were sent back in the last month: `ticket` gives the comments of the reviews and the results of each round. Put the remarks in groups by their cause, not by their words. Leave out what came only once or twice.

For each group, find the cheapest thing that would end it: a rule of the linter that is switched off, a test over all files, a step in the check, a safer helper, and only last a sentence in the instructions. Write it in your copy, and run it on the code as it is and on one of the old mistakes.

A finding names the tickets with the remark, at least three, the rule you propose, that it catches the old mistake, and what it reports in the code of today. A rule that also refuses good code is not ready.
