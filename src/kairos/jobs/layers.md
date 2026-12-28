name: Layers
group: Code
sentence: Code in the wrong part, and parts no rule holds in their place
every: month
day: 7
at: 05:45
minutes: 60
cost: 4
findings: 2
needs:
---
Places where the code breaks the design it says it has.

Read the documents on the design first, and any rule that a check holds on which part may use which. Then look for: a part that reaches past its neighbour into another; knowledge that stands in the wrong part; parts that need each other in a circle; new files that no rule names; and a rule in a document that no check holds and that the code breaks.

A finding quotes the sentence of the design with its document, and the file and line that breaks it. Say which of the two should change. Where a rule could be held by the project's check and is not, propose the rule and show in your copy that it catches this case.

Do not propose another design: that is not yours.
