"""The names in the API document follow the contract's rules (ADR-0120, rule 3)."""

from typing import Any

import pytest
from fastapi import FastAPI
from pydantic import BaseModel, computed_field

from app.core.config import Settings
from app.core.openapi_names import component_problems, operation_id_problems, operation_identifier
from app.main import create_app


def schema_of(settings: Settings) -> dict[str, Any]:
    return create_app(settings).openapi()


@pytest.mark.req("CTR-R4")
def test_every_operation_identifier_follows_the_rule(test_settings: Settings) -> None:
    assert operation_id_problems(schema_of(test_settings)) == []


@pytest.mark.req("CTR-R4")
def test_a_misnamed_or_repeated_identifier_is_named() -> None:
    document = {
        "paths": {
            "/a": {"get": {"operationId": "getA"}},
            "/b": {"get": {"operationId": "get_b_get_1"}},
            "/c": {"get": {"operationId": "items_list"}},
            "/d": {"post": {"operationId": "items_list"}},
        }
    }

    problems = operation_id_problems(document)

    assert len(problems) == 3
    assert "GET /a" in problems[0]
    assert "GET /b" in problems[1]
    assert "also names GET /c" in problems[2]


@pytest.mark.req("CTR-R4")
def test_a_route_with_no_operation_id_fails_the_document() -> None:
    application = FastAPI(generate_unique_id_function=operation_identifier)

    with pytest.raises(ValueError, match="no operation_id"):

        @application.get("/planted")
        async def planted() -> dict[str, str]:
            return {}


@pytest.mark.req("CTR-R5")
def test_every_component_has_a_contract_name(test_settings: Settings) -> None:
    assert component_problems(schema_of(test_settings)) == []


@pytest.mark.req("CTR-R5")
def test_the_default_validation_components_and_suffixes_are_named() -> None:
    suffixed: dict[str, Any] = {
        "components": {
            "schemas": {
                "Item-Input": {},
                "Item-Output": {},
                "Body_items_create": {},
                "app__x__Item": {},
                "Item": {},
            }
        }
    }

    assert component_problems(suffixed) == [
        "component 'Body_items_create' is a generator artifact",
        "component 'Item-Input' is a generator artifact",
        "component 'Item-Output' is a generator artifact",
        "component 'app__x__Item' is a generator artifact",
    ]

    class Planted(BaseModel):
        name: str = "x"

        @computed_field  # type: ignore[prop-decorator]
        @property
        def shout(self) -> str:
            return self.name.upper()

    application = FastAPI(generate_unique_id_function=operation_identifier)

    @application.post("/planted", operation_id="planted_create")
    async def create(body: Planted) -> Planted:
        return body

    @application.get("/validated", operation_id="planted_get")
    async def get(limit: int) -> dict[str, int]:
        return {"limit": limit}

    document = application.openapi()

    assert component_problems(document) == [
        "component 'HTTPValidationError' is a generator artifact",
        "component 'Planted-Input' is a generator artifact",
        "component 'Planted-Output' is a generator artifact",
        "component 'ValidationError' is a generator artifact",
    ]


@pytest.mark.req("CTR-R4")
def test_a_route_kept_out_of_the_document_needs_no_identifier() -> None:
    application = FastAPI(generate_unique_id_function=operation_identifier)

    @application.get("/files/{name}", include_in_schema=False)
    async def serve(name: str) -> str:
        return name

    assert application.openapi()["paths"] == {}
