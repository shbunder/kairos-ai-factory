"""A stand-in file server for the start check of a challenger: it says exactly the tools it is given on the
command line, and nothing else. Used by test_reading.py in place of the real server."""

import sys

from fastmcp import FastMCP


def answer() -> str:
    return ''


mcp = FastMCP('fake')
for named in sys.argv[1:]:
    mcp.tool(answer, name=named)

if __name__ == '__main__':
    mcp.run()
