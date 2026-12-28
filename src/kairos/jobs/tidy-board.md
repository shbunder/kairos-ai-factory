name: Tidy board
group: The factory
sentence: Tickets that say the same, clash, wait for nothing or are done already
every: week
day: 0
at: 07:15
minutes: 45
cost: 3
findings: 3
needs:
board: yes
---
Tickets that send people the wrong way.

Go through the open tickets with `board`, and read with `ticket` those that you doubt. Look for: two that ask for the same; two that cannot both be done; one that waits for a ticket that was finished or given up; one whose work is in the code already; one about a part that no longer exists; one that is ready and does not say how it can be shown to be done; and one that is too large to be one piece of work.

Prove it in the text and the code: quote both tickets, or name the file and line or the commit that did the work. That a ticket is old proves nothing.

You move and change no ticket. Where one ticket is concerned, write a `comment` on it. Where several are, or where the order of work must change, add one finding that names them all and says for each what you would do and why.
