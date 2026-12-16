"""The benchmark reports latency and memory for each setting it is given (ADR-0019)."""

from foundation_auth.benchmark import run_benchmark
from foundation_auth.passwords import PasswordHashParameters

FAST = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)


def test_one_row_per_setting_counts_every_hash_of_every_process() -> None:
    rows = run_benchmark(FAST, concurrent_hashes=[1, 2], processes=2, rounds=2)

    assert [(row.concurrent_hashes, row.processes, row.hashes) for row in rows] == [
        (1, 2, 4),
        (2, 2, 8),
    ]
    assert all(0 < row.median_latency_ms <= row.max_latency_ms for row in rows)
    assert all(row.peak_memory_mib > 0 for row in rows)
