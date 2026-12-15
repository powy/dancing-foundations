"""The package's migration series is in the package, found from the installed package (ADR-0011)."""

import ast
from pathlib import Path

import foundation_auth
from alembic.util import coerce_resource_to_filename


def versions_folder() -> Path:
    return coerce_resource_to_filename(foundation_auth.MIGRATIONS_LOCATION)


def revisions() -> dict[str, dict[str, object]]:
    """Read each revision's header values from its source, without running it."""
    found: dict[str, dict[str, object]] = {}
    for file in sorted(versions_folder().glob("*.py")):
        values: dict[str, object] = {}
        for node in ast.parse(file.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.value is not None:
                    values[node.target.id] = ast.literal_eval(node.value)
        found[str(values["revision"])] = values
    return found


def test_the_location_resolves_inside_the_installed_package() -> None:
    folder = versions_folder()

    assert folder.is_dir()
    assert folder == Path(foundation_auth.__file__).parent / "migrations" / "versions"


def test_the_series_has_one_root_and_one_head_under_its_label() -> None:
    found = revisions()
    parents = {str(each["down_revision"]) for each in found.values()}

    roots = [name for name, each in found.items() if each["down_revision"] is None]
    heads = [name for name in found if name not in parents]
    assert len(roots) == 1
    assert len(heads) == 1
    assert found[roots[0]]["branch_labels"] == (foundation_auth.SERIES_LABEL,)


def test_the_series_does_not_depend_on_the_application() -> None:
    # The package is reused by projects whose revisions it cannot name (ADR-0046).
    assert all(each["depends_on"] is None for each in revisions().values())
