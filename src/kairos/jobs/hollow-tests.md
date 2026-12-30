name: Tests that cannot fail
group: Tests
sentence: Tests that still pass when what they test is broken, and tests that repeat another
every: week
day: 1
at: 02:30
minutes: 75
cost: 4
findings: 3
needs:
---
Tests that protect nothing.

Look for tests with no check in them, or one that is always true; tests that replace the very thing they mean to test; tests that swallow the error; tests that compare a value with itself, or with what the same code gave; tests that are always skipped; and tests that another one repeats case for case.

Prove each: break what its name says it tests, in your copy, and run it. When it still passes, it is a finding: give the break, the command and what it printed. For a repeated test, show that both notice the same breaks and nothing else.

Take one folder or one part at a time, the most important first.
