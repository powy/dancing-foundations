"""The authentication package (ADR-0046, ADR-0072).

This module is the package's public contract for the migrations (ADR-0011): where its series
is, under which label, and which tables it owns. An application reads these three values and
imports nothing else to run or to filter the package's migrations.
"""

# The label of the package's migration series: `alembic upgrade auth@head` applies it alone.
SERIES_LABEL = "auth"

# Where the series' revisions are, as an Alembic resource reference (`package:path`): the
# location is resolved from the installed package, never from a folder of a repository, so a
# project that installs the package gets its migrations (ADR-0011, ADR-0073). Written in an
# application's `alembic.ini` as one of its `version_locations`.
MIGRATIONS_LOCATION = "foundation_auth:migrations/versions"

# The tables the package owns, by name. An application's autogeneration leaves them out on both
# sides of its comparison (ADR-0011): they are in the database and in no model of the
# application, or in a model the application loads so that its foreign keys resolve. A revision
# that creates a table of the package adds its name here in the same change.
TABLE_NAMES: frozenset[str] = frozenset(
    {
        "accounts",
        "sign_in_methods",
        "credentials",
        "sessions",
        "auth_tokens",
        "auth_factors",
        "auth_events",
        "rate_limit_counters",
        "oidc_exchanges",
    }
)
