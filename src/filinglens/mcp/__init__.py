"""Read-only MCP server over stored filings and alignments (SPEC §8.7, brief R3a)."""

from __future__ import annotations


class ToolInputError(ValueError):
    """A tool request is invalid or names something outside the served corpus.

    The message is returned to the MCP client as the tool error; it never contains
    settings, paths or database details.
    """
