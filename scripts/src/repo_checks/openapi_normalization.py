"""The canonical form in which two OpenAPI 3.1 documents are compared (ADR-0120, rule 6; CTR-R6).

Two generators write the same API differently. What this module removes or rewrites is the whole
list of accepted differences; anything else is a difference of contract:

- a nullable field is `anyOf` with a null type, as in the committed file, never `type: [..., "null"]`;
- free text goes: titles, summaries, descriptions and examples;
- extensions go, except `x-operator-*`, which are contract (ADR-0190);
- keys are sorted.
"""

import json
from collections.abc import Mapping

type Json = Mapping[str, Json] | list[Json] | str | int | float | bool | None

FREE_TEXT_KEYS = frozenset({"title", "summary", "description", "example", "examples"})
EXTENSION_PREFIX = "x-"
CONTRACT_EXTENSION_PREFIX = "x-operator-"
# The keys whose value maps names the API chose to objects: there, `title` is a field and
# `x-request-id` a header, not a keyword. `parameters` is such a map in `components` only; in an
# operation it is a list.
MAPS_OF_NAMES = frozenset(
    {
        "$defs",
        "callbacks",
        "content",
        "dependentRequired",
        "dependentSchemas",
        "encoding",
        "headers",
        "links",
        "mapping",
        "parameters",
        "pathItems",
        "paths",
        "patternProperties",
        "properties",
        "requestBodies",
        "responses",
        "schemas",
        "scopes",
        "securitySchemes",
        "variables",
        "webhooks",
    }
)
# The keys whose value is data of the API, kept as written.
DATA_KEYS = frozenset({"const", "default", "enum"})
# What the reference writes beside `anyOf` in a nullable field, not inside its first branch.
KEYS_BESIDE_ANY_OF = frozenset({"default", "deprecated", "readOnly", "writeOnly"})


def normalized_text(document: Mapping[str, Json]) -> str:
    """Return the document in its canonical form, as the text the comparison reads."""
    return json.dumps(_normalized(document), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _normalized(node: Json) -> Json:
    """Return an object of the document, or a list of them, in the canonical form."""
    if isinstance(node, list):
        return [_normalized(entry) for entry in node]
    if not isinstance(node, Mapping):
        return node
    kept = {
        key: _normalized_value(key, value) for key, value in node.items() if not _is_dropped(key)
    }
    return _with_canonical_null(kept)


def _normalized_value(key: str, value: Json) -> Json:
    if key in DATA_KEYS or key.startswith(EXTENSION_PREFIX):
        return value
    if key in MAPS_OF_NAMES and isinstance(value, Mapping):
        return {name: _normalized(named) for name, named in value.items()}
    return _normalized(value)


def _is_dropped(key: str) -> bool:
    if key.startswith(EXTENSION_PREFIX):
        return not key.startswith(CONTRACT_EXTENSION_PREFIX)
    return key in FREE_TEXT_KEYS


def _with_canonical_null(schema: Mapping[str, Json]) -> Mapping[str, Json]:
    """Rewrite `type: [..., "null"]` as `anyOf` with a null type; leave any other object as it is."""
    types = schema.get("type")
    if not isinstance(types, list) or "null" not in types:
        return schema
    other_types = [name for name in types if name != "null"]
    if not other_types:
        return {**schema, "type": "null"}
    branch = {
        **{key: value for key, value in schema.items() if not _is_beside_any_of(key)},
        "type": other_types[0] if len(other_types) == 1 else other_types,
    }
    beside = {key: value for key, value in schema.items() if _is_beside_any_of(key)}
    allowed_values = schema.get("enum", [schema["const"]] if "const" in schema else [None])
    if not isinstance(allowed_values, list) or None not in allowed_values:
        # The listed values exclude null whatever the type says: the field is not nullable.
        return {**beside, **branch}
    if "enum" in branch:
        branch["enum"] = [value for value in allowed_values if value is not None]
    return {**beside, "anyOf": [branch, {"type": "null"}]}


def _is_beside_any_of(key: str) -> bool:
    return key in KEYS_BESIDE_ANY_OF or key.startswith(EXTENSION_PREFIX)
