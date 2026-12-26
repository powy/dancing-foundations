"""The session of a request, and the dependency that asks for a recent proof of identity.

A route that makes a sensitive change (the email, the sign-in methods, a data export, the deletion
of the account: ADR-0070) declares `dependencies=[Depends(require_recent_authentication)]`, or
takes its result as an argument when it needs the account. It answers `401` with the code
`unauthenticated` when the request has no usable session and `403` with the code
`reauthentication_required` when the session's last proof of identity is older than
`APP_REAUTHENTICATION_MAX_AGE_SECONDS`. The page then asks for the password (or
the account's other proof) and retries.

The dependency lives in `core/current_session.py`, so the organizations' sensitive routes use it
without importing the accounts (ADR-0003); this module exports it for the accounts' routes.
"""

from app.core.current_session import NO_STORE, require_recent_authentication, require_session

__all__ = ["NO_STORE", "require_recent_authentication", "require_session"]
