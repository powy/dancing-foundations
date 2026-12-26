"""Two documents that say the same API in two spellings have one canonical form (CTR-R6)."""

import json
from collections.abc import Mapping
from typing import Any

import pytest

from repo_checks.openapi_normalization import Json, normalized_text


def normalized(document: Mapping[str, Json]) -> Any:
    return json.loads(normalized_text(document))


@pytest.mark.req("CTR-R6")
def test_the_two_spellings_of_a_nullable_field_become_the_committed_one() -> None:
    committed: dict[str, Json] = {
        "anyOf": [{"type": "string", "maxLength": 5}, {"type": "null"}],
        "default": None,
        "title": "Language",
    }
    other: dict[str, Json] = {"type": ["string", "null"], "maxLength": 5, "default": None}

    assert normalized_text(other) == normalized_text(committed)
    assert normalized(other) == {
        "anyOf": [{"maxLength": 5, "type": "string"}, {"type": "null"}],
        "default": None,
    }


@pytest.mark.req("CTR-R6")
def test_null_is_found_wherever_it_is_in_the_list_of_types() -> None:
    assert normalized({"type": ["null", "integer"]}) == normalized({"type": ["integer", "null"]})


@pytest.mark.req("CTR-R6")
def test_a_nullable_field_of_several_types_keeps_them_together() -> None:
    assert normalized({"type": ["string", "integer", "null"]}) == {
        "anyOf": [{"type": ["string", "integer"]}, {"type": "null"}]
    }


@pytest.mark.req("CTR-R6")
@pytest.mark.parametrize("schema", [{"type": "string"}, {"type": ["string", "integer"]}])
def test_a_field_that_is_not_nullable_is_left_alone(schema: dict[str, Json]) -> None:
    assert normalized(schema) == schema


@pytest.mark.req("CTR-R6")
def test_a_nullable_enumeration_names_null_in_its_type_only() -> None:
    assert normalized({"type": ["string", "null"], "enum": ["light", "dark", None]}) == {
        "anyOf": [{"enum": ["light", "dark"], "type": "string"}, {"type": "null"}]
    }


@pytest.mark.req("CTR-R6")
@pytest.mark.parametrize("values", [{"enum": ["light", "dark"]}, {"const": "light"}])
def test_listed_values_without_null_do_not_become_nullable(values: dict[str, Json]) -> None:
    # The type allows null, the listed values refuse it: rewriting it as nullable would hide a
    # difference between the two documents.
    assert normalized({"type": ["string", "null"], **values}) == {"type": "string", **values}


@pytest.mark.req("CTR-R6")
def test_a_nullable_field_is_rewritten_at_any_depth() -> None:
    document: dict[str, Json] = {
        "components": {
            "schemas": {
                "Page": {
                    "type": "object",
                    "properties": {
                        "items": {"type": "array", "items": {"type": ["string", "null"]}}
                    },
                }
            }
        }
    }

    page = normalized(document)["components"]["schemas"]["Page"]

    assert page["properties"]["items"]["items"] == {"anyOf": [{"type": "string"}, {"type": "null"}]}


@pytest.mark.req("CTR-R6")
def test_free_text_is_removed() -> None:
    document: dict[str, Json] = {
        "info": {"title": "Application API", "description": "Text.", "version": "0.1.0"},
        "paths": {
            "/api/config": {
                "get": {
                    "summary": "Read the configuration",
                    "description": "Text.",
                    "operationId": "config_get",
                    "parameters": [{"name": "page", "in": "query", "example": 1, "examples": {}}],
                    "responses": {"200": {"description": "Successful Response"}},
                }
            }
        },
    }

    assert normalized(document) == {
        "info": {"version": "0.1.0"},
        "paths": {
            "/api/config": {
                "get": {
                    "operationId": "config_get",
                    "parameters": [{"in": "query", "name": "page"}],
                    "responses": {"200": {}},
                }
            }
        },
    }


@pytest.mark.req("CTR-R6")
def test_a_field_or_a_header_named_like_free_text_or_an_extension_is_kept() -> None:
    # Items have a title and a description, and a response can declare `x-request-id`.
    document: dict[str, Json] = {
        "schemas": {
            "title": {"type": "string"},
            "Item": {
                "title": "Item",
                "properties": {
                    "title": {"type": "string", "title": "Title"},
                    "description": {"type": ["string", "null"]},
                    "example": {"type": "string"},
                    "x-note": {"type": "string"},
                    "type": {"type": "string"},
                    "properties": {"type": "string", "title": "Properties"},
                },
            },
        },
        "responses": {"200": {"headers": {"x-request-id": {"schema": {"type": "string"}}}}},
    }

    result = normalized(document)

    assert set(result["schemas"]) == {"title", "Item"}
    assert result["schemas"]["Item"] == {
        "properties": {
            "title": {"type": "string"},
            "description": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "example": {"type": "string"},
            "x-note": {"type": "string"},
            "type": {"type": "string"},
            "properties": {"type": "string"},
        }
    }
    assert result["responses"]["200"]["headers"] == {"x-request-id": {"schema": {"type": "string"}}}


@pytest.mark.req("CTR-R6")
def test_values_of_the_api_are_kept_as_written() -> None:
    schema: dict[str, Json] = {
        "default": {"title": "Untitled", "x-note": 1, "type": ["string", "null"]},
        "enum": ["title", "description"],
    }

    assert normalized(schema) == schema


@pytest.mark.req("CTR-R6")
def test_only_the_extensions_of_the_operator_api_are_kept() -> None:
    operation: dict[str, Json] = {
        "operationId": "accounts_block",
        "x-codegen": {"name": "block"},
        "x-operator-capability": "accounts.block",
        "x-operator-operation": {"title": "Block", "reason": True},
    }

    assert normalized(operation) == {
        "operationId": "accounts_block",
        "x-operator-capability": "accounts.block",
        "x-operator-operation": {"title": "Block", "reason": True},
    }


@pytest.mark.req("CTR-R6")
def test_the_order_of_the_keys_does_not_matter_and_the_order_of_a_list_does() -> None:
    assert normalized_text({"b": 1, "a": 2}) == normalized_text({"a": 2, "b": 1})
    assert normalized_text({"enum": ["a", "b"]}) != normalized_text({"enum": ["b", "a"]})


@pytest.mark.req("CTR-R6")
def test_a_normalized_document_is_already_in_its_canonical_form() -> None:
    document: dict[str, Json] = {"type": ["string", "null"], "title": "Name", "default": None}

    once = normalized_text(document)

    assert normalized_text(json.loads(once)) == once


@pytest.mark.req("CTR-R6")
def test_the_order_of_required_fields_and_of_parameters_does_not_matter() -> None:
    page: dict[str, Json] = {"in": "query", "name": "page", "required": True}
    item: dict[str, Json] = {"in": "path", "name": "item_id", "required": True}
    shared: dict[str, Json] = {"$ref": "#/components/parameters/Language"}

    assert normalized({"required": ["title", "id"]}) == {"required": ["id", "title"]}
    assert normalized({"parameters": [page, shared, item]}) == {"parameters": [shared, item, page]}


@pytest.mark.req("CTR-R6")
@pytest.mark.parametrize(
    "constraint",
    [
        {"$ref": "#/components/schemas/Name"},
        {"$dynamicRef": "#name"},
        {"allOf": [{"type": "string"}]},
        {"anyOf": [{"type": "string"}]},
        {"oneOf": [{"type": "string"}]},
        {"not": {"type": "null"}},
        {"if": {"type": "null"}, "then": False},
    ],
)
def test_a_constraint_that_applies_to_null_too_keeps_the_schema_as_written(
    constraint: dict[str, Json],
) -> None:
    # Moved beside the other type, it would no longer refuse null.
    schema: dict[str, Json] = {"type": ["string", "null"], **constraint}

    assert normalized(schema) == schema


@pytest.mark.req("CTR-R6")
def test_the_names_of_security_schemes_are_kept() -> None:
    # Without its name, a requirement is `{}`: anonymous access.
    operation: dict[str, Json] = {"security": [{"x-session": []}, {"title": ["read"]}]}
    fields: dict[str, Json] = {"properties": {"security": {"type": "string", "title": "Security"}}}

    assert normalized(operation) == operation
    assert normalized(fields) == {"properties": {"security": {"type": "string"}}}
