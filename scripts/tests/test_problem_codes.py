"""The public code registry, its checks and the module generated from it (CTR-R8, CTR-R9)."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from repo_checks import problem_codes
from repo_checks.problem_codes import (
    GENERATED_FILE,
    REGISTRY_FILE,
    generate,
    problems,
    problems_in_registry,
    render,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
NO_PARAMS = {"additionalProperties": False, "properties": {}, "type": "object"}
MAX_LENGTH = {
    "additionalProperties": False,
    "properties": {"max_length": {"type": "integer"}},
    "required": ["max_length"],
    "title": "MaxLength",
    "type": "object",
}


def registry() -> dict[str, Any]:
    """A small valid registry: one code of a problem and two codes of a field."""
    return {
        "codes": {
            "conflict": {
                "params": NO_PARAMS,
                "status": 409,
                "title": "Conflict",
                "type": "/problems/conflict",
            }
        },
        "field_codes": {
            "required": {"params": NO_PARAMS},
            "string_too_long": {"params": MAX_LENGTH},
        },
    }


def changed(change: Any) -> dict[str, Any]:
    """The small registry after `change` edited a copy of it."""
    edited = copy.deepcopy(registry())
    change(edited)
    return edited


@pytest.mark.usefixtures("fastapi_backend")
def test_the_committed_registry_and_its_generated_module_agree() -> None:
    assert problems(REPOSITORY_ROOT) == []


def test_the_committed_registry_is_well_formed_whichever_backend_is_kept() -> None:
    committed = json.loads((REPOSITORY_ROOT / REGISTRY_FILE).read_text(encoding="utf-8"))

    assert problems_in_registry(committed) == []


def test_a_valid_registry_has_no_problem() -> None:
    assert problems_in_registry(registry()) == []


@pytest.mark.parametrize(
    ("edited", "message"),
    [
        (changed(lambda r: r.update(extra={})), "keys must be exactly"),
        (changed(lambda r: r["codes"]["conflict"].update(status=200)), "HTTP error status"),
        (changed(lambda r: r["codes"]["conflict"].update(title="")), "title"),
        (
            changed(lambda r: r["codes"]["conflict"].update(type="/problems/other")),
            "type must be /problems/conflict",
        ),
        (changed(lambda r: r["codes"]["conflict"].pop("title")), "keys must be exactly"),
        (changed(lambda r: r["codes"].update(Bad_Name=r["codes"]["conflict"])), "snake_case"),
        (
            changed(lambda r: r["field_codes"]["required"].update(unknown=1)),
            "keys must be",
        ),
        (
            changed(lambda r: r["field_codes"]["string_too_long"]["params"].pop("title")),
            "needs a title",
        ),
        (
            changed(lambda r: r["field_codes"]["string_too_long"]["params"].pop("required")),
            "required must list every parameter",
        ),
        (
            changed(
                lambda r: r["field_codes"]["string_too_long"]["params"]["properties"][
                    "max_length"
                ].update(type="string")
            ),
            "integer or a number",
        ),
        (
            changed(
                lambda r: r["field_codes"]["string_too_long"]["params"]["properties"][
                    "max_length"
                ].update(maximum=5)
            ),
            "keyword other than its type",
        ),
        (
            changed(
                lambda r: r["field_codes"]["required"]["params"].update(additionalProperties=True)
            ),
            "additionalProperties false",
        ),
        (
            changed(
                lambda r: r["field_codes"]["required"]["params"].update(title="Named", required=[])
            ),
            "neither required nor title",
        ),
        (
            changed(
                lambda r: r["field_codes"].update(
                    string_too_short={
                        "params": {
                            **MAX_LENGTH,
                            "properties": {"min_length": {"type": "integer"}},
                            "required": ["min_length"],
                        }
                    }
                )
            ),
            "two different schemas are titled MaxLength",
        ),
    ],
)
def test_a_malformed_registry_is_refused(edited: dict[str, Any], message: str) -> None:
    found = problems_in_registry(edited)

    assert any(message in problem for problem in found), found


def test_the_generated_module_names_each_code_and_each_model_once() -> None:
    text = render(registry())

    assert 'CONFLICT = ProblemCode("conflict", 409, "Conflict")' in text
    assert "class MaxLength(ProblemParams):\n    max_length: int\n" in text
    assert 'FIELD_STRING_TOO_LONG = FieldErrorCode("string_too_long", MaxLength)' in text
    assert 'FIELD_REQUIRED = FieldErrorCode("required")' in text
    assert text.count("class MaxLength") == 1


def test_a_stale_generated_module_fails_the_check_and_generate_repairs_it(tmp_path: Path) -> None:
    (tmp_path / "contract").mkdir()
    (tmp_path / GENERATED_FILE.parent).mkdir(parents=True)
    (tmp_path / REGISTRY_FILE).write_text(json.dumps(registry()), encoding="utf-8")
    (tmp_path / GENERATED_FILE).write_text("# stale\n", encoding="utf-8")

    assert any("generate:problem-codes" in problem for problem in problems(tmp_path))
    assert generate(tmp_path) == []
    assert problems(tmp_path) == []


def test_generate_writes_nothing_for_a_malformed_registry(tmp_path: Path) -> None:
    (tmp_path / "contract").mkdir()
    (tmp_path / GENERATED_FILE.parent).mkdir(parents=True)
    (tmp_path / REGISTRY_FILE).write_text(json.dumps({"codes": {}}), encoding="utf-8")

    assert generate(tmp_path) != []
    assert not (tmp_path / GENERATED_FILE).exists()


def test_a_registry_that_is_not_json_is_a_problem_not_a_crash(tmp_path: Path) -> None:
    (tmp_path / "contract").mkdir()
    (tmp_path / REGISTRY_FILE).write_text("{", encoding="utf-8")

    assert any("cannot be read" in problem for problem in problems(tmp_path))


def test_the_command_line_refuses_an_unknown_command() -> None:
    assert problem_codes.main(["nothing"]) == 2
    assert problem_codes.main([]) == 2
