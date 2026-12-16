"""The naming convention of constraints and indexes, as rules a name is checked against (CTR-R16).

`app.core.database.NAMING_CONVENTION` is what SQLAlchemy applies; this module is the same
convention written the other way round, so a name made by hand in a migration, or by a tool, can
be refused when it does not follow it. `docs/conventions.md` states it in words.
"""

from dataclasses import dataclass

# PostgreSQL cuts an identifier here without a word; a cut name is no longer the convention's.
MAX_NAME_LENGTH = 63


@dataclass(frozen=True)
class NamedObject:
    """A constraint or an index of the migrated database, as the catalogs describe it."""

    kind: str  # "primary key", "unique", "foreign key", "check", "index", "unique index"
    name: str
    table: str
    columns: tuple[str, ...]
    referred_table: str | None = None
    # An index on an expression or with a condition has no column list the name could follow.
    on_plain_columns: bool = True


def joined(columns: tuple[str, ...]) -> str:
    return "_".join(columns)


def expected_name(named: NamedObject) -> str | None:
    """The one name the convention gives, or None where the author chooses the end of the name."""
    match named.kind:
        case "primary key":
            return f"pk_{named.table}"
        case "unique":
            return f"uq_{named.table}_{joined(named.columns)}"
        case "foreign key":
            return f"fk_{named.table}_{joined(named.columns)}_{named.referred_table}"
        case "index" | "unique index" if named.on_plain_columns:
            prefix = "uq" if named.kind == "unique index" else "ix"
            return f"{prefix}_{named.table}_{joined(named.columns)}"
        case _:
            return None


def required_prefix(named: NamedObject) -> str:
    """What every name of this kind starts with, also where the author chooses the rest."""
    match named.kind:
        case "check":
            return f"ck_{named.table}_"
        case "unique index":
            return f"uq_{named.table}_"
        case _:
            return f"ix_{named.table}_"


def violations(objects: list[NamedObject]) -> list[str]:
    """Say, for each object whose name does not follow the convention, what it should be."""
    problems = []
    for named in objects:
        expected = expected_name(named)
        prefix = required_prefix(named)
        if len(named.name) > MAX_NAME_LENGTH:
            problems.append(f"{named.name}: longer than {MAX_NAME_LENGTH} characters")
        elif expected is not None and named.name != expected:
            problems.append(f"{named.name}: a {named.kind} of {named.table} is named {expected}")
        elif expected is None and not (
            named.name.startswith(prefix) and len(named.name) > len(prefix)
        ):
            problems.append(f"{named.name}: a {named.kind} of {named.table} starts with {prefix}")
    return problems
