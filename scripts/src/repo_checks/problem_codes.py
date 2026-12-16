"""The public code registry: `contract/problem-codes.json` is the source of the FastAPI constants.

`generate` writes `backend/src/app/core/problem_codes.py` from the file; `check` fails when the
file is malformed (the list is closed, CTR-R8) or when the committed module differs from what the
file produces. The file is edited by hand; the module never is.

The file has two sections. `codes` holds the codes of a problem (`status`, `type`, `title`, and the
JSON Schema of `params`); `field_codes` holds the codes of one field in error, defined by the
constraint (CTR-R9), each with the JSON Schema of its `params`. A schema is an object with no
other property than the ones it lists, each an integer or a number, all required: the one shape a
parameter of a code can take (ADR-0083, no submitted value can travel in a parameter). A schema
with parameters has a `title`, the name of its model; two codes with the same title have the same
schema.
"""

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REGISTRY_FILE = Path("contract/problem-codes.json")
GENERATED_FILE = Path("backend/src/app/core/problem_codes.py")
TYPE_BASE = "/problems/"
LINE_LENGTH = 100
CODE_NAME = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)*")
MODEL_NAME = re.compile(r"[A-Z][A-Za-z0-9]*")
# A number keeps the integer it was given (a bound of 10 is sent as 10, not as 10.0).
PYTHON_TYPES = {"integer": "int", "number": "int | float"}
SECTIONS = {"codes", "field_codes"}
CODE_KEYS = {"params", "status", "title", "type"}
FIELD_CODE_KEYS = {"params"}
SCHEMA_KEYS = {"additionalProperties", "properties", "required", "title", "type"}
FIRST_ERROR_STATUS = 400
LAST_STATUS = 599


def _property_problems(where: str, properties: dict[str, Any]) -> list[str]:
    """What is wrong with the parameters a schema lists: their names and their types."""
    problems = []
    for name, definition in properties.items():
        if not CODE_NAME.fullmatch(name):
            problems.append(f"{where}: parameter {name!r} is not a snake_case name")
        if not isinstance(definition, dict) or definition.get("type") not in PYTHON_TYPES:
            problems.append(f"{where}: parameter {name!r} must be an integer or a number")
        elif set(definition) != {"type"}:
            problems.append(f"{where}: parameter {name!r} has a keyword other than its type")
    return problems


def _schema_problems(where: str, schema: object) -> list[str]:
    """What is wrong with one `params` schema, or nothing."""
    if not isinstance(schema, dict):
        return [f"{where}: params is not an object"]
    properties = schema.get("properties")
    problems = [
        f"{where}: params has the key {key!r}, which is not allowed"
        for key in sorted(set(schema) - SCHEMA_KEYS)
    ]
    if schema.get("type") != "object" or schema.get("additionalProperties") is not False:
        problems.append(f"{where}: params must be an object with additionalProperties false")
    if not isinstance(properties, dict):
        return [*problems, f"{where}: params has no properties object"]
    problems.extend(_property_problems(where, properties))
    if properties:
        if schema.get("required") != sorted(properties):
            problems.append(f"{where}: required must list every parameter, sorted")
        title = schema.get("title")
        if not isinstance(title, str) or not MODEL_NAME.fullmatch(title):
            problems.append(f"{where}: a schema with parameters needs a title in CamelCase")
    elif "required" in schema or "title" in schema:
        problems.append(f"{where}: a schema with no parameter has neither required nor title")
    return problems


def _code_problems(name: str, entry: object) -> list[str]:
    where = f"{REGISTRY_FILE}: code {name}"
    if not isinstance(entry, dict) or set(entry) != CODE_KEYS:
        return [f"{where}: its keys must be exactly {sorted(CODE_KEYS)}"]
    problems = []
    status = entry["status"]
    if not isinstance(status, int) or not FIRST_ERROR_STATUS <= status <= LAST_STATUS:
        problems.append(f"{where}: status must be an HTTP error status")
    if not isinstance(entry["title"], str) or not entry["title"]:
        problems.append(f"{where}: title must be a sentence")
    # The type never varies: it is the code with dashes, under the base of ADR-0083.
    if entry["type"] != TYPE_BASE + name.replace("_", "-"):
        problems.append(f"{where}: type must be {TYPE_BASE + name.replace('_', '-')}")
    return [*problems, *_schema_problems(where, entry["params"])]


def problems_in_registry(registry: object) -> list[str]:
    """What is wrong with the registry: its shape, its names and its schemas."""
    if not isinstance(registry, dict) or set(registry) != SECTIONS:
        return [f"{REGISTRY_FILE}: its keys must be exactly {sorted(SECTIONS)}"]
    problems: list[str] = []
    for section, keys in (("codes", CODE_KEYS), ("field_codes", FIELD_CODE_KEYS)):
        entries = registry[section]
        if not isinstance(entries, dict):
            problems.append(f"{REGISTRY_FILE}: {section} is not an object")
            continue
        for name, entry in entries.items():
            if not CODE_NAME.fullmatch(name):
                problems.append(f"{REGISTRY_FILE}: {name!r} is not a snake_case code")
            elif section == "codes":
                problems.extend(_code_problems(name, entry))
            elif not isinstance(entry, dict) or set(entry) != keys:
                problems.append(f"{REGISTRY_FILE}: field code {name}: its keys must be {keys}")
            else:
                problems.extend(
                    _schema_problems(f"{REGISTRY_FILE}: field code {name}", entry["params"])
                )
    if problems:
        return problems
    return _title_problems(registry)


def _title_problems(registry: Mapping[str, Any]) -> list[str]:
    """Two schemas with one title must be the same schema: the title names one model."""
    seen: dict[str, str] = {}
    problems = []
    for schema in _schemas(registry):
        title = schema.get("title")
        if title is None:
            continue
        text = json.dumps(schema, sort_keys=True)
        if seen.setdefault(title, text) != text:
            problems.append(f"{REGISTRY_FILE}: two different schemas are titled {title}")
    return problems


def _schemas(registry: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        entry["params"]
        for section in ("codes", "field_codes")
        for entry in registry[section].values()
    ]


def _model(schema: Mapping[str, Any]) -> list[str]:
    fields = [
        f"    {name}: {PYTHON_TYPES[definition['type']]}"
        for name, definition in schema["properties"].items()
    ]
    return ["", "", f"class {schema['title']}(ProblemParams):", *fields]


def _statement(variable: str, call: str, arguments: list[str]) -> list[str]:
    """One assignment, on one line when it fits in the line length and split as the formatter does."""
    line = f"{variable} = {call}({', '.join(arguments)})"
    if len(line) <= LINE_LENGTH:
        return [line]
    return [f"{variable} = {call}(", *(f"    {argument}," for argument in arguments), ")"]


def _params(schema: Mapping[str, Any]) -> list[str]:
    return [schema["title"]] if schema["properties"] else []


def render(registry: Mapping[str, Any]) -> str:
    """The text of the generated module, in the format Ruff's formatter keeps unchanged."""
    codes: Mapping[str, Any] = registry["codes"]
    field_codes: Mapping[str, Any] = registry["field_codes"]
    models: dict[str, dict[str, Any]] = {}
    for schema in _schemas(registry):
        if schema["properties"]:
            models.setdefault(schema["title"], schema)
    lines = [
        '"""The public codes of `contract/problem-codes.json` (ADR-0083, CTR-R8). Generated: do not edit.',
        "",
        "Change the file, then run `mise run generate:problem-codes`; `mise run lint` fails when",
        "this module and the file differ. A route, a service or a test names a code through the",
        "constants below, never by writing a new `ProblemCode` of its own.",
        '"""',
        "",
        "from app.core.problem_model import FieldErrorCode, ProblemCode, ProblemParams",
    ]
    for schema in models.values():
        lines.extend(_model(schema))
    lines.extend(["", ""])
    for name, entry in codes.items():
        arguments = [json.dumps(name), str(entry["status"]), json.dumps(entry["title"])]
        lines.extend(
            _statement(name.upper(), "ProblemCode", [*arguments, *_params(entry["params"])])
        )
    lines.extend(["", "PROBLEM_CODES: tuple[ProblemCode, ...] = ("])
    lines.extend(f"    {name.upper()}," for name in codes)
    lines.extend([")", "", ""])
    for name, entry in field_codes.items():
        lines.extend(
            _statement(
                f"FIELD_{name.upper()}",
                "FieldErrorCode",
                [json.dumps(name), *_params(entry["params"])],
            )
        )
    lines.extend(["", "FIELD_ERROR_CODES: tuple[FieldErrorCode, ...] = ("])
    lines.extend(f"    FIELD_{name.upper()}," for name in field_codes)
    lines.append(")")
    return "\n".join(lines) + "\n"


def read_registry(root: Path) -> Any:
    """The parsed registry of a checkout (a JSON error is a problem of the file, not a crash)."""
    return json.loads((root / REGISTRY_FILE).read_text(encoding="utf-8"))


def problems(root: Path) -> list[str]:
    """Every difference between the registry and the generated module of a checkout."""
    try:
        registry = read_registry(root)
    except (OSError, json.JSONDecodeError) as error:
        return [f"{REGISTRY_FILE}: cannot be read as JSON ({type(error).__name__})"]
    found = problems_in_registry(registry)
    if found:
        return found
    generated = root / GENERATED_FILE
    if not generated.is_file() or generated.read_text(encoding="utf-8") != render(registry):
        return [
            f"{GENERATED_FILE} is not what {REGISTRY_FILE} produces: run `mise run generate:problem-codes`"
        ]
    return []


def generate(root: Path) -> list[str]:
    """Write the generated module; the problems of the file when it cannot be written."""
    try:
        registry = read_registry(root)
    except (OSError, json.JSONDecodeError) as error:
        return [f"{REGISTRY_FILE}: cannot be read as JSON ({type(error).__name__})"]
    found = problems_in_registry(registry)
    if not found:
        (root / GENERATED_FILE).write_text(render(registry), encoding="utf-8")
    return found


def main(arguments: list[str]) -> int:
    commands = {"generate": generate, "check": problems}
    if len(arguments) != 1 or arguments[0] not in commands:
        sys.stderr.write("usage: python -m repo_checks.problem_codes generate|check\n")
        return 2
    found = commands[arguments[0]](Path())
    for problem in found:
        sys.stderr.write(problem + "\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
