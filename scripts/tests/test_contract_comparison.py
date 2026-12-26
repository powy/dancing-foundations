"""A backend's API document is the committed one, or the gate says what differs (ADR-0120, rule 6).

No second backend exists yet: the documents of these tests play its part. The real client
generator and the real `oasdiff` run on them.
"""

import copy
import json
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from repo_checks import contract_comparison
from repo_checks.contract_comparison import (
    Comparison,
    comparison_problems,
    comparisons_for,
    oasdiff_report,
)
from repo_checks.openapi_normalization import normalized_text

type Document = dict[str, Any]

TODAY = date(2027, 3, 1)

THEMES: Document = {"type": "string", "enum": ["light", "dark"]}
COMMITTED: Document = {
    "openapi": "3.1.0",
    "info": {"title": "Application API", "version": "0.1.0"},
    "paths": {
        "/api/items/{item_id}": {
            "get": {
                "operationId": "items_get",
                "x-operator-capability": "items.read",
                "parameters": [
                    {
                        "name": "item_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "format": "uuid"},
                    }
                ],
                "responses": {
                    "200": {
                        "description": "The item",
                        "headers": {"ETag": {"schema": {"type": "string"}}},
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ItemResponse"}
                            }
                        },
                    }
                },
            }
        }
    },
    "components": {
        "schemas": {
            "ItemResponse": {
                "type": "object",
                "required": ["title", "theme"],
                "properties": {
                    "title": {"type": "string", "maxLength": 200},
                    "theme": THEMES,
                },
            }
        }
    },
}


def write_document(path: Path, document: Document) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


@pytest.fixture
def compare(repository_root: Path, tmp_path: Path) -> Callable[[Document, Document], list[str]]:
    """Return what runs the whole gate on two documents, with the repository's own tools."""

    def run(committed: Document, generated: Document) -> list[str]:
        return comparison_problems(
            repository_root,
            Comparison(
                committed=write_document(tmp_path / "committed.json", committed),
                generated=write_document(tmp_path / "generated.json", generated),
            ),
        )

    return run


def get_operation(document: Document) -> Document:
    operation: Document = document["paths"]["/api/items/{item_id}"]["get"]
    return operation


def item_schema(document: Document) -> Document:
    schema: Document = document["components"]["schemas"]["ItemResponse"]
    return schema


def as_another_generator_writes_it(node: Any) -> Any:
    """Return the same API with the other nullable spelling, other texts, keys in reverse order."""
    if isinstance(node, list):
        return [as_another_generator_writes_it(entry) for entry in node]
    if not isinstance(node, dict):
        return node
    respelled = {
        key: "Another text" if _is_free_text(key, value) else as_another_generator_writes_it(value)
        for key, value in reversed(node.items())
    }
    match respelled.get("anyOf"):
        case [{"type": str(only_type)} as branch, {"type": "null"}]:
            del respelled["anyOf"]
            nullable = {**respelled, **branch, "type": [only_type, "null"]}
            return nullable | ({"enum": [*branch["enum"], None]} if "enum" in branch else {})
    return respelled


def _is_free_text(key: str, value: object) -> bool:
    return key in {"title", "summary", "description"} and isinstance(value, str)


@pytest.mark.req("CTR-R35")
def test_the_committed_document_written_by_another_generator_passes(
    compare: Callable[[Document, Document], list[str]], repository_root: Path
) -> None:
    committed = json.loads((repository_root / "contract/openapi.json").read_text(encoding="utf-8"))
    generated = as_another_generator_writes_it(committed)
    assert '["string", "null"]' in json.dumps(generated)

    assert compare(committed, generated) == []


def _reorder_enumeration(document: Document) -> None:
    item_schema(document)["properties"]["theme"]["enum"].reverse()


def _inline_component(document: Document) -> None:
    get_operation(document)["responses"]["200"]["content"]["application/json"]["schema"] = (
        item_schema(document)
    )


@pytest.mark.req("CTR-R35")
@pytest.mark.parametrize(
    ("plant", "shown_line"),
    [(_reorder_enumeration, r'"light"'), (_inline_component, r'"\$ref"')],
)
def test_a_difference_the_client_alone_shows_fails(
    compare: Callable[[Document, Document], list[str]],
    plant: Callable[[Document], None],
    shown_line: str,
) -> None:
    # `oasdiff` reads an enumeration as a set, and a schema written in place as the component it
    # copies; the generated types keep the order of the first and the name of the second.
    generated = copy.deepcopy(COMMITTED)
    plant(generated)

    problems = compare(COMMITTED, generated)

    assert any("the generated client differs: changed: types.gen.ts" in line for line in problems)
    assert not any("oasdiff" in line for line in problems)
    # The two temporary clients are gone: the message shows where the documents differ.
    assert re.search(rf"^[-+]\s*{shown_line}", "\n".join(problems), re.MULTILINE)


@pytest.mark.req("CTR-R35")
def test_a_difference_oasdiff_alone_shows_fails(
    compare: Callable[[Document, Document], list[str]],
) -> None:
    generated = copy.deepcopy(COMMITTED)
    del get_operation(generated)["responses"]["200"]["headers"]

    problems = compare(COMMITTED, generated)

    assert any("oasdiff" in line and "ETag" in line for line in problems)
    assert not any("the generated client differs" in line for line in problems)


def _rename_operation(document: Document) -> None:
    get_operation(document)["operationId"] = "item_controller_get"


def _rename_component(document: Document) -> None:
    schemas = document["components"]["schemas"]
    schemas["ItemDto"] = schemas.pop("ItemResponse")
    get_operation(document)["responses"]["200"]["content"]["application/json"]["schema"] = {
        "$ref": "#/components/schemas/ItemDto"
    }


def _change_status(document: Document) -> None:
    responses = get_operation(document)["responses"]
    responses["201"] = responses.pop("200")


def _change_media_type(document: Document) -> None:
    content = get_operation(document)["responses"]["200"]["content"]
    content["text/json"] = content.pop("application/json")


def _drop_constraint(document: Document) -> None:
    del item_schema(document)["properties"]["title"]["maxLength"]


def _drop_format(document: Document) -> None:
    del get_operation(document)["parameters"][0]["schema"]["format"]


def _change_capability(document: Document) -> None:
    get_operation(document)["x-operator-capability"] = "items.write"


def _add_operation(document: Document) -> None:
    path = document["paths"]["/api/items/{item_id}"]
    path["delete"] = {"operationId": "items_delete", "responses": {"204": {"description": ""}}}


@pytest.mark.req("CTR-R35")
@pytest.mark.parametrize(
    "plant",
    [
        _rename_operation,
        _rename_component,
        _change_status,
        _change_media_type,
        _drop_constraint,
        _drop_format,
        _change_capability,
        _add_operation,
    ],
)
def test_oasdiff_reports_a_planted_difference_whichever_side_holds_it(
    tmp_path: Path, plant: Callable[[Document], None]
) -> None:
    planted = copy.deepcopy(COMMITTED)
    plant(planted)
    committed, generated = tmp_path / "committed.json", tmp_path / "generated.json"
    committed.write_text(normalized_text(COMMITTED), encoding="utf-8")
    generated.write_text(normalized_text(planted), encoding="utf-8")

    assert oasdiff_report(committed, generated)
    assert oasdiff_report(generated, committed)
    assert oasdiff_report(committed, committed) == ""


def _with_etag_schema(schema: Document) -> Document:
    document = copy.deepcopy(COMMITTED)
    get_operation(document)["responses"]["200"]["headers"]["ETag"] = schema
    return document


@pytest.mark.req("CTR-R35")
@pytest.mark.parametrize(
    ("committed_header", "generated_header", "shown_line"),
    [
        (
            {"schema": {"type": "object"}, "explode": False},
            {"schema": {"type": "object"}, "explode": True},
            r'"explode"',
        ),
        (
            {"schema": {"type": "string", "enum": ["weak", "strong"]}},
            {"schema": {"type": "string", "enum": ["strong", "weak"]}},
            r'"weak"',
        ),
    ],
    ids=["the serialization of a header", "the order of an enumeration in a header"],
)
def test_a_difference_neither_tool_has_to_show_fails(
    compare: Callable[[Document, Document], list[str]],
    committed_header: Document,
    generated_header: Document,
    shown_line: str,
) -> None:
    # The only accepted differences are those the normalization removes (CTR-D27).
    problems = compare(_with_etag_schema(committed_header), _with_etag_schema(generated_header))

    assert re.search(rf"^[-+]\s*{shown_line}", "\n".join(problems), re.MULTILINE)
    assert "not shown" not in "\n".join(problems)


@pytest.mark.req("CTR-R35")
def test_a_long_difference_says_how_much_is_not_shown(
    compare: Callable[[Document, Document], list[str]],
) -> None:
    generated = copy.deepcopy(COMMITTED)
    for number in range(100):
        item_schema(generated)["properties"][f"field_{number}"] = {"type": "string"}

    problems = compare(COMMITTED, generated)

    assert re.search(r"^\.\.\. \d+ more lines not shown$", problems[-1], re.MULTILINE)


@pytest.mark.req("CTR-R35")
def test_oasdiff_tells_a_component_from_its_copy_in_a_union(tmp_path: Path) -> None:
    def union_of(branch: Document) -> str:
        document = copy.deepcopy(COMMITTED)
        item_schema(document)["properties"]["theme"] = {"anyOf": [branch, {"type": "null"}]}
        document["components"]["schemas"]["Theme"] = THEMES
        return normalized_text(document)

    committed, generated = tmp_path / "committed.json", tmp_path / "generated.json"
    committed.write_text(union_of({"$ref": "#/components/schemas/Theme"}), encoding="utf-8")
    generated.write_text(union_of(THEMES), encoding="utf-8")

    assert oasdiff_report(committed, generated)


@pytest.mark.req("CTR-R35")
def test_the_options_of_oasdiff_do_not_come_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = tmp_path / "options.yaml"
    options.write_text("exclude-elements: [extensions]\n", encoding="utf-8")
    monkeypatch.setenv("OASDIFF_CONFIG", str(options))
    planted = copy.deepcopy(COMMITTED)
    _change_capability(planted)
    committed = write_document(tmp_path / "committed.json", COMMITTED)

    assert oasdiff_report(committed, write_document(tmp_path / "generated.json", planted))


@pytest.mark.req("CTR-R35")
def test_a_document_oasdiff_cannot_read_is_an_error_not_an_equality(tmp_path: Path) -> None:
    committed = write_document(tmp_path / "committed.json", COMMITTED)
    broken = write_document(tmp_path / "broken.json", {**COMMITTED, "components": {}})

    with pytest.raises(RuntimeError, match="oasdiff failed"):
        oasdiff_report(committed, broken)


@pytest.mark.req("CTR-R35")
@pytest.mark.parametrize("version", ["3.0.4", "2.0", None])
def test_a_document_that_is_not_openapi_3_1_is_refused(
    compare: Callable[[Document, Document], list[str]], version: str | None
) -> None:
    [problem] = compare(COMMITTED, {**COMMITTED, "openapi": version})

    assert "generated.json" in problem
    assert "OpenAPI 3.1" in problem


@pytest.mark.req("CTR-R35")
def test_a_document_the_backend_did_not_generate_is_named(
    repository_root: Path, tmp_path: Path
) -> None:
    comparison = Comparison(
        committed=write_document(tmp_path / "committed.json", COMMITTED),
        generated=tmp_path / "openapi.generated.json",
    )

    [problem] = comparison_problems(repository_root, comparison)

    assert "missing" in problem
    assert "openapi.generated.json" in problem


@pytest.mark.req("CTR-R35")
def test_every_committed_document_is_compared_with_the_build_output_of_the_backend() -> None:
    assert comparisons_for("nest") == (
        Comparison(Path("contract/openapi.json"), Path("backend-nest/openapi.generated.json")),
        Comparison(
            Path("contract/openapi-operator.json"),
            Path("backend-nest/openapi-operator.generated.json"),
        ),
    )


@pytest.mark.req("CTR-R35")
def test_the_command_fails_with_the_problems_and_passes_without_any(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(contract_comparison, "comparison_problems", lambda *_: ["a difference"])
    assert contract_comparison.main(["nest"], TODAY) == 1
    assert "a difference" in capsys.readouterr().err

    monkeypatch.setattr(contract_comparison, "comparison_problems", lambda *_: [])
    assert contract_comparison.main(["nest"], TODAY) == 0


@pytest.mark.parametrize("arguments", [[], ["nest", "rust"]])
def test_the_command_compares_one_backend(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert contract_comparison.main(arguments, TODAY) == 2
    assert "usage" in capsys.readouterr().err


def declare_gap(root: Path, operation: str, expires: date) -> None:
    (root / "backend-nest/conformance-gaps.toml").write_text(
        f'[[gaps]]\noperation = "{operation}"\nreason = "Not built yet."\nexpires = {expires}\n',
        encoding="utf-8",
    )


@pytest.fixture
def nest_checkout(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Document]:
    """A repository whose second backend has every operation of the contract but `items_list`."""
    (tmp_path / "contract").mkdir()
    (tmp_path / "backend-nest").mkdir()
    # The client's generator and its configuration.
    (tmp_path / "packages").symlink_to(repository_root / "packages")
    committed = json.loads((repository_root / "contract/openapi.json").read_text(encoding="utf-8"))
    write_document(tmp_path / "contract/openapi.json", committed)
    generated = copy.deepcopy(committed)
    del generated["paths"]["/api/orgs/{organization_id}/items"]["get"]
    for only_used_there in ("ItemPage", "ItemSort"):
        del generated["components"]["schemas"][only_used_there]
    write_document(tmp_path / "backend-nest/openapi.generated.json", generated)
    operator = json.loads(
        (repository_root / "contract/openapi-operator.json").read_text(encoding="utf-8")
    )
    write_document(tmp_path / "contract/openapi-operator.json", operator)
    write_document(tmp_path / "backend-nest/openapi-operator.generated.json", operator)
    monkeypatch.chdir(tmp_path)
    return tmp_path, generated


@pytest.mark.req("CTR-R36")
def test_an_operation_not_built_yet_passes_only_when_it_is_declared(
    nest_checkout: tuple[Path, Document], capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = nest_checkout
    assert contract_comparison.main(["nest"], TODAY) == 1
    assert "items_list" in capsys.readouterr().err

    declare_gap(root, "items_list", date(2027, 3, 2))

    assert contract_comparison.main(["nest"], TODAY) == 0


@pytest.mark.req("CTR-R36")
def test_a_gap_past_its_end_date_fails_the_comparison(
    nest_checkout: tuple[Path, Document], capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = nest_checkout
    declare_gap(root, "items_list", TODAY)

    assert contract_comparison.main(["nest"], TODAY) == 1
    assert "expired on 2027-03-01" in capsys.readouterr().err


@pytest.mark.req("CTR-R36")
def test_a_difference_beside_a_declared_gap_still_fails(
    nest_checkout: tuple[Path, Document], capsys: pytest.CaptureFixture[str]
) -> None:
    root, generated = nest_checkout
    declare_gap(root, "items_list", date(2027, 3, 2))
    del generated["paths"]["/api/config"]
    write_document(root / "backend-nest/openapi.generated.json", generated)

    assert contract_comparison.main(["nest"], TODAY) == 1
    assert "config_get" in capsys.readouterr().err


@pytest.mark.req("CTR-R36")
def test_an_operation_being_built_is_left_out_of_both_documents(
    nest_checkout: tuple[Path, Document],
) -> None:
    root, generated = nest_checkout
    declare_gap(root, "items_list", date(2027, 3, 2))
    generated["paths"]["/api/orgs/{organization_id}/items"]["get"] = {
        "operationId": "items_list",
        "responses": {"200": {"description": "Not the contract's yet"}},
    }
    write_document(root / "backend-nest/openapi.generated.json", generated)

    assert contract_comparison.main(["nest"], TODAY) == 0
