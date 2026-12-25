"""The gate that compares a backend's API documents with the committed ones (ADR-0120, rule 6)."""

import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Comparison:
    """A committed API document and the one a backend generated, relative to the repository."""

    committed: Path
    generated: Path


def comparisons_for(backend: str) -> tuple[Comparison, ...]:
    """Pair every committed document with the build output of this backend."""
    raise NotImplementedError


def comparison_problems(root: Path, comparison: Comparison) -> list[str]:
    """Return what stops the two documents from being the same contract; empty when they are."""
    raise NotImplementedError


def oasdiff_report(committed: Path, generated: Path) -> str:
    """Return what `oasdiff` finds between two normalized documents, in either direction."""
    raise NotImplementedError


def main(arguments: list[str]) -> int:
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
