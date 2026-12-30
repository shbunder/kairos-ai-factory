name: Too much structure
group: Code
sentence: Layers and abstractions that have only one user
every: month
day: 3
at: 05:45
minutes: 60
cost: 4
findings: 2
needs:
---
Structure that costs more than it gives.

Look for an interface with one version behind it, a layer that only passes things on, a setting that always has the same value, a general solution with one use, a base class with one child, a file that only collects names, and a tool or library brought in for a few lines.

Ask of each what would be lost without it. The history and the documents may say why it is there: a boundary that is a choice of the project, or work that is planned in a ticket, is no finding.

Take it out in your copy, and run the check. A finding says how many lines and files go, what a reader no longer needs to know, and that the check passed without it.
