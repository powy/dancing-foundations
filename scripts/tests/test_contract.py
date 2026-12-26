"""The contract folder: what it may hold, and the freshness of its committed documents (ADR-0120)."""

import subprocess
from pathlib import Path

import pytest

from repo_checks import api_client, contract
from repo_checks.contract import ALLOWED_NAMES, Document, folder_problems, stale_documents

REPOSITORY = Path(__file__).resolve().parents[2]


def make_folder(root: Path, readme: str | None = None) -> Path:
    folder = root / "contract"
    folder.mkdir()
    names = " ".join(f"`{name}`" for name in ALLOWED_NAMES)
    (folder / "README.md").write_text(names if readme is None else readme, encoding="utf-8")
    return folder


def document_printing(text: str) -> Document:
    return Document(
        path=Path("contract/openapi.json"),
        schema_command=("python3", "-c", f"import sys; sys.stdout.write({text!r})"),
    )


@pytest.mark.req("CTR-R1")
def test_the_committed_folder_follows_its_rules() -> None:
    assert folder_problems(REPOSITORY) == []


@pytest.mark.req("CTR-R1")
def test_a_clean_folder_has_no_problem(tmp_path: Path) -> None:
    make_folder(tmp_path)

    assert folder_problems(tmp_path) == []


@pytest.mark.req("CTR-R1")
def test_a_name_outside_the_list_is_refused(tmp_path: Path) -> None:
    (make_folder(tmp_path) / "notes.txt").write_text("x", encoding="utf-8")

    assert folder_problems(tmp_path) == ["unexpected: contract/notes.txt"]


@pytest.mark.req("CTR-R1")
@pytest.mark.parametrize(
    "name", ["check.py", "emails/render.ts", "schema-exclusions/x.rs", "run.sh", "x.mts"]
)
def test_code_in_the_folder_is_refused(tmp_path: Path, name: str) -> None:
    folder = make_folder(tmp_path)
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("import app", encoding="utf-8")

    assert any(
        problem.startswith("not a data file in the contract folder")
        for problem in folder_problems(tmp_path)
    )


@pytest.mark.req("CTR-R1")
def test_a_name_the_readme_does_not_say_is_refused(tmp_path: Path) -> None:
    make_folder(tmp_path, readme="`openapi.json` and nothing else")

    assert "not in the README: contract/schema.sql" in folder_problems(tmp_path)


@pytest.mark.req("CTR-R1")
def test_a_missing_folder_is_named(tmp_path: Path) -> None:
    assert folder_problems(tmp_path) == ["missing: contract"]


@pytest.mark.req("CTR-R2")
def test_a_document_that_matches_the_code_is_fresh(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    (folder / "openapi.json").write_text("{}\n", encoding="utf-8")

    assert stale_documents(tmp_path, (document_printing("{}\n"),)) == []


@pytest.mark.req("CTR-R2")
def test_a_changed_and_a_missing_document_are_each_named(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    document = document_printing("{}\n")

    assert stale_documents(tmp_path, (document,)) == ["missing: contract/openapi.json"]

    (folder / "openapi.json").write_text('{"paths": {}}\n', encoding="utf-8")

    assert stale_documents(tmp_path, (document,)) == ["changed: contract/openapi.json"]


@pytest.mark.req("CTR-R2")
def test_a_failing_export_is_an_error_not_a_stale_document(tmp_path: Path) -> None:
    make_folder(tmp_path)
    failing = Document(
        path=Path("contract/openapi.json"),
        schema_command=("python3", "-c", "raise SystemExit(3)"),
    )
    (tmp_path / "contract" / "openapi.json").write_text("{}", encoding="utf-8")

    with pytest.raises(RuntimeError, match="The schema export failed"):
        stale_documents(tmp_path, (failing,))


@pytest.mark.req("CTR-R2")
def test_generate_writes_every_document(tmp_path: Path) -> None:
    make_folder(tmp_path)

    contract.write_documents(tmp_path, (document_printing("{}\n"),))

    assert (tmp_path / "contract" / "openapi.json").read_text(encoding="utf-8") == "{}\n"


@pytest.mark.req("CTR-R7")
def test_a_second_document_is_one_more_entry(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    operator = Document(
        path=Path("contract/openapi-operator.json"),
        schema_command=("python3", "-c", "import sys; sys.stdout.write('{\"operator\": 1}\\n')"),
    )
    (folder / "openapi.json").write_text("{}\n", encoding="utf-8")
    documents = (document_printing("{}\n"), operator)

    assert stale_documents(tmp_path, documents) == ["missing: contract/openapi-operator.json"]

    contract.write_documents(tmp_path, documents)

    assert stale_documents(tmp_path, documents) == []


@pytest.mark.req("CTR-R3")
def test_the_client_is_generated_from_the_file_with_no_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    def record(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", record)

    api_client.generate(tmp_path, Path("contract/openapi.json"), tmp_path / "out")

    assert len(commands) == 1
    assert commands[0][:5] == ["pnpm", "--dir", "packages/api-client", "exec", "openapi-ts"]
    assert commands[0][commands[0].index("--input") + 1] == str(
        (tmp_path / "contract" / "openapi.json").resolve()
    )
    # No backend is started, imported or asked for its schema.
    assert not any("backend" in part or "export_openapi" in part for part in commands[0][5:])


@pytest.mark.req("CTR-R7")
def test_every_committed_document_has_its_client_folder() -> None:
    # The operators' client arrives with its first consumer, the backoffice (BKO-S2).
    awaiting_their_client = [Path("contract/openapi-operator.json")]

    assert [client.document for client in api_client.CLIENTS] + awaiting_their_client == [
        document.path for document in contract.DOCUMENTS
    ]
