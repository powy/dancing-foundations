"""The headers a request that can change state carries to pass the CSRF check (ADR-0018).

The test client's address is `http://testserver`: a client built with these headers sends them on
every request, so a test about something else is not stopped by the check.
"""

from foundation_auth.csrf import CSRF_HEADER

CSRF_PROOF = {"Origin": "http://testserver", CSRF_HEADER: "1"}
