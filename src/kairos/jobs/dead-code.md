name: Dead code
group: Code
sentence: Code nothing reaches, settings nobody reads, and leftovers whose time is over
every: week
day: 3
at: 02:30
minutes: 60
cost: 4
findings: 3
needs:
---
What can be taken out and nobody would miss.

Look for functions, files, routes, styles and pictures that nothing uses; settings that are written and never read; branches that can no longer be reached; libraries that are listed and not used; steps that carried old data over and whose date passed; notes of work to do that was done.

Before you call something dead, search for its name as text in the whole repository: in tests, scripts, settings, documents and pages, and in names that are put together while the program runs. What the outside may call, such as a public address or a command, is not dead because nothing inside calls it. What only its own test uses is dead.

Prove it: take it out in your copy, and run the project's check. Put things that go together in one finding, with the list of files and how many lines go.
