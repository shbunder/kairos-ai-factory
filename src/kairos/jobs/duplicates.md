name: Duplicates
group: Code
sentence: Things that do nearly the same in slightly different ways
every: week
day: 4
at: 02:30
minutes: 60
cost: 4
findings: 2
needs:
---
The same thing done in several places, a little differently each time.

Look for rules, calculations, checks of what comes in, texts and helpers that stand more than once; for a helper written again where a library or an own part has it already; and for places that must be changed together, which the history shows by files that always change in the same commits.

It matters when the copies can drift apart, and most when they already did: then find an input for which they give different answers, and show it. Two pieces that only look alike and change for different reasons are no finding.

A finding names every place with its file and line, says what differs and which one is right, and where the one version should stand.
