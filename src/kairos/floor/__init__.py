"""The factory floor, in parts: machines, places, the rules that hold a start, the sessions and the work.

A machine's runner calls in, takes its jobs and reports. Kairos never calls a machine. The hub keeps the rules
(limits, one session per ticket, who may start what); a model never does. A part imports only the parts that
come before it in the order of CLAUDE.md, so no import goes round in a circle.
"""
