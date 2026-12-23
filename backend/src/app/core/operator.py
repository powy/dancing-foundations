"""The operator context: who acts through the operations command line, where, and why (ADR-0074).

An operator is not an account, so the permissions of the API (`OrganizationContext`, ADR-0054) do
not apply to a service they call. A service that an operation uses takes this context as an
argument, as the services of the API take their own, and writes its audit event from it.

The operator's name is only what the person declared (`--operator`): a container's user is not
the person acting, and the host's own facility is the proof of who launched the run (ADR-0074,
point 2). The reason is mandatory.
"""

import re
from dataclasses import dataclass

from app.core.config import Environment

OPERATOR_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
MIN_REASON_LENGTH = 3
MAX_REASON_LENGTH = 500


@dataclass(frozen=True)
class OperatorContext:
    """The declared operator, the environment the command runs in, and the reason given."""

    operator: str
    environment: Environment
    reason: str


class InvalidOperatorContextError(ValueError):
    """The operator or the reason does not have the form the audit log accepts."""


def operator_context(operator: str, environment: Environment, reason: str) -> OperatorContext:
    """Check the declared name and the reason, and return the context; raise otherwise."""
    cleaned_reason = reason.strip()
    if not OPERATOR_NAME.fullmatch(operator):
        message = "the operator is a handle: lowercase letters, digits, dots, dashes, underscores"
        raise InvalidOperatorContextError(message)
    if not MIN_REASON_LENGTH <= len(cleaned_reason) <= MAX_REASON_LENGTH:
        message = f"the reason is {MIN_REASON_LENGTH} to {MAX_REASON_LENGTH} characters"
        raise InvalidOperatorContextError(message)
    return OperatorContext(operator, environment, cleaned_reason)


def mask_email(address: str) -> str:
    """`alice@example.org` as `a***@example.org`: enough to tell two accounts apart, no more."""
    local, separator, domain = address.rpartition("@")
    if not separator or not local:
        return "***"
    return f"{local[0]}***@{domain}"
