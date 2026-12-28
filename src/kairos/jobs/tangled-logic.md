name: Tangled logic
group: Code
sentence: Rules written in a harder way than they are
every: week
day: 5
at: 02:30
minutes: 60
cost: 3
findings: 2
needs:
---
Places where the code is harder than the rule it holds.

Begin with the functions nearest to the limits of the project's linter, those that leave a rule of it off, and those that repairs came back to again and again. Look for conditions inside conditions, a switch that changes what a function does, a value that means different things, state kept in two places, and a case that cannot happen but is handled.

Say the rule first, in one or two plain sentences. When the code can be as short as that, write it so in your copy and run the tests. A finding has the rule in words, the lines as they are, and the shorter form that passed.

Shorter alone is not better. Leave what is only a matter of style, and what is hard because the matter is hard.
