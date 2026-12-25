"""A signed-in operator proves the second factor again (ADR-0116, rule 11; BKO-D47).

A sensitive request needs a proof less than five minutes old. The sign-in is the first one; this one
moves the instant of the session it is given in, and of no other.
"""

import datetime as dt
from typing import Final

FRESH_PROOF_LIFETIME: Final = dt.timedelta(minutes=5)


def proof_is_fresh(proved_at: dt.datetime, now: dt.datetime) -> bool:
    raise NotImplementedError
