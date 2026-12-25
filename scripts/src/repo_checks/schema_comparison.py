"""The comparison of a backend's migrated schema with the contract schema (ADR-0121, rule 6)."""

from collections.abc import Mapping
from pathlib import Path

from repo_checks.schema_snapshot import BackendSchema

BACKENDS: Mapping[str, BackendSchema] = {}


def difference_from_contract(
    contract_schema: str, dump: str, exclusions_text: str, backend: BackendSchema
) -> list[str]:
    raise NotImplementedError


def comparison_problems(
    root: Path, backend: BackendSchema, environment: Mapping[str, str]
) -> list[str]:
    raise NotImplementedError


def main(arguments: list[str], environment: Mapping[str, str]) -> int:
    raise NotImplementedError
