"""The password hashing benchmark: `python -m app.argon2_benchmark` (ADR-0019, CTR-R21).

Run it on the machine that will serve the application, with the production settings, before going
to production: it reports the latency of one hash and the peak memory of the workers for each
number of concurrent hashes and each number of processes asked, and what the memory budget allows.
It writes nothing and needs no database. Exit code 0 when it ran.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict

from foundation_auth.benchmark import BenchmarkRow, run_benchmark
from foundation_auth.passwords import PasswordHashParameters, concurrent_hashes_allowed

from app.core.config import Settings

DEFAULT_CONCURRENT = (1, 2, 4)
DEFAULT_ROUNDS = 3


def parse_counts(text: str) -> tuple[int, ...]:
    """`1,2,4` as numbers; every one is at least 1."""
    counts = tuple(int(piece) for piece in text.split(","))
    if min(counts) < 1:
        message = "counts are whole numbers of at least 1, comma-separated"
        raise argparse.ArgumentTypeError(message)
    return counts


def parse_rounds(text: str) -> int:
    """A whole number of at least 1."""
    rounds = int(text)
    if rounds < 1:
        message = "rounds is a whole number of at least 1"
        raise argparse.ArgumentTypeError(message)
    return rounds


def report(
    parameters: PasswordHashParameters,
    allowed: int,
    rows: Sequence[BenchmarkRow],
) -> dict[str, object]:
    """The benchmark's result as the `--json` document."""
    return {
        "parameters": {
            "memory_kib": parameters.memory_kib,
            "time_cost": parameters.time_cost,
            "parallelism": parameters.parallelism,
        },
        "concurrent_hashes_allowed_per_process": allowed,
        "results": [asdict(row) for row in rows],
    }


def report_text(document: dict[str, object], rows: Sequence[BenchmarkRow]) -> str:
    """The same result for a person."""
    lines = [
        f"Argon2id with {document['parameters']}",
        f"The memory budget allows {document['concurrent_hashes_allowed_per_process']} "
        "concurrent hashes per process.",
        "concurrent  processes  hashes  median ms  max ms  peak memory MiB (all workers)",
    ]
    lines.extend(
        f"{row.concurrent_hashes:>10}  {row.processes:>9}  {row.hashes:>6}  "
        f"{row.median_latency_ms:>9}  {row.max_latency_ms:>6}  {row.peak_memory_mib:>10}"
        for row in rows
    )
    lines.append(
        "Peak memory includes each worker's interpreter and imports: tens of MiB beyond the hashes."
    )
    return "\n".join(lines) + "\n"


def main(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="argon2_benchmark", description=__doc__)
    parser.add_argument("--concurrent", type=parse_counts, default=DEFAULT_CONCURRENT)
    parser.add_argument("--processes", type=parse_counts, default=None)
    parser.add_argument("--rounds", type=parse_rounds, default=DEFAULT_ROUNDS)
    parser.add_argument("--json", action="store_true", dest="as_json")
    options = parser.parse_args(arguments)

    settings = Settings()
    parameters = settings.argon2_parameters()
    processes = options.processes or (settings.argon2_processes,)
    rows = tuple(
        row
        for process_count in processes
        for row in run_benchmark(parameters, options.concurrent, process_count, options.rounds)
    )
    allowed = concurrent_hashes_allowed(
        parameters, settings.argon2_memory_budget_mib, settings.argon2_processes
    )
    document = report(parameters, allowed, rows)
    sys.stdout.write(
        json.dumps(document, indent=2) + "\n" if options.as_json else report_text(document, rows)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
