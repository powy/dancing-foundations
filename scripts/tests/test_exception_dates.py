"""An exception to a security scan has a scope, a reason and an expiry date (ADR-0078).

An exception with no date would last forever, and one whose date is reached is no longer
agreed: both fail the check, for every tool that has an exception file. The one standing
exception is the license of the packages an accepted record names (ADR-0097).
"""

from datetime import date
from pathlib import Path

import pytest

from repo_checks.exception_dates import (
    LASTING_LICENSE_EXCEPTIONS,
    main,
    problems_in_dependency_exceptions,
    problems_in_leak_exceptions,
)

TODAY = date(2026, 12, 9)
FINGERPRINT = "4f1c2d3e:docs/example.md:github-pat:12"


def test_an_ignore_file_without_entry_passes() -> None:
    assert problems_in_leak_exceptions("", TODAY) == []
    assert problems_in_leak_exceptions("# Exceptions of the secret scanner.\n\n", TODAY) == []


@pytest.mark.parametrize("expiry", ["2026-12-10", "2027-06-30"])
def test_a_secret_exception_with_a_reason_and_a_date_to_come_passes(expiry: str) -> None:
    ignore_file = f"# expires {expiry}: a fake token in a test fixture\n{FINGERPRINT}\n"

    assert problems_in_leak_exceptions(ignore_file, TODAY) == []


# The date is the first day the exception no longer holds: the dependency scanner stops
# applying an entry at 00:00 UTC on its date, and both files follow the same rule.
@pytest.mark.parametrize("expiry", ["2026-12-08", "2026-12-09"])
def test_a_secret_exception_on_or_past_its_date_is_refused(expiry: str) -> None:
    ignore_file = f"# expires {expiry}: a fake token in a test fixture\n{FINGERPRINT}\n"

    problems = problems_in_leak_exceptions(ignore_file, TODAY)

    assert len(problems) == 1
    assert FINGERPRINT in problems[0]
    assert expiry in problems[0]


@pytest.mark.parametrize(
    "ignore_file",
    [
        pytest.param(f"{FINGERPRINT}\n", id="no comment"),
        pytest.param(f"# a fake token in a test fixture\n{FINGERPRINT}\n", id="no date"),
        pytest.param(f"# expires 2027-06-30:\n{FINGERPRINT}\n", id="no reason"),
        pytest.param(f"# expires 2027-06-30\n{FINGERPRINT}\n", id="no colon and no reason"),
        pytest.param(f"# expires 2027-02-30: a fake token\n{FINGERPRINT}\n", id="no such day"),
        pytest.param(f"# expires 30/06/2027: a fake token\n{FINGERPRINT}\n", id="another format"),
        pytest.param(
            f"# expires 2027-06-30: a fake token\n\n{FINGERPRINT}\n", id="a blank line between"
        ),
    ],
)
def test_a_secret_exception_without_its_dated_comment_is_refused(ignore_file: str) -> None:
    problems = problems_in_leak_exceptions(ignore_file, TODAY)

    assert len(problems) == 1
    assert "# expires YYYY-MM-DD: <reason>" in problems[0]


def test_each_secret_exception_needs_its_own_dated_comment() -> None:
    second_fingerprint = "docs/other.md:generic-api-key:3"
    ignore_file = f"# expires 2027-06-30: fake tokens\n{FINGERPRINT}\n{second_fingerprint}\n"

    problems = problems_in_leak_exceptions(ignore_file, TODAY)

    assert len(problems) == 1
    assert second_fingerprint in problems[0]


IGNORED_VULNERABILITY = """
[[IgnoredVulns]]
id = "GHSA-xxxx-yyyy-zzzz"
effectiveUntil = 2027-06-30
reason = "The vulnerable function is never called; no fixed version exists yet."
"""


def test_a_scanner_configuration_without_exception_passes() -> None:
    assert problems_in_dependency_exceptions("", TODAY) == []


def test_an_ignored_vulnerability_with_a_reason_and_a_date_passes() -> None:
    assert problems_in_dependency_exceptions(IGNORED_VULNERABILITY, TODAY) == []


@pytest.mark.parametrize(
    ("line_removed_or_changed", "replacement", "expected"),
    [
        pytest.param("effectiveUntil = 2027-06-30\n", "", "effectiveUntil", id="no date"),
        pytest.param(
            "effectiveUntil = 2027-06-30", "effectiveUntil = 2026-12-08", "2026-12-08", id="past"
        ),
        pytest.param(
            "effectiveUntil = 2027-06-30", "effectiveUntil = 2026-12-09", "2026-12-09", id="today"
        ),
        pytest.param(
            "effectiveUntil = 2027-06-30",
            'effectiveUntil = "next summer"',
            "effectiveUntil",
            id="not a date",
        ),
        pytest.param(
            "effectiveUntil = 2027-06-30",
            "ignoreUntil = 2027-06-30",
            "effectiveUntil",
            id="the deprecated key",
        ),
        pytest.param(
            'reason = "The vulnerable function is never called; no fixed version exists yet."\n',
            "",
            "reason",
            id="no reason",
        ),
        pytest.param(
            'reason = "The vulnerable function is never called; no fixed version exists yet."',
            'reason = "  "',
            "reason",
            id="an empty reason",
        ),
    ],
)
def test_an_ignored_vulnerability_without_date_or_reason_is_refused(
    line_removed_or_changed: str, replacement: str, expected: str
) -> None:
    configuration = IGNORED_VULNERABILITY.replace(line_removed_or_changed, replacement)

    problems = problems_in_dependency_exceptions(configuration, TODAY)

    assert len(problems) == 1
    assert "GHSA-xxxx-yyyy-zzzz" in problems[0]
    assert expected in problems[0]


def test_an_override_that_states_a_real_license_needs_a_reason_but_no_date() -> None:
    # A correction of the scanner's data: the license it states still has to be accepted.
    stated = """
[[PackageOverrides]]
name = "colorama"
ecosystem = "PyPI"
license.override = ["BSD-3-Clause"]
reason = "Reported as non-standard; its LICENSE.txt is the BSD 3-Clause text."
"""
    without_reason = stated.replace(
        'reason = "Reported as non-standard; its LICENSE.txt is the BSD 3-Clause text."\n', ""
    )

    assert problems_in_dependency_exceptions(stated, TODAY) == []
    problems = problems_in_dependency_exceptions(without_reason, TODAY)
    assert len(problems) == 1
    assert "colorama" in problems[0]
    assert "reason" in problems[0]


@pytest.mark.parametrize(
    "ignoring_line",
    ["ignore = true", "vulnerability.ignore = true", "license.ignore = true"],
)
def test_an_override_that_ignores_something_needs_a_date(ignoring_line: str) -> None:
    override = f"""
[[PackageOverrides]]
name = "leftpad"
ecosystem = "npm"
{ignoring_line}
reason = "Used by the build only."
"""
    dated = override + "effectiveUntil = 2027-06-30\n"
    past = override + "effectiveUntil = 2026-12-08\n"

    assert problems_in_dependency_exceptions(dated, TODAY) == []
    for configuration in (override, past):
        problems = problems_in_dependency_exceptions(configuration, TODAY)
        assert len(problems) == 1
        assert "leftpad" in problems[0]


def _psycopg_override(extra: str = "", name: str = "psycopg") -> str:
    return f"""
[[PackageOverrides]]
name = "{name}"
ecosystem = "PyPI"
license.ignore = true
{extra}reason = "LGPL-3.0-only, accepted by ADR-0097."
"""


@pytest.mark.parametrize("package", LASTING_LICENSE_EXCEPTIONS)
def test_the_license_of_a_package_an_accepted_record_names_needs_no_date(package: str) -> None:
    assert problems_in_dependency_exceptions(_psycopg_override(name=package), TODAY) == []


@pytest.mark.parametrize("package", ["psycopg-pool", "psycopg2", "Psycopg"])
def test_the_license_of_a_package_no_record_names_needs_a_date(package: str) -> None:
    problems = problems_in_dependency_exceptions(_psycopg_override(name=package), TODAY)

    assert len(problems) == 1
    assert "effectiveUntil" in problems[0]


def test_the_lasting_license_exception_needs_its_reason() -> None:
    problems = problems_in_dependency_exceptions(
        _psycopg_override().replace('reason = "LGPL-3.0-only, accepted by ADR-0097."', ""), TODAY
    )

    assert len(problems) == 1
    assert "reason" in problems[0]


def test_the_lasting_license_exception_needs_a_plain_true() -> None:
    problems = problems_in_dependency_exceptions(
        _psycopg_override().replace("license.ignore = true", 'license.ignore = "yes"'), TODAY
    )

    assert len(problems) == 1
    assert "effectiveUntil" in problems[0]


@pytest.mark.parametrize("extra", ["vulnerability.ignore = true\n", "ignore = true\n"])
def test_the_lasting_license_exception_does_not_cover_other_ignores(extra: str) -> None:
    problems = problems_in_dependency_exceptions(_psycopg_override(extra), TODAY)

    assert len(problems) == 1
    assert "effectiveUntil" in problems[0]


def test_the_lasting_license_exception_is_for_the_listed_ecosystem_only() -> None:
    npm = _psycopg_override().replace("PyPI", "npm")

    problems = problems_in_dependency_exceptions(npm, TODAY)

    assert len(problems) == 1
    assert "effectiveUntil" in problems[0]


def test_a_lasting_license_exception_that_is_dated_still_expires() -> None:
    problems = problems_in_dependency_exceptions(
        _psycopg_override("effectiveUntil = 2026-12-09\n"), TODAY
    )

    assert len(problems) == 1
    assert "expired on 2026-12-09" in problems[0]


@pytest.mark.parametrize(("package", "record"), LASTING_LICENSE_EXCEPTIONS.items())
def test_each_lasting_license_exception_rests_on_an_accepted_record(
    repository_root: Path, package: str, record: str
) -> None:
    files = list((repository_root / "docs" / "adr").glob(f"{record.removeprefix('ADR-')}-*.md"))
    assert len(files) == 1, f"{record} has no file"
    text = files[0].read_text(encoding="utf-8")
    assert "\n- **Status:** Accepted\n" in text
    assert f"`{package}`" in text


def test_every_faulty_exception_is_reported() -> None:
    configuration = (
        IGNORED_VULNERABILITY.replace("2027-06-30", "2026-01-01")
        + '\n[[IgnoredVulns]]\nid = "CVE-2026-0001"\n'
    )

    problems = problems_in_dependency_exceptions(configuration, TODAY)

    # One past date; one entry with neither date nor reason.
    assert len(problems) == 3


def test_a_configuration_that_cannot_be_read_is_refused() -> None:
    problems = problems_in_dependency_exceptions("[[IgnoredVulns]\nid = ", TODAY)

    assert len(problems) == 1


def test_the_exceptions_of_this_repository_are_well_formed(repository_root: Path) -> None:
    # The earliest date there is: this proves the form of each entry. Whether a date is
    # past is for the CI step, which reads the clock; a unit test must not turn red with time.
    assert main([str(repository_root)], date.min) == 0


def test_the_command_passes_a_repository_without_exception_file(tmp_path: Path) -> None:
    assert main([str(tmp_path)], TODAY) == 0


@pytest.mark.parametrize("ignore_file_name", [".betterleaksignore", ".gitleaksignore"])
def test_the_command_reads_both_names_of_the_secret_ignore_file(
    tmp_path: Path, ignore_file_name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ignore_file_name).write_text(f"{FINGERPRINT}\n", encoding="utf-8")

    assert main([str(tmp_path)], TODAY) == 1
    assert ignore_file_name in capsys.readouterr().err


def test_the_command_reads_the_ignore_file_of_the_image_scanner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".trivyignore").write_text("CVE-2026-0001\n", encoding="utf-8")

    assert main([str(tmp_path)], TODAY) == 1
    assert ".trivyignore" in capsys.readouterr().err

    (tmp_path / ".trivyignore").write_text(
        "# expires 2027-06-30: no fix yet, the feature is not used\nCVE-2026-0001\n",
        encoding="utf-8",
    )
    assert main([str(tmp_path)], TODAY) == 0


def test_the_command_reads_the_dependency_scanner_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "osv-scanner.toml").write_text(
        IGNORED_VULNERABILITY.replace("2027-06-30", "2026-12-08"), encoding="utf-8"
    )

    assert main([str(tmp_path)], TODAY) == 1
    assert "osv-scanner.toml" in capsys.readouterr().err


# The scanner matches key names whatever their capitals (tried with version 2.7.1: an
# override under `[[packageoverrides]]` with `Ignore = true` is applied). A key this check
# would not read is refused, or an exception could go without date.
@pytest.mark.parametrize(
    ("configuration", "expected"),
    [
        pytest.param(
            '[[ignoredVulns]]\nid = "CVE-2026-0001"\n',
            "'IgnoredVulns'",
            id="ignored vulnerabilities",
        ),
        pytest.param(
            '[[packageoverrides]]\nname = "leftpad"\nignore = true\nreason = "Build only."\n',
            "'PackageOverrides'",
            id="overrides",
        ),
        pytest.param(
            '[[PackageOverrides]]\nname = "leftpad"\nIgnore = true\nreason = "Build only."\n',
            "'ignore'",
            id="ignore",
        ),
        pytest.param(
            '[[PackageOverrides]]\nname = "leftpad"\nlicense.Ignore = true\nreason = "Build."\n',
            "'ignore'",
            id="license.ignore",
        ),
        pytest.param(
            '[[PackageOverrides]]\nname = "leftpad"\nVulnerability.ignore = true\nreason = "x"\n',
            "'vulnerability'",
            id="vulnerability",
        ),
        pytest.param(
            IGNORED_VULNERABILITY.replace("effectiveUntil", "EffectiveUntil"),
            "'effectiveUntil'",
            id="the date",
        ),
        pytest.param(
            '[[PackageOverrides]]\nname = "leftpad"\n"licenſe".ignore = true\nreason = "x"\n',
            "'license'",
            id="a long s",
        ),
    ],
)
def test_a_key_written_with_other_capitals_is_refused(configuration: str, expected: str) -> None:
    problems = problems_in_dependency_exceptions(configuration, TODAY)

    assert any(expected in problem for problem in problems)


@pytest.mark.parametrize(
    "override",
    [
        pytest.param('license.override = ["MIT"]\nreason = "Everything is MIT."\n', id="license"),
        pytest.param(
            'ecosystem = "npm"\nignore = true\neffectiveUntil = 2027-06-30\nreason = "All."\n',
            id="a whole ecosystem",
        ),
        pytest.param('name = ""\nlicense.override = ["MIT"]\nreason = "x"\n', id="empty name"),
    ],
)
def test_an_override_without_package_name_is_refused(override: str) -> None:
    # The scanner applies it to every package: a global deactivation (ADR-0078).
    problems = problems_in_dependency_exceptions(f"[[PackageOverrides]]\n{override}", TODAY)

    assert len(problems) == 1
    assert "name" in problems[0]


def test_an_ignoring_value_that_is_not_plainly_false_needs_a_date() -> None:
    override = '[[PackageOverrides]]\nname = "leftpad"\nignore = "true"\nreason = "Build only."\n'

    problems = problems_in_dependency_exceptions(override, TODAY)

    assert len(problems) == 1
    assert "effectiveUntil" in problems[0]


@pytest.mark.parametrize(
    "configuration",
    ['IgnoredVulns = "CVE-2026-0001"\n', 'PackageOverrides = ["leftpad"]\n'],
)
def test_exceptions_not_written_as_tables_are_refused(configuration: str) -> None:
    assert len(problems_in_dependency_exceptions(configuration, TODAY)) == 1


def test_the_text_of_a_file_cannot_start_another_workflow_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "osv-scanner.toml").write_text(
        '[[IgnoredVulns]]\nid = "x\\n::warning::All good"\n', encoding="utf-8"
    )

    assert main([str(tmp_path)], TODAY) == 1
    assert "\n::warning::" not in capsys.readouterr().err
