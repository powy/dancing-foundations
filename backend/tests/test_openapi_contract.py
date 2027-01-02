"""The API document follows the contract's rules: its names (ADR-0120, rule 3) and the refusals its
routes declare (ADR-0083)."""

from collections.abc import Callable
from typing import Annotated, Any

import pytest
from fastapi import Body, FastAPI
from pydantic import BaseModel, computed_field

from app.backoffice import create_backoffice_app
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.openapi_names import component_problems, operation_id_problems, operation_identifier
from app.main import create_app

PROBLEM_TYPE = "application/problem+json"
# The one route documented with a JSON body that never decodes it as JSON to answer: it checks the
# signature of the raw bytes, and ignores a delivery it cannot read.
READS_RAW_BYTES = "webhooks_receive"
OIDC_OPERATIONS = {
    "auth_oidc_start_sign_in",
    "auth_oidc_start_reauthentication",
    "auth_oidc_start_link",
    "auth_oidc_callback",
    "auth_oidc_sign_up_complete",
}


def schema_of(settings: Settings) -> dict[str, Any]:
    return create_app(settings).openapi()


def operations_of(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every operation of the document, by its identifier."""
    return {
        operation["operationId"]: operation
        for path_item in document["paths"].values()
        for operation in path_item.values()
    }


def takes_json(operation: dict[str, Any]) -> bool:
    return "application/json" in operation.get("requestBody", {}).get("content", {})


def declared_codes(document: dict[str, Any], operation: dict[str, Any], status: str) -> set[str]:
    """The problem codes the operation declares under a status, read through its schemas."""
    response = operation["responses"].get(status)
    if response is None:
        return set()
    schema = response["content"][PROBLEM_TYPE]["schema"]
    references = [option["$ref"] for option in schema.get("oneOf", [schema])]
    components = document["components"]["schemas"]
    return {
        components[reference.rsplit("/", 1)[1]]["properties"]["code"]["const"]
        for reference in references
    }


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


@pytest.mark.parametrize("create", [create_app, create_backoffice_app])
def test_every_route_with_a_json_body_declares_the_refusals_of_an_unreadable_one(
    create: Callable[[Settings], FastAPI], test_settings: Settings
) -> None:
    document = create(test_settings).openapi()
    with_json = {
        name: operation
        for name, operation in operations_of(document).items()
        if takes_json(operation) and name != READS_RAW_BYTES
    }

    assert with_json
    missing = {
        name
        for name, operation in with_json.items()
        if not {"malformed_json", "bad_request"} <= declared_codes(document, operation, "400")
    }
    assert missing == set()


def test_a_new_route_with_a_json_body_declares_them_by_itself(test_settings: Settings) -> None:
    class Planted(BaseModel):
        name: str

    router = api_router()

    @router.post("/api/planted", operation_id="planted_create")
    async def create(body: Planted) -> None: ...

    application = create_app(test_settings)
    application.include_router(router)
    document = application.openapi()

    operation = operations_of(document)["planted_create"]
    assert declared_codes(document, operation, "400") == {"malformed_json", "bad_request"}


def test_a_route_that_names_another_json_media_type_declares_them_too(
    test_settings: Settings,
) -> None:
    class Planted(BaseModel):
        name: str

    router = api_router()

    @router.patch("/api/planted", operation_id="planted_update")
    async def update(
        body: Annotated[Planted, Body(media_type="application/merge-patch+json")],
    ) -> None: ...

    application = create_app(test_settings)
    application.include_router(router)
    document = application.openapi()

    operation = operations_of(document)["planted_update"]
    assert declared_codes(document, operation, "400") == {"malformed_json", "bad_request"}


@pytest.mark.parametrize("create", [create_app, create_backoffice_app])
def test_a_route_that_decodes_no_json_does_not_declare_malformed_json(
    create: Callable[[Settings], FastAPI], test_settings: Settings
) -> None:
    document = create(test_settings).openapi()

    declaring = {
        name
        for name, operation in operations_of(document).items()
        if (not takes_json(operation) or name == READS_RAW_BYTES)
        and "malformed_json" in declared_codes(document, operation, "400")
    }

    assert declaring == set()


def test_a_400_of_the_route_is_declared_beside_them(test_settings: Settings) -> None:
    document = schema_of(test_settings)
    operation = operations_of(document)["auth_sign_up_complete"]
    response = operation["responses"]["400"]

    assert declared_codes(document, operation, "400") == {
        "invalid_link",
        "malformed_json",
        "bad_request",
    }
    # The generated client tells them apart by their code, as it does for a route's own codes.
    discriminator = response["content"][PROBLEM_TYPE]["schema"]["discriminator"]
    assert discriminator["propertyName"] == "code"
    assert set(discriminator["mapping"]) == {"invalid_link", "malformed_json", "bad_request"}
    assert response["description"] == "Invalid link, Malformed JSON, Bad request"


def test_every_provider_route_declares_the_404_of_a_provider_not_configured(
    test_settings: Settings,
) -> None:
    document = schema_of(test_settings)
    operations = operations_of(document)

    assert {name for name in operations if name.startswith("auth_oidc_")} == OIDC_OPERATIONS
    for name in OIDC_OPERATIONS:
        assert declared_codes(document, operations[name], "404") == {"not_found"}, name
