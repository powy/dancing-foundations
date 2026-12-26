"""Declared release flags and their cleanup comments agree; old flags are reported (ADR-0089).

The examples build the comment marker at run time: this file must not hold a comment the check
itself would read as naming an undeclared flag.
"""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from temporary_repository import TemporaryRepository

from repo_checks.flag_cleanup import (
    FLAGS_FILE,
    RUST_FLAGS_FILE,
    cleanup_comments,
    declared_flags,
    declared_rust_flags,
    first_declaration_dates,
    main,
    problems_in_flags,
    stale_flags,
)

MARKER = "FLAG-CLEANUP"
NOW = datetime(2027, 3, 1, tzinfo=UTC)


def comment(name: str) -> str:
    return f"# {MARKER}({name}): remove the old path once validated\n"


def flag_list(*names: str) -> str:
    definitions = "".join(
        f'    FlagDefinition(name="{name}", description="d", reference="r"),\n' for name in names
    )
    return f"FLAGS = (\n{definitions})\n"


def test_the_names_are_read_from_the_declarations() -> None:
    source = flag_list("new_checkout", "beta_reports")

    assert declared_flags(source) == ["new_checkout", "beta_reports"]


def test_a_name_given_first_is_read_too() -> None:
    assert declared_flags('FLAGS = (FlagDefinition("new_checkout", "d", "r"),)') == ["new_checkout"]


def test_an_empty_list_declares_nothing() -> None:
    assert declared_flags("FLAGS = ()\n") == []


def test_a_name_that_is_not_a_literal_is_refused() -> None:
    with pytest.raises(ValueError, match="text literal"):
        declared_flags("FLAGS = (FlagDefinition(name=NAME, description='d', reference='r'),)")


def test_each_comment_is_found_with_its_place() -> None:
    files = {
        "backend/a.py": f"x = 1\n{comment('new_checkout')}",
        "backend/b.py": comment("new_checkout") + comment("beta_reports"),
    }

    assert cleanup_comments(files) == {
        "new_checkout": ["backend/a.py:2", "backend/b.py:1"],
        "beta_reports": ["backend/b.py:2"],
    }


def test_the_placeholder_of_the_guides_is_not_a_comment() -> None:
    files = {"backend/a.py": f"# Write {MARKER}(<name>): what to remove.\n"}

    assert cleanup_comments(files) == {}


def test_a_comment_with_nothing_to_remove_is_not_a_comment() -> None:
    files = {"backend/a.py": f"# {MARKER}(a_flag)\n# {MARKER}(a_flag):\n"}

    assert cleanup_comments(files) == {}


def test_the_documents_and_the_tests_of_the_check_are_not_read() -> None:
    files = {
        "backend/AGENTS.md": comment("example"),
        "infra/docker-compose.yml": comment("example"),
        ".env.example": comment("example"),
        "docs/adr/0089-feature-flags.md": comment("example"),
        "scripts/tests/test_flag_cleanup.py": comment("example"),
    }

    assert cleanup_comments(files) == {}


def test_flags_and_comments_that_agree_have_no_problem() -> None:
    assert problems_in_flags(["a_flag"], {"a_flag": ["backend/a.py:1"]}) == []


def test_a_declared_flag_with_no_comment_is_a_problem() -> None:
    problems = problems_in_flags(["a_flag", "marked"], {"marked": ["backend/a.py:1"]})

    assert len(problems) == 1
    assert problems[0].startswith(f"a_flag is declared and has no {MARKER}(a_flag) comment")


def test_a_comment_naming_an_undeclared_flag_is_a_problem_with_its_place() -> None:
    problems = problems_in_flags([], {"ghost": ["backend/a.py:7"]})

    assert len(problems) == 1
    assert problems[0].startswith("backend/a.py:7 names the flag ghost")


def test_a_flag_declared_twice_is_a_problem() -> None:
    problems = problems_in_flags(["a_flag", "a_flag"], {"a_flag": ["backend/a.py:1"]})

    assert problems == ["a_flag is declared more than once."]


def test_a_flag_older_than_eight_weeks_is_a_warning() -> None:
    declared = {
        "old_flag": datetime(2026, 12, 1, tzinfo=UTC),
        "recent_flag": datetime(2027, 2, 15, tzinfo=UTC),
    }

    warnings = stale_flags(declared, NOW)

    assert len(warnings) == 1
    assert warnings[0].startswith("old_flag has been declared since 2026-12-01 (12 weeks)")


def test_a_flag_of_exactly_eight_weeks_is_not_yet_a_warning() -> None:
    assert stale_flags({"a_flag": datetime(2027, 1, 4, tzinfo=UTC)}, NOW) == []


@pytest.fixture
def repository(tmp_path: Path) -> TemporaryRepository:
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("GIT_")
    } | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    repository = TemporaryRepository(tmp_path, environment)
    repository.succeed("git", "init", "--initial-branch", "main")
    repository.succeed("git", "config", "user.name", "Test")
    repository.succeed("git", "config", "user.email", "test@example.invalid")
    return repository


def commit_on(repository: TemporaryRepository, day: str, message: str) -> None:
    dated = repository.environment | {
        "GIT_AUTHOR_DATE": f"{day}T10:00:00+00:00",
        "GIT_COMMITTER_DATE": f"{day}T10:00:00+00:00",
    }
    dated_repository = TemporaryRepository(repository.folder, dated)
    dated_repository.succeed("git", "add", "--all")
    dated_repository.succeed("git", "commit", "--message", message)


def test_the_age_is_the_date_of_the_first_commit_that_wrote_the_name(
    repository: TemporaryRepository,
) -> None:
    repository.write(FLAGS_FILE, flag_list("old_flag"))
    commit_on(repository, "2026-12-01", "declare old_flag")
    repository.write(FLAGS_FILE, flag_list("old_flag", "recent_flag"))
    commit_on(repository, "2027-02-20", "declare recent_flag")
    repository.write(FLAGS_FILE, flag_list("old_flag", "recent_flag") + "# touched\n")
    commit_on(repository, "2027-02-25", "touch the list")

    dates = first_declaration_dates(repository.folder, ["old_flag", "recent_flag", "uncommitted"])

    assert dates == {
        "old_flag": datetime(2026, 12, 1, 10, tzinfo=UTC),
        "recent_flag": datetime(2027, 2, 20, 10, tzinfo=UTC),
    }


def test_a_repository_whose_flags_are_marked_passes(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    repository.write(FLAGS_FILE, flag_list("new_checkout") + comment("new_checkout"))
    commit_on(repository, "2027-02-20", "declare the flag")

    assert main([str(repository.folder)], NOW) == 0
    assert "1 declared flag(s)" in capsys.readouterr().out


def test_a_flag_with_no_comment_fails_the_check(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    repository.write(FLAGS_FILE, flag_list("new_checkout"))
    commit_on(repository, "2027-02-20", "declare the flag")

    assert main([str(repository.folder)], NOW) == 1
    assert "::error::flag cleanup: new_checkout is declared and has no" in capsys.readouterr().err


def test_a_comment_naming_an_undeclared_flag_fails_the_check(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    repository.write(FLAGS_FILE, "FLAGS = ()\n")
    repository.write("backend/other.py", comment("ghost"))
    commit_on(repository, "2027-02-20", "mention a flag")

    assert main([str(repository.folder)], NOW) == 1
    assert "backend/other.py:1 names the flag ghost" in capsys.readouterr().err


def test_an_old_flag_is_a_warning_and_does_not_fail_the_check(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    repository.write(FLAGS_FILE, flag_list("old_flag") + comment("old_flag"))
    commit_on(repository, "2026-12-01", "declare the flag")

    exit_code = main([str(repository.folder)], NOW)

    output = capsys.readouterr()
    assert exit_code == 0
    assert "::warning::flag cleanup: old_flag has been declared since 2026-12-01" in output.out
    assert output.err == ""


def test_a_missing_flag_list_does_not_pass(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(repository.folder)], NOW) == 1
    assert "not found" in capsys.readouterr().err


@pytest.mark.usefixtures("fastapi_backend")
def test_the_flags_of_this_repository_are_marked(repository_root: Path) -> None:
    assert main([str(repository_root)], NOW) == 0


def rust_flag_list(*names: str) -> str:
    definitions = "".join(
        f'    FlagDefinition {{\n        name: "{name}",\n        description: "d",\n    }},\n'
        for name in names
    )
    return (
        "pub struct FlagDefinition {\n    pub name: &'static str,\n}\n"
        f"pub const FLAGS: &[FlagDefinition] = &[\n{definitions}];\n"
    )


def rust_comment(name: str) -> str:
    return comment(name).replace("#", "//")


@pytest.mark.req("RUST-R26")
def test_the_names_are_read_from_the_rust_list() -> None:
    assert declared_rust_flags(rust_flag_list("new_checkout", "beta_reports")) == [
        "new_checkout",
        "beta_reports",
    ]
    assert declared_rust_flags("pub const FLAGS: &[FlagDefinition] = &[];\n") == []


@pytest.mark.req("RUST-R26")
def test_a_rust_definition_left_in_a_comment_declares_nothing() -> None:
    source = rust_flag_list("new_checkout").replace(
        "= &[\n", '= &[\n    // FlagDefinition { name: "removed" },\n'
    )

    assert declared_rust_flags(source) == ["new_checkout"]


@pytest.mark.req("RUST-R26")
@pytest.mark.parametrize(
    "source",
    [
        "",
        rust_flag_list("new_checkout").replace('"new_checkout"', "NEW_CHECKOUT"),
        "pub const FLAGS: &[FlagDefinition] = &[NEW_CHECKOUT];\n",
        "pub const FLAGS: &[FlagDefinition] = OTHER_FLAGS;\n",
        rust_flag_list("new_checkout").replace("];\n", "    BETA_REPORTS,\n];\n"),
    ],
    ids=[
        "no list",
        "name not a literal",
        "definition written elsewhere",
        "list written elsewhere",
        "one definition of two written elsewhere",
    ],
)
def test_a_rust_list_that_cannot_be_read_is_refused(source: str) -> None:
    with pytest.raises(ValueError, match="FLAGS"):
        declared_rust_flags(source)


@pytest.mark.req("RUST-R26")
@pytest.mark.parametrize(
    "description",
    ["/orgs/{organization_id}/reports", "a[0];", "see // there", r"the \"new\" page {"],
    ids=["braces", "end of a list", "slashes", "quotes"],
)
def test_the_text_of_a_rust_description_changes_nothing(description: str) -> None:
    source = rust_flag_list("new_checkout", "beta_reports").replace('"d"', f'"{description}"')

    assert declared_rust_flags(source) == ["new_checkout", "beta_reports"]


RUST_CONSTANT = (
    'pub const BETA_REPORTS: FlagDefinition = FlagDefinition { name: "beta_reports" };\n'
)


@pytest.mark.req("RUST-R26")
def test_a_rust_flag_with_a_constant_of_its_own_is_read_from_the_list() -> None:
    source = RUST_CONSTANT + rust_flag_list("new_checkout").replace(
        "];\n", "    BETA_REPORTS,\n];\n"
    )

    assert declared_rust_flags(source) == ["new_checkout", "beta_reports"]


@pytest.mark.req("RUST-R26")
def test_a_rust_flag_the_list_leaves_out_is_refused() -> None:
    with pytest.raises(ValueError, match="FLAGS does not list BETA_REPORTS"):
        declared_rust_flags(RUST_CONSTANT + rust_flag_list())


def check_two_lists(
    repository: TemporaryRepository, python: str, rust: str, others: dict[str, str]
) -> int:
    repository.write(FLAGS_FILE, python)
    repository.write(RUST_FLAGS_FILE, rust)
    for path, text in others.items():
        repository.write(path, text)
    commit_on(repository, "2026-12-01", "declare the flags")
    return main([str(repository.folder)], NOW)


@pytest.mark.req("RUST-R26")
def test_a_flag_of_both_backends_and_of_the_frontend_passes(
    repository: TemporaryRepository,
) -> None:
    exit_code = check_two_lists(
        repository,
        flag_list("shared") + comment("shared"),
        rust_flag_list("shared", "rust_only") + rust_comment("shared"),
        {
            "backend-rust/crates/app/src/lib.rs": rust_comment("rust_only"),
            "frontend/src/a.ts": rust_comment("shared") + rust_comment("rust_only"),
        },
    )

    assert exit_code == 0


@pytest.mark.req("RUST-R26")
def test_a_rust_flag_marked_in_the_other_backend_only_fails(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = check_two_lists(
        repository,
        flag_list("shared") + comment("shared"),
        rust_flag_list("shared"),
        {},
    )

    assert exit_code == 1
    assert "shared is declared and has no" in capsys.readouterr().err


@pytest.mark.req("RUST-R26")
def test_a_comment_in_a_backend_that_does_not_declare_the_flag_fails(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = check_two_lists(
        repository,
        flag_list("python_only") + comment("python_only"),
        rust_flag_list("rust_only") + rust_comment("rust_only"),
        {
            "backend-rust/crates/app/src/lib.rs": rust_comment("python_only"),
            "backend/other.py": comment("rust_only"),
            "frontend/src/a.ts": rust_comment("ghost"),
        },
    )

    errors = capsys.readouterr().err
    assert exit_code == 1
    assert "backend-rust/crates/app/src/lib.rs:1 names the flag python_only" in errors
    assert "backend/other.py:1 names the flag rust_only" in errors
    assert errors.count("frontend/src/a.ts:1 names the flag ghost") == 1


@pytest.mark.req("RUST-R26")
def test_an_old_rust_flag_is_a_warning(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = check_two_lists(
        repository, "FLAGS = ()\n", rust_flag_list("old_flag") + rust_comment("old_flag"), {}
    )

    assert exit_code == 0
    assert "old_flag has been declared since 2026-12-01" in capsys.readouterr().out


@pytest.mark.req("RUST-R26")
def test_a_rust_backend_with_no_flag_list_does_not_pass(
    repository: TemporaryRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    repository.write(FLAGS_FILE, "FLAGS = ()\n")
    repository.write("backend-rust/Cargo.toml", "[workspace]\n")
    commit_on(repository, "2027-02-20", "add the backend")

    assert main([str(repository.folder)], NOW) == 1
    assert f"{RUST_FLAGS_FILE} not found" in capsys.readouterr().err
