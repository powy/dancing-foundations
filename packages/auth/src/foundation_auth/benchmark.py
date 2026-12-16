"""The password hashing benchmark (ADR-0019): latency and peak memory on the machine it runs on.

For each requested number of concurrent hashes it starts `processes` worker processes, each
computing that many hashes at once in threads, as the application does, and reports the latency
of a hash and the memory the workers used at their peak. The operator reads it before going to
production and sets the parameters and the memory budget from it.
"""

import resource
import statistics
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from multiprocessing import get_context

from foundation_auth.passwords import PasswordHashParameters, hash_password

_TEXT_TO_HASH = "benchmark-password-not-a-secret"
_BYTES_PER_KIB = 1024


@dataclass(frozen=True)
class BenchmarkRow:
    """What one setting of N concurrent hashes × M processes measured."""

    concurrent_hashes: int
    processes: int
    hashes: int
    median_latency_ms: float
    max_latency_ms: float
    peak_memory_mib: float


@dataclass(frozen=True)
class _WorkerResult:
    latencies_ms: tuple[float, ...]
    peak_memory_kib: int


def run_benchmark(
    parameters: PasswordHashParameters,
    concurrent_hashes: Sequence[int],
    processes: int,
    rounds: int,
) -> tuple[BenchmarkRow, ...]:
    """One row per value of `concurrent_hashes`; each worker computes it `rounds` times in a row."""
    return tuple(
        _measure(parameters, concurrent, processes, rounds) for concurrent in concurrent_hashes
    )


def _measure(
    parameters: PasswordHashParameters, concurrent: int, processes: int, rounds: int
) -> BenchmarkRow:
    # `spawn` gives every worker a fresh interpreter, so its peak memory is its own and not
    # inherited from this process.
    with ProcessPoolExecutor(max_workers=processes, mp_context=get_context("spawn")) as pool:
        futures = [pool.submit(_worker, parameters, concurrent, rounds) for _ in range(processes)]
        results = [future.result() for future in futures]
    latencies = [latency for result in results for latency in result.latencies_ms]
    return BenchmarkRow(
        concurrent_hashes=concurrent,
        processes=processes,
        hashes=len(latencies),
        median_latency_ms=round(statistics.median(latencies), 1),
        max_latency_ms=round(max(latencies), 1),
        peak_memory_mib=round(sum(r.peak_memory_kib for r in results) / _BYTES_PER_KIB, 1),
    )


def _worker(parameters: PasswordHashParameters, concurrent: int, rounds: int) -> _WorkerResult:
    with ThreadPoolExecutor(max_workers=concurrent) as threads:
        latencies = [
            latency
            for _ in range(rounds)
            for latency in threads.map(_timed_hash, [parameters] * concurrent)
        ]
    return _WorkerResult(latencies_ms=tuple(latencies), peak_memory_kib=_peak_memory_kib())


def _timed_hash(parameters: PasswordHashParameters) -> float:
    started = time.perf_counter()
    hash_password(parameters, _TEXT_TO_HASH)
    return (time.perf_counter() - started) * 1000


def _peak_memory_kib() -> int:
    """The process's peak resident memory: Linux reports KiB, macOS bytes."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak // _BYTES_PER_KIB if sys.platform == "darwin" else peak
