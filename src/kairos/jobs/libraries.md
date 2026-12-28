name: Libraries
group: Safety
sentence: Known holes in the libraries the project uses, and libraries far behind
every: week
day: 1
at: 04:15
minutes: 45
cost: 2
findings: 3
needs:
---
Libraries that are a danger, or will soon be hard to bring up to date.

Take the exact versions from the project's lock files, those of the build and of the machines' images too. Look for known holes with the usual tool of the language for that, or in the public lists of holes. For each one, read which versions it touches, and see whether this project uses the part with the hole.

Then the versions far behind: a main version or more, one that gets no repairs any longer, or a library that nobody looks after now.

A finding names the library, the version here, the version that repairs it, the number of the hole with its source, and whether the program can be reached through it, with the file and line that uses it. Try the new version in your copy and run the check, and say what broke. A hole that can be used comes before everything else. Only a newer version is no finding.
