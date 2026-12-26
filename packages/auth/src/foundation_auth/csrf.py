"""The CSRF contract of ADR-0018: an Origin check and a mandatory custom header.

A request that can change state (any method but GET, HEAD and OPTIONS) must come from the
application's own origin and carry the custom header. A browser adds the `Origin` header to such
a request and a page of another site cannot set a custom header without a preflight, which the
API never allows: the two together stop a cross-site request. Sign-in and sign-out are checked
like the rest.

A request with neither an `Origin` nor a cookie does not come from a page: it is a client that is
not a browser, such as the mobile application (ADR-0107). It needs the custom header alone.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

# The custom header and the value it must carry. Only its presence with this value matters.
CSRF_HEADER: Final = "x-csrf-protection"
CSRF_HEADER_VALUE: Final = "1"
SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
DEFAULT_PORTS: Final = {"http": 80, "https": 443}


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
    if not host:
        return None
    # A browser writes the scheme and host in lower case and leaves out the scheme's default port.
    lowered_scheme, lowered_host = scheme.lower(), host.lower()
    default_port = DEFAULT_PORTS.get(lowered_scheme)
    if default_port is not None:
        lowered_host = lowered_host.removesuffix(f":{default_port}")
    return f"{lowered_scheme}://{lowered_host}"


def check_csrf(
    method: str,
    headers: Mapping[str, str],
    own_origin: str | None,
    *,
    carries_cookie: bool = True,
) -> CsrfDecision:
    """Decide on one request; `headers` are in lower case, `own_origin` is where it arrived.

    `carries_cookie` says whether the request has a `Cookie` header, whatever it holds. A caller
    that does not say gets the stricter answer: no `Origin` is refused.
    """
    if method.upper() in SAFE_METHODS:
        return CsrfAccepted()
    origin = headers.get("origin")
    if origin is None and carries_cookie:
        return CsrfRefused("a cookie and no Origin header")
    if origin is not None and origin != own_origin:
        return CsrfRefused("Origin is not this application's")
    if headers.get(CSRF_HEADER) != CSRF_HEADER_VALUE:
        return CsrfRefused("custom header missing")
    return CsrfAccepted()
