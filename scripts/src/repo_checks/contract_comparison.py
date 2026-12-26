"""The gate that compares a backend's API documents with the committed ones (ADR-0120, rule 6).

`python -m repo_checks.contract_comparison nest` reads what the backend's own command generated,
`backend-nest/openapi.generated.json` for `contract/openapi.json`, and the same for every other
committed document. Both documents are first brought to one form (`openapi_normalization`). Then two
gates, both blocking (CTR-R35):

- the API client generated from each is identical: a frontend works unchanged with either backend;
- `oasdiff` reports no difference: it sees what the client does not show, such as response headers.

What neither sees still fails, such as the order of an enumeration in a header: the accepted
differences are those the normalization removes, and no other (CTR-D27).

The operations the backend declares in its gap file are first left out of both documents, until
their end date (CTR-R36).
"""

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from repo_checks import api_client, contract
from repo_checks.conformance_gaps import RefusedGapsError, backend_folder, declared_gaps
from repo_checks.openapi_normalization import normalized_text
from repo_checks.openapi_operations import without_operations
from repo_checks.text_difference import shown_difference

# It takes a fraction of a second; a hung tool must fail the check, not hold the job.
TIMEOUT_SECONDS = 60
OPENAPI_VERSION = "3.1"


@dataclass(frozen=True)
class Comparison:
    """A committed API document and the one a backend generated, relative to the repository."""

    committed: Path
    generated: Path


def comparisons_for(backend: str) -> tuple[Comparison, ...]:
    """Pair every committed document with the build output of this backend."""
    return tuple(
        Comparison(
            committed=document.path,
            generated=backend_folder(backend) / f"{document.path.stem}.generated.json",
        )
        for document in contract.DOCUMENTS
    )


def comparison_problems(
    root: Path, comparison: Comparison, declared_operations: frozenset[str] = frozenset()
) -> list[str]:
    """Return what stops the two documents from being the same contract; empty when they are.

    The operations declared as gaps are left out of both.
    """
    paths = (comparison.committed, comparison.generated)
    missing = [f"missing: {path}" for path in paths if not (root / path).is_file()]
    if missing:
        return missing
    committed, generated = (json.loads((root / path).read_text(encoding="utf-8")) for path in paths)
    other_versions = [
        f"{path}: not an OpenAPI {OPENAPI_VERSION} document"
        for path, document in zip(paths, (committed, generated), strict=True)
        if not str(document.get("openapi")).startswith(f"{OPENAPI_VERSION}.")
    ]
    if other_versions:
        return other_versions
    committed_text, generated_text = (
        normalized_text(without_operations(document, declared_operations))
        for document in (committed, generated)
    )
    return _differences(root, comparison, committed_text, generated_text)


def _differences(
    root: Path, comparison: Comparison, committed_text: str, generated_text: str
) -> list[str]:
    """Run the two gates on the normalized documents."""
    with tempfile.TemporaryDirectory() as scratch:
        committed = Path(scratch) / "committed.json"
        generated = Path(scratch) / "generated.json"
        committed.write_text(committed_text, encoding="utf-8")
        generated.write_text(generated_text, encoding="utf-8")
        problems = [
            f"the generated client differs: {difference}"
            for difference in _client_differences(root, committed, generated)
        ]
        report = oasdiff_report(committed, generated)
    if report:
        problems.append(f"oasdiff reports a difference:\n{report}")
    if committed_text != generated_text:
        shown = shown_difference(
            str(comparison.committed), committed_text, str(comparison.generated), generated_text
        )
        problems.append(f"the normalized documents differ:\n{shown}")
    return problems


def _client_differences(root: Path, committed: Path, generated: Path) -> list[str]:
    committed_client = committed.with_name("committed-client")
    generated_client = generated.with_name("generated-client")
    api_client.generate(root, committed, committed_client)
    api_client.generate(root, generated, generated_client)
    return api_client.differences(committed_client, generated_client)


def oasdiff_report(committed: Path, generated: Path) -> str:
    """Return what `oasdiff` finds between two normalized documents, in either direction."""
    return _one_way_report(committed, generated) or _one_way_report(generated, committed)


def _one_way_report(base: Path, revision: Path) -> str:
    compared = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "oasdiff",
            "diff",
            str(base.resolve()),
            str(revision.resolve()),
            "--fail-on-diff",
            # Under `anyOf` and `oneOf`, a schema written in place is not the component it copies:
            # the names of the components are contract (ADR-0120, rule 3). Elsewhere the tool
            # makes no difference between them, and the generated client does.
            "--match-inline-refs=false",
            "--allow-external-refs=false",
        ],
        # The tool also reads options from a file, of the current folder or named by a variable:
        # one could leave differences out. There is none here.
        cwd=base.parent,
        env={
            name: value
            for name, value in os.environ.items()  # noqa: TID251 - only to pass it on, reduced
            if not name.startswith("OASDIFF_")
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if compared.returncode == 0:
        return ""
    # 1 is a difference, which it prints; any other code, or no report, is a failure of the tool.
    if compared.returncode != 1 or not compared.stdout.strip():
        raise RuntimeError(f"oasdiff failed:\n{compared.stderr}")
    return compared.stdout


def main(arguments: list[str], today: date) -> int:
    if len(arguments) != 1:
        sys.stderr.write("usage: python -m repo_checks.contract_comparison <backend>\n")
        return 2
    root = Path.cwd()
    try:
        gaps = declared_gaps(root, arguments[0], today)
    except RefusedGapsError as refusal:
        sys.stderr.write(f"{refusal}\n")
        return 1
    problems = [
        f"{comparison.generated}: {problem}"
        for comparison in comparisons_for(arguments[0])
        for problem in comparison_problems(root, comparison, gaps.operations)
    ]
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    # The one read of the clock: a gap holds until its end date.
    sys.exit(main(sys.argv[1:], datetime.now(UTC).date()))  # noqa: TID251
