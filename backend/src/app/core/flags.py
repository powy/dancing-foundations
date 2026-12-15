"""Release flags: the one list of them, how they are read, and the route check (ADR-0089).

A flag hides unfinished work and nothing else. The list below is the only declaration; each
flag is off unless its default says otherwise, and `FLAG_<NAME>` overrides it for an environment.
The values are read once at start with the other settings (`load_settings`) and never again.

To add a flag, append a `FlagDefinition` to `FLAGS`, and mark every line that exists only for
it with `FLAG-CLEANUP(<name>): <what to remove and when>`, the definition included. A check in
CI (`repo_checks.flag_cleanup`) refuses a flag with no such comment, and a comment naming a flag
that is not declared.

The core never reads a flag: a route dependency (`require_flag`) answers 404 while a flag is
off, and the decision goes down to the code as an argument (ADR-0047).
"""

import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

NAME_FORMAT = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
_TRUE_VALUES = frozenset({"true", "1"})
_FALSE_VALUES = frozenset({"false", "0"})


@dataclass(frozen=True)
class FlagDefinition:
    """What a flag is: its name, why it exists, where its work is described, its default."""

    name: str
    description: str
    # A link to the feature's spec or to its ticket.
    reference: str
    default: bool = False
    # Whether the frontend reads it, through `GET /api/config` (ADR-0082).
    frontend: bool = False

    def __post_init__(self) -> None:
        if NAME_FORMAT.fullmatch(self.name) is None:
            message = f"flag name {self.name!r} must be snake_case: lower-case letters, digits, _"
            raise ValueError(message)
        if not self.description.strip() or not self.reference.strip():
            message = f"flag {self.name} needs a description and a link to its spec or ticket"
            raise ValueError(message)


# Append a definition here, never elsewhere.
# FLAG-CLEANUP(sign_up): remove this flag when the pages of sign-up, sign-in and the personal organization are built.
SIGN_UP = FlagDefinition(
    name="sign_up",
    description="Sign-up by email: its routes answer 404 until the pages and the personal organization exist",
    reference="docs/default-content.md#c02--account-and-authentication-flows",
)
FLAGS: tuple[FlagDefinition, ...] = (SIGN_UP,)


def variable_name(definition: FlagDefinition) -> str:
    return f"FLAG_{definition.name.upper()}"


def resolve_enabled_flags(
    definitions: Iterable[FlagDefinition],
    environ: Mapping[str, str],
    *,
    all_on: bool,
) -> frozenset[str]:
    """Return the names of the flags that are on.

    A flag's own variable decides first. Without one, `all_on` (the test configuration, which
    exercises the path being built, ADR-0089) turns it on, else its default applies. A variable
    that is neither true nor false (or 1 and 0) is refused, naming the variable and not its value.
    """
    enabled: set[str] = set()
    for definition in definitions:
        value = environ.get(variable_name(definition))
        if value is None:
            is_on = all_on or definition.default
        elif (word := value.strip().lower()) in _TRUE_VALUES:
            is_on = True
        elif word in _FALSE_VALUES:
            is_on = False
        else:
            message = f"{variable_name(definition)} must be true, false, 1 or 0"
            raise ValueError(message)
        if is_on:
            enabled.add(definition.name)
    return frozenset(enabled)


def flag_state(definitions: Iterable[FlagDefinition], enabled: frozenset[str]) -> dict[str, bool]:
    """Every declared flag with its value, in declaration order."""
    return {definition.name: definition.name in enabled for definition in definitions}


def log_flag_state(definitions: Iterable[FlagDefinition], enabled: frozenset[str]) -> None:
    """Write the flags' state to the start-up log (ADR-0050): who changed what is in the deployment."""
    state = flag_state(definitions, enabled)
    # Two lists of names, not a mapping: the redaction filter hides the value of a key whose
    # name looks sensitive, and a flag's name must not decide whether its state is logged.
    logger.info(
        "feature flags: %d declared",
        len(state),
        extra={
            "flags_on": [name for name, is_on in state.items() if is_on],
            "flags_off": [name for name, is_on in state.items() if not is_on],
        },
    )


def require_flag(definition: FlagDefinition) -> Callable[[Request], None]:
    """A route dependency answering 404 while the flag is off, as for a route that does not exist.

    The route stays in the OpenAPI schema, so the generated client does not depend on the
    configuration (ADR-0089, point 4).
    """

    def check(request: Request) -> None:
        enabled: frozenset[str] = request.app.state.settings.enabled_flags
        if definition.name not in enabled:
            raise HTTPException(status_code=404)

    return check
