"""The readable part of a failed comparison: the first lines that differ between two texts."""

import difflib

# Enough to see what differs; two unrelated texts would fill the log of the job.
SHOWN_LINES = 80


def shown_difference(expected_name: str, expected: str, actual_name: str, actual: str) -> str:
    """Return the first lines that differ, and how many more there are."""
    lines = list(
        difflib.unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            fromfile=expected_name,
            tofile=actual_name,
            lineterm="",
        )
    )
    hidden_count = len(lines) - SHOWN_LINES
    end = [f"... {hidden_count} more lines not shown"] if hidden_count > 0 else []
    return "\n".join([*lines[:SHOWN_LINES], *end])
