"""Password hashing: Argon2id with explicit parameters (ADR-0019).

The pure functions hash and check one password with the parameters they are given: nothing is read
from the environment here, the application reads its settings and passes them in (ADR-0072). The
`PasswordHashing` value adds what a server needs around them: a pool of threads sized from a
memory budget, so the event loop never waits for a hash and no more hashes run than the budget
allows, and a dummy hash so an unknown account costs about what a known one does.

The library is pwdlib over argon2-cffi. A stored hash is a PHC string that carries its own
parameters, so a hash made with older parameters still verifies; `check_password` says when it
should be replaced. A password is never truncated or normalized.
"""

import asyncio
import secrets
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Final

from pwdlib.hashers.argon2 import Argon2Hasher

# OWASP's minimum configuration for Argon2id: 19 MiB, two iterations, one lane. These are the
# defaults of the settings (contract/settings.md); an operator raises them after running the
# benchmark on the target machine (ADR-0019).
DEFAULT_MEMORY_KIB: Final = 19456
DEFAULT_TIME_COST: Final = 2
DEFAULT_PARALLELISM: Final = 1
DEFAULT_MEMORY_BUDGET_MIB: Final = 256
DEFAULT_PROCESSES: Final = 1

# The prefix every stored hash has; the database checks it too (contract/stored-formats.md).
PHC_PREFIX: Final = "$argon2id$"
_KIB_PER_MIB: Final = 1024


@dataclass(frozen=True)
class PasswordHashParameters:
    """The cost of one hash: memory in KiB, iterations, lanes (RFC 9106's m, t and p)."""

    memory_kib: int = DEFAULT_MEMORY_KIB
    time_cost: int = DEFAULT_TIME_COST
    parallelism: int = DEFAULT_PARALLELISM

    def __post_init__(self) -> None:
        if self.parallelism < 1 or self.time_cost < 1 or self.memory_kib < 8 * self.parallelism:
            message = "Argon2 needs a time cost and a parallelism of at least 1, and memory of at least 8 KiB per lane"
            raise ValueError(message)


@dataclass(frozen=True)
class PasswordAccepted:
    """The password matches. `new_hash` replaces the stored one when its parameters are outdated."""

    new_hash: str | None


@dataclass(frozen=True)
class PasswordRejected:
    """The password does not match."""


PasswordCheck = PasswordAccepted | PasswordRejected


def hash_password(parameters: PasswordHashParameters, password: str) -> str:
    """The PHC string of `password`, with a fresh random salt."""
    return _hasher(parameters).hash(password)


def check_password(
    parameters: PasswordHashParameters, password: str, stored_hash: str
) -> PasswordCheck:
    """Compare `password` with `stored_hash`, using the parameters the stored hash carries.

    A hash that is not a valid Argon2 string is a bug or a corrupted row, not a wrong password:
    the library's error is raised.
    """
    hasher = _hasher(parameters)
    if not hasher.verify(password, stored_hash):
        return PasswordRejected()
    return PasswordAccepted(
        new_hash=hash_password(parameters, password)
        if hasher.check_needs_rehash(stored_hash)
        else None
    )


def concurrent_hashes_allowed(
    parameters: PasswordHashParameters, memory_budget_mib: int, processes: int
) -> int:
    """How many hashes one process may compute at once: budget ÷ memory per hash ÷ processes.

    At least 1, so a budget too small for one hash slows sign-in down instead of stopping it.
    """
    if processes < 1:
        message = "the number of processes that hash is at least 1"
        raise ValueError(message)
    per_process_kib = memory_budget_mib * _KIB_PER_MIB // processes
    return max(per_process_kib // parameters.memory_kib, 1)


@dataclass(frozen=True)
class PasswordHashing:
    """What an application holds to hash and verify without blocking or exhausting memory.

    The hashes run in a pool of threads of their own, as many as the memory budget allows. A
    thread cannot be cancelled: were the slots a semaphore around the default pool, a request
    cancelled in the middle of a hash would free its slot while its thread went on using the
    memory. With the pool, the threads are the limit, and email or other work keeps the default
    pool to itself. Close it with `shutdown()` when the process stops.
    """

    parameters: PasswordHashParameters
    executor: ThreadPoolExecutor
    dummy_hash: str

    async def hash(self, password: str) -> str:
        """Hash `password`; it waits in the pool's queue for a free slot of the memory budget."""
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, hash_password, self.parameters, password
        )

    async def check(self, password: str, stored_hash: str) -> PasswordCheck:
        """Check `password` against a stored hash; the re-hash, when due, is in the same slot."""
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, check_password, self.parameters, password, stored_hash
        )

    def shutdown(self) -> None:
        """Wait for the hashes under way and refuse new ones."""
        self.executor.shutdown(wait=True, cancel_futures=True)

    async def check_unknown_account(self, password: str) -> PasswordRejected:
        """The same work as `check` for an account that does not exist, and always a rejection."""
        await self.check(password, self.dummy_hash)
        return PasswordRejected()


def create_password_hashing(
    parameters: PasswordHashParameters, memory_budget_mib: int, processes: int
) -> PasswordHashing:
    """Build the hashing of one process: one hash is computed here, for the dummy hash."""
    return PasswordHashing(
        parameters=parameters,
        executor=ThreadPoolExecutor(
            max_workers=concurrent_hashes_allowed(parameters, memory_budget_mib, processes),
            thread_name_prefix="password-hash",
        ),
        dummy_hash=hash_password(parameters, secrets.token_urlsafe(32)),
    )


def _hasher(parameters: PasswordHashParameters) -> Argon2Hasher:
    return Argon2Hasher(
        time_cost=parameters.time_cost,
        memory_cost=parameters.memory_kib,
        parallelism=parameters.parallelism,
    )
