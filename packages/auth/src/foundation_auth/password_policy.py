"""What makes a new password acceptable (C02, rule 4 of sign-up).

A password is chosen long enough and not among the most common ones. No rule on symbols or digits
is imposed. The list of common passwords is a file shipped with the package, so the check needs no
network, in development, tests and production alike. The functions are pure; the list is read once.
"""

from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Final

DEFAULT_MINIMUM_LENGTH: Final = 12
# A longer text is refused before it is hashed: the cost of a hash must not be set by the caller.
MAXIMUM_LENGTH: Final = 1024
COMMON_PASSWORDS_FILE: Final = "common_passwords.txt"


@dataclass(frozen=True)
class PasswordTooShort:
    minimum: int


@dataclass(frozen=True)
class PasswordTooLong:
    maximum: int


@dataclass(frozen=True)
class PasswordTooCommon:
    pass


PasswordFault = PasswordTooShort | PasswordTooLong | PasswordTooCommon


@cache
def common_passwords() -> frozenset[str]:
    """The shipped list, in lower case, one password per line; blank lines and `#` lines skipped."""
    text = resources.files(__package__).joinpath(COMMON_PASSWORDS_FILE).read_text("utf-8")
    return frozenset(
        line.lower() for line in text.splitlines() if line and not line.startswith("#")
    )


def password_faults(
    password: str, minimum_length: int, common: frozenset[str] | None = None
) -> tuple[PasswordFault, ...]:
    """Every rule `password` breaks, none when it is acceptable.

    Length counts characters (code points), as people type them. The comparison with the list
    ignores case; the password itself is never changed, trimmed or normalized.
    """
    listed = common_passwords() if common is None else common
    if len(password) > MAXIMUM_LENGTH:
        return (PasswordTooLong(MAXIMUM_LENGTH),)
    faults: list[PasswordFault] = []
    if len(password) < minimum_length:
        faults.append(PasswordTooShort(minimum_length))
    if password.lower() in listed:
        faults.append(PasswordTooCommon())
    return tuple(faults)
