"""The canonical form in which two OpenAPI 3.1 documents are compared (ADR-0120, rule 6; CTR-R6).

Two generators write the same API differently. What this module removes or rewrites is the whole
list of accepted differences; anything else is a difference of contract:

- a nullable field is `anyOf` with a null type, as in the committed file, never `type: [..., "null"]`;
- free text goes: titles, summaries, descriptions and examples;
- extensions go, except `x-operator-*`, which are contract (ADR-0190);
- keys are sorted, and so are the two lists whose order says nothing: the `required` fields of a
  schema and the `parameters` of an operation (CTR-D27).

A nullable field with a constraint that applies to null too (`not`, `allOf`...) is left as written:
rewriting it could change what it accepts.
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
# The keys whose value is data of the API, kept as written; `security` holds names and scopes only.
DATA_KEYS = frozenset({"const", "default", "enum", "security"})
ORDER_FREE_LISTS = frozenset({"parameters", "required"})
# What the reference writes beside `anyOf` in a nullable field, not inside its first branch.
KEYS_BESIDE_ANY_OF = frozenset({"default", "deprecated", "readOnly", "writeOnly"})
# Unlike `maxLength` or `items`, these also apply when the value is null.
KEYS_THAT_CONSTRAIN_NULL = frozenset(
    {"$dynamicRef", "$ref", "allOf", "anyOf", "if", "not", "oneOf"}
)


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
    normalized_value = _normalized(value)
    # `required` is a boolean on a parameter.
    if key in ORDER_FREE_LISTS and isinstance(normalized_value, list):
        return sorted(normalized_value, key=_place_in_list)
    return normalized_value


def _place_in_list(entry: Json) -> tuple[str, str, str]:
    """Order parameters by place, name and reference, and the names of fields by themselves."""
    if isinstance(entry, Mapping):
        return (str(entry.get("in", "")), str(entry.get("name", "")), str(entry.get("$ref", "")))
    return ("", str(entry), "")


def _is_dropped(key: str) -> bool:
    if key.startswith(EXTENSION_PREFIX):
        return not key.startswith(CONTRACT_EXTENSION_PREFIX)
    return key in FREE_TEXT_KEYS


def _with_canonical_null(schema: Mapping[str, Json]) -> Mapping[str, Json]:
    """Rewrite `type: [..., "null"]` as `anyOf` with a null type; leave any other object as it is."""
    types = schema.get("type")
    if not isinstance(types, list) or "null" not in types:
        return schema
    if not KEYS_THAT_CONSTRAIN_NULL.isdisjoint(schema):
        return schema
    other_types = [name for name in types if name != "null"]
    if not other_types:
        return {**schema, "type": "null"}
    beside = {key: value for key, value in schema.items() if _is_beside_any_of(key)}
    branch = {
        **{key: value for key, value in schema.items() if key not in beside},
        "type": other_types[0] if len(other_types) == 1 else other_types,
    }
    if not _listed_values_allow_null(schema):
        return {**beside, **branch}
    listed_values = branch.get("enum")
    if isinstance(listed_values, list):
        branch["enum"] = [value for value in listed_values if value is not None]
    return {**beside, "anyOf": [branch, {"type": "null"}]}


def _listed_values_allow_null(schema: Mapping[str, Json]) -> bool:
    """Say whether `enum` or `const`, when there is one, accepts null as the type does."""
    if "enum" in schema:
        listed_values = schema["enum"]
        return isinstance(listed_values, list) and None in listed_values
    return "const" not in schema or schema["const"] is None


def _is_beside_any_of(key: str) -> bool:
    return key in KEYS_BESIDE_ANY_OF or key.startswith(EXTENSION_PREFIX)
