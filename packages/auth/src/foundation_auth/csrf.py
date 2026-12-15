"""The CSRF contract of ADR-0018: an Origin check and a mandatory custom header.

A request that can change state (any method but GET, HEAD and OPTIONS) must come from the
application's own origin and carry the custom header. A browser adds the `Origin` header to such
a request and a page of another site cannot set a custom header without a preflight, which the
API never allows: the two together stop a cross-site request. Sign-in and sign-out are checked
like the rest. Bearer requests are exempt once they exist: a browser never attaches those by
itself; until then every request is checked.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

# The custom header and the value it must carry. Only its presence with this value matters.
CSRF_HEADER: Final = "x-csrf-protection"
CSRF_HEADER_VALUE: Final = "1"
SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True)
class CsrfAccepted:
    pass


@dataclass(frozen=True)
class CsrfRefused:
    """Refused. The reason is for the logs: the response never says which check failed."""

    reason: str


CsrfDecision = CsrfAccepted | CsrfRefused


def request_origin(scheme: str, host: str | None) -> str | None:
    """The origin a request was made to, as a browser writes it in `Origin`."""
    return None if not host else f"{scheme}://{host}"


def check_csrf(method: str, headers: Mapping[str, str], own_origin: str | None) -> CsrfDecision:
    """Decide on one request; `headers` are in lower case, `own_origin` is where it arrived."""
    if method.upper() in SAFE_METHODS:
        return CsrfAccepted()
    origin = headers.get("origin")
    if origin is None:
        return CsrfRefused("no Origin header")
    if own_origin is None or origin != own_origin:
        return CsrfRefused("Origin is not this application's")
    if headers.get(CSRF_HEADER) != CSRF_HEADER_VALUE:
        return CsrfRefused("custom header missing")
    return CsrfAccepted()
