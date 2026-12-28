name: Bugs in the logic
group: Code
sentence: The trickiest rules written out as a table of cases, and the cases the code gets wrong
every: week
day: 6
at: 02:30
minutes: 90
cost: 6
findings: 3
needs:
---
Cases that the code gets wrong and nobody thought of.

Choose one or two rules where much comes together: states and who may change them, time and time zones, money, limits, two things at the same moment, trying again after a failure, what happens when a step fails halfway. Prefer one that changed lately and that no earlier session looked at.

Take what should happen from the documents, the tickets and the tests, not from the code. Write the rule out as a table: each thing that can vary, its values with the edges, and the right answer for each combination. Then go through the code for every row, and run the rows you doubt.

A finding is a row for which the program does the wrong thing: the input, what should happen and which text says so, and what happened when you ran it. Say in your last message which rules you wrote out, also when all rows were right.
