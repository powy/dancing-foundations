"""An API document without some of its operations (ADR-0120, rule 6; CTR-R36).

An operation a backend declares as a gap is left out of both documents before they are compared.
What only that operation used goes with it, as a backend that has not built it has no schema for
it either (ADR-0155, rule 11). A security scheme is the exception: `security` names it without a
reference, so it stays. The contract has none.
"""

from collections.abc import Iterator, Mapping

from repo_checks.openapi_normalization import Json

COMPONENT_REFERENCE = "#/components/"
# What a path item may hold beside `parameters` and the like (OpenAPI 3.1).
HTTP_METHODS = frozenset({"delete", "get", "head", "options", "patch", "post", "put", "trace"})


def operation_identifiers(document: Mapping[str, Json]) -> frozenset[str]:
    """Return the identifier of every operation of the document."""
    paths = document.get("paths")
    path_items = paths.values() if isinstance(paths, Mapping) else ()
    return frozenset(
        str(operation["operationId"])
        for item in path_items
        if isinstance(item, Mapping)
        for method, operation in item.items()
        if method in HTTP_METHODS and isinstance(operation, Mapping) and "operationId" in operation
    )


def without_operations(
    document: Mapping[str, Json], operations: frozenset[str]
) -> Mapping[str, Json]:
    """Return the document without these operations, named by identifier.

    A path goes with its last operation. A component goes when one of these operations used it and
    nothing left does; one that nothing used before is not the gap's, and stays to be compared.
    """
    paths = document.get("paths")
    if not isinstance(paths, Mapping):
        return document
    kept_paths = {path: _without(item, operations) for path, item in paths.items()}
    shortened = {
        **document,
        "paths": {
            path: item
            for path, item in kept_paths.items()
            if item == paths[path] or _has_operation(item)
        },
    }
    orphans = _used_components(document) - _used_components(shortened)
    components = document.get("components")
    if not orphans or not isinstance(components, Mapping):
        return shortened
    return {
        **shortened,
        "components": {
            kind: _without_orphans(kind, named, orphans) for kind, named in components.items()
        },
    }


def _without(path_item: Json, operations: frozenset[str]) -> Json:
    if not isinstance(path_item, Mapping):
        return path_item
    return {
        key: value
        for key, value in path_item.items()
        if not (isinstance(value, Mapping) and value.get("operationId") in operations)
    }


def _has_operation(path_item: Json) -> bool:
    # By method and not by identifier: an operation with no identifier must reach the comparison.
    return isinstance(path_item, Mapping) and not HTTP_METHODS.isdisjoint(path_item)


def _without_orphans(kind: str, named: Json, orphans: frozenset[str]) -> Json:
    if not isinstance(named, Mapping):
        return named
    return {
        name: component
        for name, component in named.items()
        if f"{COMPONENT_REFERENCE}{kind}/{name}" not in orphans
    }


def _used_components(document: Mapping[str, Json]) -> frozenset[str]:
    """Return the references of the components used outside `components`, directly or not."""
    components = document.get("components")
    outside = {key: value for key, value in document.items() if key != "components"}
    found: set[str] = set()
    to_follow = list(_references(outside))
    while to_follow:
        reference = to_follow.pop()
        if reference not in found:
            found.add(reference)
            to_follow += _references(_component(components, reference))
    return frozenset(found)


def _component(components: Json, reference: str) -> Json:
    kind, _, name = reference.removeprefix(COMPONENT_REFERENCE).partition("/")
    named = components.get(kind) if isinstance(components, Mapping) else None
    return named.get(name) if isinstance(named, Mapping) else None


def _references(node: Json) -> Iterator[str]:
    """Every text that points to a component: a `$ref`, or a value of a discriminator's mapping."""
    if isinstance(node, str) and node.startswith(COMPONENT_REFERENCE):
        yield node
    elif isinstance(node, Mapping):
        for value in node.values():
            yield from _references(value)
    elif isinstance(node, list):
        for value in node:
            yield from _references(value)
