"""An operation declared as a gap leaves the document with what only it used (ADR-0120, rule 6)."""

import copy
from typing import Any

import pytest

from repo_checks.openapi_operations import without_operations

type Document = dict[str, Any]


def ref(name: str) -> Document:
    return {"$ref": f"#/components/schemas/{name}"}


def answering(operation: str, schema: Document) -> Document:
    content = {"application/json": {"schema": schema}}
    return {"operationId": operation, "responses": {"200": {"content": content}}}


DOCUMENT: Document = {
    "openapi": "3.1.0",
    "paths": {
        "/items": {
            "parameters": [{"name": "page", "in": "query"}],
            "get": answering("items_list", ref("ItemPage")),
            "post": answering("items_create", ref("Item")),
        },
        "/shapes": {"get": answering("shapes_get", ref("Shape"))},
    },
    "components": {
        "schemas": {
            "ItemPage": {"properties": {"items": {"items": ref("Item")}, "next": ref("Cursor")}},
            "Cursor": {"type": "string"},
            "Item": {"properties": {"parent": ref("Item")}},
            "Shape": {
                "discriminator": {"mapping": {"round": "#/components/schemas/Circle"}},
            },
            "Circle": {"type": "object"},
            "Unused": {"type": "object"},
        }
    },
}


@pytest.mark.req("CTR-R36")
def test_an_operation_goes_with_the_components_only_it_used() -> None:
    left = without_operations(DOCUMENT, frozenset({"items_list"}))

    expected = copy.deepcopy(DOCUMENT)
    del expected["paths"]["/items"]["get"]
    del expected["components"]["schemas"]["ItemPage"]
    del expected["components"]["schemas"]["Cursor"]
    # `Item` serves another operation. `Unused` served none before: it is not the gap's.
    assert left == expected


@pytest.mark.req("CTR-R36")
def test_a_path_goes_with_its_last_operation() -> None:
    left: Any = without_operations(DOCUMENT, frozenset({"items_list", "items_create"}))

    assert list(left["paths"]) == ["/shapes"]
    assert set(left["components"]["schemas"]) == {"Shape", "Circle", "Unused"}


@pytest.mark.req("CTR-R36")
def test_an_operation_with_no_identifier_keeps_its_path() -> None:
    document = copy.deepcopy(DOCUMENT)
    document["paths"]["/shapes"]["post"] = {"responses": {"204": {}}}

    left: Any = without_operations(document, frozenset({"shapes_get"}))

    # It is an undeclared difference: it must still reach the comparison.
    assert left["paths"]["/shapes"] == {"post": {"responses": {"204": {}}}}


@pytest.mark.req("CTR-R36")
def test_a_component_named_by_a_discriminator_goes_too() -> None:
    left: Any = without_operations(DOCUMENT, frozenset({"shapes_get"}))

    assert {"Shape", "Circle"}.isdisjoint(left["components"]["schemas"])


@pytest.mark.req("CTR-R36")
def test_nothing_declared_leaves_the_document_as_it_is() -> None:
    before = copy.deepcopy(DOCUMENT)

    assert without_operations(DOCUMENT, frozenset()) == before
    assert without_operations(DOCUMENT, frozenset({"files_create"})) == before
    without_operations(DOCUMENT, frozenset({"items_list"}))
    assert before == DOCUMENT
