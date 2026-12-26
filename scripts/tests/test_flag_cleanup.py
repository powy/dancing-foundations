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
    cleanup_comments,
    declared_flags,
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
