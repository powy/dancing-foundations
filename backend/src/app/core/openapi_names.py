"""The names the API document gives to operations and components (ADR-0120, rule 3).

Client function and type names come from these names, so renaming one breaks every client:
they are set by hand, never derived from a Python name or a path. The rule is written in
`contract/README.md`: an operation identifier is `<resource>_<action>` in lowercase snake
case, each of the two parts made of letters (`items_list`, `auth_sign_in`).
"""

import re
from collections.abc import Mapping
from typing import Any

from fastapi.routing import APIRoute

OPERATION_ID_PATTERN = re.compile(r"^[a-z]+(_[a-z]+)+$")
# What FastAPI adds by itself: validation components that ADR-0083 replaces, and the suffixes
# it gives to a model used both as a request and as a response, `Body_<operation>` for a form or
# several body parameters, and a module-qualified name (`app__x__Model`) for two models of one name.
HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
GENERATOR_COMPONENTS = frozenset({"HTTPValidationError", "ValidationError"})
GENERATOR_SUFFIXES = ("-Input", "-Output")


def operation_identifier(route: APIRoute) -> str:
    """Refuse a route that names no operation: FastAPI calls this only when none was given.

    A route kept out of the document (the frontend's files) has no operation to name.
    """
    if not route.include_in_schema:
        return f"unlisted_{route.name}"
    raise ValueError(
        f"The route {sorted(route.methods or ())} {route.path} has no operation_id: "
        "give it one, `<resource>_<action>` (contract/README.md)."
    )


def operation_id_problems(document: Mapping[str, Any]) -> list[str]:
    """Name each operation whose identifier breaks the rule, or repeats another's."""
    seen: dict[str, str] = {}
    problems: list[str] = []
    for path, operations in document.get("paths", {}).items():
        for method, operation in operations.items():
            if method not in HTTP_METHODS:
                continue
            where = f"{method.upper()} {path}"
            identifier = operation.get("operationId", "")
            if not OPERATION_ID_PATTERN.fullmatch(identifier):
                problems.append(
                    f"{where}: operation identifier {identifier!r} is not <resource>_<action>"
                )
            elif identifier in seen:
                problems.append(
                    f"{where}: operation identifier {identifier!r} also names {seen[identifier]}"
                )
            seen[identifier] = where
    return problems


def component_problems(document: Mapping[str, Any]) -> list[str]:
    """Name each generator artifact among the document's schemas."""
    schemas = document.get("components", {}).get("schemas", {})
    return [
        f"component {name!r} is a generator artifact"
        for name in sorted(schemas)
        if name in GENERATOR_COMPONENTS
        or name.endswith(GENERATOR_SUFFIXES)
        or name.startswith("Body_")
        or "__" in name
    ]
