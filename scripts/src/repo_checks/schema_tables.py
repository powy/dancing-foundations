"""A normalized schema without some of its tables (ADR-0121, rule 6; ADR-0125, rule 3; CTR-R36).

A table a backend declares as a gap is left out of both schemas before they are compared, with
what cannot exist without it: its constraints, indexes, triggers and rights, a foreign key of
another table that refers to it, a sequence it owns, a function that reads or writes it, and a function that only its
triggers run. Every other statement is still compared.
"""

import re

# In a normalized schema a blank line comes before each statement; a function's body has some too.
STATEMENT_START = re.compile(r"\n\n(?=(?:ALTER|COMMENT|CREATE|GRANT|REVOKE) )")
CREATED_TABLE = re.compile(r'^CREATE TABLE public\."?(\w+)', re.MULTILINE)
NAME_IN_PUBLIC = re.compile(r'\bpublic\."?(\w+)')
OWNED_SEQUENCE = re.compile(r'ALTER SEQUENCE public\."?(\w+)"? OWNED BY')
SEQUENCE_OR_ITS_RIGHTS = re.compile(
    r'(?:CREATE SEQUENCE|(?:GRANT|REVOKE) .*? ON SEQUENCE) public\."?(\w+)'
)
# A function is known by its name and arguments: two may share a name.
CREATED_FUNCTION = re.compile(r'CREATE FUNCTION public\."?(\w+)"?\(([^)]*)\)')
RIGHTS_ON_FUNCTION = re.compile(r'(?:GRANT|REVOKE) .*? ON FUNCTION public\."?(\w+)"?\(([^)]*)\)')
FUNCTION_OF_TRIGGER = re.compile(
    r'CREATE (?:CONSTRAINT )?TRIGGER .* EXECUTE FUNCTION public\."?(\w+)'
)

type Function = tuple[str, str]


def table_names(schema: str) -> frozenset[str]:
    """Return the tables a normalized schema creates."""
    return frozenset(CREATED_TABLE.findall(schema))


def without_tables(schema: str, tables: frozenset[str]) -> str:
    """Return the normalized schema without these tables and what cannot exist without them."""
    statements = STATEMENT_START.split(schema.removesuffix("\n"))
    left_out = [statement for statement in statements if _needs_a_table_of(statement, tables)]
    kept = [statement for statement in statements if not _needs_a_table_of(statement, tables)]
    functions = _created_functions(left_out) | (_run_by_triggers(left_out) - _run_by_triggers(kept))
    sequences = {match[1] for text in left_out if (match := OWNED_SEQUENCE.match(text))}
    still_there = [
        text
        for text in kept
        if _function_of(text) not in functions and _sequence_of(text) not in sequences
    ]
    return "\n\n".join(still_there) + "\n"


def _needs_a_table_of(statement: str, tables: frozenset[str]) -> bool:
    created_table = CREATED_TABLE.match(statement)
    if created_table:
        # Another table that names a declared one is still a table of the contract.
        return created_table[1] in tables
    return not tables.isdisjoint(NAME_IN_PUBLIC.findall(statement))


def _created_functions(statements: list[str]) -> set[Function]:
    return {(match[1], match[2]) for text in statements if (match := CREATED_FUNCTION.match(text))}


def _run_by_triggers(statements: list[str]) -> set[Function]:
    # A trigger's function takes no declared argument.
    return {(match[1], "") for text in statements if (match := FUNCTION_OF_TRIGGER.match(text))}


def _function_of(statement: str) -> Function | None:
    """Return the function a statement creates or gives rights on."""
    match = CREATED_FUNCTION.match(statement) or RIGHTS_ON_FUNCTION.match(statement)
    return (match[1], match[2]) if match else None


def _sequence_of(statement: str) -> str | None:
    """Return the sequence a statement creates or gives rights on."""
    match = SEQUENCE_OR_ITS_RIGHTS.match(statement)
    return match[1] if match else None
