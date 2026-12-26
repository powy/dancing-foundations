"""The operations command line without a database: its rules, its parser and its reports (ADR-0074)."""

import asyncio
import base64
import datetime as dt
import json
import subprocess
import sys
import uuid
from typing import cast

import pytest
from procrastinate.exceptions import ConnectorException
from psycopg import OperationalError
from psycopg.errors import RaiseException
from pydantic import SecretStr, ValidationError

from app.check_configuration import configuration_findings
from app.check_configuration import render as render_findings
from app.core.config import Environment, Settings
from app.core.operator import InvalidOperatorContextError, mask_email, operator_context
from app.diagnostics import Check, _attempt
from app.diagnostics import render as render_report
from app.diagnostics import run as run_report
from app.operations.cli import (
    CHANGING_COMMANDS,
    Invocation,
    build_parser,
    confirmation_refusal,
    plan_text,
)
from app.operations.operators import totp_code
from app.operations.result import CommandResult, refused, render
from app.platform.audit.api import AUDIT_ACTIONS, OperationDetails, operation_details
from app.platform.tasks.administration import (
    JobDetail,
    JobNotAllowed,
    QueueManager,
    cancel_refusal,
    retry_job,
    retry_refusal,
)
from app.platform.tasks.status import JobStatus, JobView

NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.UTC)
SOMEONE = uuid.UUID("018f0000-0000-7000-8000-000000000001")
OPERATOR_ARGUMENTS = ["--operator", "ana.martin", "--reason", "a user asked"]


def job(
    status: JobStatus, *, stalled: bool = False, task: str = "platform.accounts.delete_account"
) -> JobDetail:
    return JobDetail(
        view=JobView("7", status, stalled, NOW),
        task=task,
        queue="default",
        attempts=1,
        abort_requested=False,
        scheduled_at=NOW,
        argument_names=("account_id",),
    )


def parse(*arguments: str) -> Invocation:
    parsed = build_parser().parse_args(list(arguments))
    return Invocation(parsed.group, parsed.command, parsed)


def test_an_address_is_masked_to_its_first_letter_and_its_domain() -> None:
    assert mask_email("alice@example.org") == "a***@example.org"
    assert mask_email("not an address") == "***"


def test_the_operator_context_refuses_a_name_that_is_not_a_handle_and_a_short_reason() -> None:
    context = operator_context("ana.martin", Environment.PRODUCTION, "  a user asked  ")

    assert (context.operator, context.reason) == ("ana.martin", "a user asked")
    for operator, reason in (
        ("Ana Martin", "a user asked"),
        ("ana@example.org", "a user asked"),
        ("ana", "no"),
        ("ana", "x" * 501),
    ):
        with pytest.raises(InvalidOperatorContextError):
            operator_context(operator, Environment.TEST, reason)


def test_every_operations_action_is_hidden_from_customers_and_takes_the_operation_details() -> None:
    operations = {code: action for code, action in AUDIT_ACTIONS.items() if code.startswith("ops.")}

    assert set(operations) == {
        "ops.account_blocked",
        "ops.account_unblocked",
        "ops.sessions_revoked",
        "ops.account_deletion_started",
        "ops.job_retry_requested",
        "ops.job_cancel_requested",
        "ops.operator_invited",
        "ops.operator_access_reset",
    }
    assert all(not action.customer_visible for action in operations.values())
    assert all(issubclass(action.details, OperationDetails) for action in operations.values())


def test_the_operation_details_say_who_declared_acting_where_and_why_and_nothing_more() -> None:
    context = operator_context("ana.martin", Environment.PRODUCTION, "a user asked")

    assert operation_details(context).model_dump() == {
        "operator": "ana.martin",
        "identity": "declared",
        "environment": "production",
        "reason": "a user asked",
    }
    with pytest.raises(ValidationError):
        OperationDetails(
            operator="ana",
            identity="declared",
            environment="test",
            reason="because",
            email="a@b.c",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        OperationDetails(operator="ana", identity="declared", environment="test", reason="no")


@pytest.mark.parametrize(
    "arguments",
    [
        ["accounts", "block", str(SOMEONE)],
        ["accounts", "block", str(SOMEONE), "--operator", "ana"],
        ["jobs", "retry", "7", "--reason", "a user asked"],
    ],
)
def test_a_command_that_changes_something_requires_an_operator_and_a_reason(
    arguments: list[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        build_parser().parse_args(arguments)

    assert stopped.value.code == 2


def test_only_the_commands_that_change_something_ask_for_confirmation() -> None:
    assert parse("accounts", "block", str(SOMEONE), *OPERATOR_ARGUMENTS).changes_something
    assert parse("jobs", "cancel", "7", *OPERATOR_ARGUMENTS).changes_something
    assert not parse("accounts", "find", "--id", str(SOMEONE)).changes_something
    assert not parse("jobs", "list").changes_something
    assert not parse("organizations", "members", str(SOMEONE)).changes_something


def test_a_change_is_confirmed_on_a_terminal_by_typing_yes_or_by_yes_and_never_without_one() -> (
    None
):
    block = parse("accounts", "block", str(SOMEONE), *OPERATOR_ARGUMENTS)
    scripted = parse("accounts", "block", str(SOMEONE), *OPERATOR_ARGUMENTS, "--yes")
    preview = parse("accounts", "block", str(SOMEONE), *OPERATOR_ARGUMENTS, "--dry-run")

    assert confirmation_refusal(block, interactive=True, answer=lambda: "yes\n") is None
    assert confirmation_refusal(block, interactive=True, answer=lambda: "y") == "not confirmed"
    assert confirmation_refusal(block, interactive=False, answer=lambda: "yes") is not None
    assert confirmation_refusal(scripted, interactive=False, answer=lambda: "") is None
    assert confirmation_refusal(preview, interactive=False, answer=lambda: "") is None


def test_the_plan_names_the_environment_the_action_the_target_and_the_reason() -> None:
    plan = plan_text(
        parse("accounts", "block", str(SOMEONE), *OPERATOR_ARGUMENTS),
        Settings(environment=Environment.PRODUCTION),
    )

    assert plan.splitlines() == [
        "environment: production",
        "action: accounts block",
        f"target: {SOMEONE}",
        "reason: a user asked",
    ]


INVITED = ["--email", "lea@example.org", "--name", "Léa", "--role", "lead"]


def test_the_plan_of_a_new_operator_shows_the_role_and_a_masked_address() -> None:
    plan = plan_text(
        parse("operators", "create", *INVITED, *OPERATOR_ARGUMENTS),
        Settings(environment=Environment.PRODUCTION),
    )

    assert plan.splitlines() == [
        "environment: production",
        "action: operators create",
        "target: l***@example.org as lead",
        "reason: a user asked",
    ]


def test_the_plan_of_a_new_operator_never_shows_an_address_that_is_not_one() -> None:
    plan = plan_text(
        parse(
            "operators", "create", "--email", "x@y\ntarget: z", *INVITED[2:], *OPERATOR_ARGUMENTS
        ),
        Settings(environment=Environment.PRODUCTION),
    )

    assert plan.splitlines()[2:] == ["target: *** as lead", "reason: a user asked"]


@pytest.mark.parametrize(
    "arguments",
    [
        INVITED,
        [*INVITED[:4], "--role", "admin", *OPERATOR_ARGUMENTS],
        [*INVITED[2:], *OPERATOR_ARGUMENTS],
        [*INVITED[:2], *INVITED[4:], *OPERATOR_ARGUMENTS],
    ],
    ids=["no operator or reason", "an unknown role", "no address", "no name"],
)
def test_a_new_operator_needs_an_address_a_name_a_known_role_an_operator_and_a_reason(
    arguments: list[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        parse("operators", "create", *arguments)

    assert stopped.value.code == 2


def test_the_plan_of_a_reset_shows_a_masked_address() -> None:
    plan = plan_text(
        parse("operators", "reset", "--email", "lea@example.org", *OPERATOR_ARGUMENTS),
        Settings(environment=Environment.PRODUCTION),
    )

    assert plan.splitlines() == [
        "environment: production",
        "action: operators reset",
        "target: l***@example.org",
        "reason: a user asked",
    ]


@pytest.mark.parametrize(
    "arguments",
    [OPERATOR_ARGUMENTS, ["--email", "lea@example.org"]],
    ids=["no address", "no operator or reason"],
)
def test_a_reset_needs_an_address_an_operator_and_a_reason(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        parse("operators", "reset", *arguments)

    assert stopped.value.code == 2


PUBLISHED_KEY = base64.b32encode(b"12345678901234567890").decode("ascii")


@pytest.mark.req("CASE-OPS-006")
def test_the_code_of_the_fixed_secret_is_printed_for_a_person_and_as_json() -> None:
    settings = Settings(
        environment=Environment.DEVELOPMENT, operator_fixed_totp_secret=SecretStr(PUBLISHED_KEY)
    )

    result = totp_code(settings, dt.datetime.fromtimestamp(59, dt.UTC))

    # The code RFC 6238's secret has at 59 seconds, cut to six digits.
    assert result.exit_code == 0
    assert json.loads(render(result, as_json=True)) == {"ok": True, "code": "287082"}
    assert render(result, as_json=False) == "287082\n"


@pytest.mark.req("CASE-OPS-006")
@pytest.mark.parametrize("environment", list(Environment))
def test_without_the_fixed_secret_no_code_is_printed(environment: Environment) -> None:
    result = totp_code(Settings(environment=environment), NOW)

    assert result.exit_code == 1
    assert "APP_OPERATOR_FIXED_TOTP_SECRET" in result.document["error"]


def test_a_retry_is_allowed_for_a_failed_or_stalled_job_and_a_cancel_for_a_waiting_one() -> None:
    assert retry_refusal(job(JobStatus.FAILED)) is None
    assert retry_refusal(job(JobStatus.RUNNING, stalled=True)) is None
    assert retry_refusal(job(JobStatus.RUNNING)) is not None
    assert retry_refusal(job(JobStatus.PENDING)) is not None
    assert retry_refusal(job(JobStatus.SUCCEEDED)) is not None
    assert retry_refusal(job(JobStatus.CANCELED)) is not None
    assert cancel_refusal(job(JobStatus.PENDING)) is None
    assert all(
        cancel_refusal(job(status)) for status in JobStatus if status is not JobStatus.PENDING
    )


FINAL_FAILURES = [
    ("platform.email.send", "a failed email cannot be sent again"),
    ("platform.accounts.generate_data_export", "a failed export cannot be resumed"),
]


@pytest.mark.parametrize(("task", "reason"), FINAL_FAILURES)
def test_a_failed_job_whose_task_ended_its_work_is_refused_with_the_reason_of_the_task(
    task: str, reason: str
) -> None:
    refusal = retry_refusal(job(JobStatus.FAILED, task=task))

    assert refusal is not None
    assert reason in refusal


@pytest.mark.parametrize(("task", "_reason"), FINAL_FAILURES)
def test_a_stalled_job_of_such_a_task_is_retried_since_it_has_not_failed(
    task: str, _reason: str
) -> None:
    assert retry_refusal(job(JobStatus.RUNNING, stalled=True, task=task)) is None


def tasks_known_after_importing(module: str) -> set[str]:
    """The tasks a process of its own knows once it has imported `module`, and nothing else."""
    program = (
        f"import {module}\nfrom app.platform.tasks.queue import app\nprint('\\n'.join(app.tasks))"
    )
    finished = subprocess.run(  # noqa: S603 - this interpreter, a program written here
        [sys.executable, "-c", program], capture_output=True, text=True, check=True
    )
    return set(finished.stdout.split())


def test_the_command_line_knows_every_task_the_worker_runs() -> None:
    """A task it does not know could not tell it that its failure is final."""
    assert tasks_known_after_importing("app.worker") <= tasks_known_after_importing(
        "app.operations.cli"
    )


class RaisingManager:
    """A stand-in for the engine's manager whose retry fails as the connector reports it."""

    def __init__(self, cause: Exception) -> None:
        self.cause = cause

    async def retry_job_by_id_async(self, _job_id: int, _retry_at: dt.datetime) -> None:
        raise ConnectorException from self.cause


def test_a_retry_the_engine_refuses_is_returned_and_an_outage_is_raised() -> None:
    refusing = cast("QueueManager", RaisingManager(RaiseException("invalid status to retry")))
    unreachable = cast("QueueManager", RaisingManager(OperationalError("connection lost")))

    refusal = asyncio.run(retry_job(refusing, job(JobStatus.FAILED), NOW))

    assert isinstance(refusal, JobNotAllowed)
    with pytest.raises(ConnectorException):
        asyncio.run(retry_job(unreachable, job(JobStatus.FAILED), NOW))


def test_a_result_is_written_as_lines_or_as_one_json_object_with_the_contract_instants() -> None:
    result = CommandResult(0, {"ok": True, "at": NOW, "id": SOMEONE}, ("done",))

    assert render(result, as_json=False) == "done\n"
    assert json.loads(render(result, as_json=True)) == {
        "ok": True,
        "at": "2026-12-22T12:00:00.000000Z",
        "id": str(SOMEONE),
    }
    assert refused("no such job").exit_code == 1


def production_settings(**values: object) -> Settings:
    """Production settings with nothing read from the environment, unless a test gives it."""
    bare: dict[str, object] = {
        "database_url": None,
        "migration_database_url": None,
        "public_url": None,
        "backoffice_url": None,
        "rate_limit_secret": None,
        "email_smtp_host": None,
        "email_from_address": "noreply@localhost",
        "application_name": "Application",
        "storage_directory": None,
    }
    return Settings(environment=Environment.PRODUCTION, **{**bare, **values})  # type: ignore[arg-type]


def names_with(status: str, settings: Settings) -> set[str]:
    return {
        finding.name for finding in configuration_findings(settings) if finding.status == status
    }


def test_a_bare_production_configuration_fails_on_what_production_needs() -> None:
    failed = names_with("failed", production_settings())

    assert {
        "APP_DATABASE_URL",
        "APP_PUBLIC_URL",
        "APP_RATE_LIMIT_SECRET",
        "APP_EMAIL_SMTP_HOST",
        "APP_EMAIL_FROM_ADDRESS",
    } <= failed


def test_a_complete_production_configuration_has_no_failure() -> None:
    settings = production_settings(
        database_url=SecretStr("postgresql+psycopg://u:p@db/dancing"),
        migration_database_url=SecretStr("postgresql+psycopg://o:p@db/dancing"),
        public_url="https://app.example.org",
        rate_limit_secret=SecretStr("x" * 32),
        email_smtp_host="smtp.example.org",
        email_from_address="hello@example.org",
        application_name="Dancing",
    )

    assert not names_with("failed", settings)


def test_a_production_configuration_that_sends_through_resend_needs_no_mail_server() -> None:
    settings = production_settings(
        email_provider="resend", email_resend_api_key=SecretStr("a-key-of-the-provider")
    )

    assert "APP_EMAIL_SMTP_HOST" in names_with("ok", settings)


@pytest.mark.parametrize(
    ("address", "key", "failed"),
    [
        (None, None, False),
        ("https://admin.example.org", None, True),
        ("https://admin.example.org", SecretStr("A" * 43 + "="), False),
    ],
)
def test_a_deployment_with_a_backoffice_needs_the_key_of_the_authenticator_secrets(
    address: str | None, key: SecretStr | None, failed: bool
) -> None:
    settings = production_settings(backoffice_url=address, operator_totp_key=key)

    assert ("APP_OPERATOR_TOTP_KEY" in names_with("failed", settings)) is failed


@pytest.mark.parametrize(
    ("address", "failed"),
    [(None, False), ("https://admin.example.org", False), ("http://admin.example.org", True)],
)
def test_the_backoffice_address_is_optional_and_an_https_one_in_production(
    address: str | None,
    failed: bool,  # noqa: FBT001 - a parameter of the test
) -> None:
    found = names_with("failed", production_settings(backoffice_url=address))

    assert ("APP_BACKOFFICE_URL" in found) is failed


@pytest.mark.parametrize(
    ("address", "failed"),
    [
        ("https://app.example.org", True),
        ("https://APP.example.org:8443", True),
        ("https://admin.example.org", False),
    ],
)
def test_the_backoffice_has_a_host_of_its_own_in_production(
    address: str,
    failed: bool,  # noqa: FBT001 - a parameter of the test
) -> None:
    settings = production_settings(
        public_url="https://app.example.org",
        backoffice_url=address,
    )

    assert ("APP_BACKOFFICE_URL" in names_with("failed", settings)) is failed


def test_the_same_development_values_are_only_warnings_outside_production() -> None:
    settings = production_settings().model_copy(update={"environment": Environment.DEVELOPMENT})

    assert names_with("failed", settings) == {"APP_DATABASE_URL"}
    assert {"APP_PUBLIC_URL", "APP_RATE_LIMIT_SECRET"} <= names_with("warning", settings)


def test_the_configuration_report_names_settings_and_never_prints_a_secret() -> None:
    settings = production_settings(
        database_url=SecretStr("postgresql+psycopg://user:hunter2@db/dancing"),
        rate_limit_secret=SecretStr("s3cr3t-value-of-the-limiter"),
    )

    for as_json in (False, True):
        report = render_findings(settings, configuration_findings(settings), as_json=as_json)
        assert "hunter2" not in report
        assert "s3cr3t" not in report
    document = json.loads(render_findings(settings, configuration_findings(settings), as_json=True))
    assert set(document) == {"ok", "environment", "checks"}
    assert document["ok"] is False


@pytest.mark.parametrize(("group", "command"), sorted(CHANGING_COMMANDS))
def test_each_command_listed_as_changing_something_refuses_to_parse_without_an_operator(
    group: str, command: str
) -> None:
    target = "7" if group == "jobs" else str(SOMEONE)

    with pytest.raises(SystemExit) as stopped:
        build_parser().parse_args([group, command, target])

    assert stopped.value.code == 2


def test_the_plan_of_a_retry_warns_before_acting_that_an_effect_may_repeat() -> None:
    plan = plan_text(
        parse("jobs", "retry", "7", *OPERATOR_ARGUMENTS), Settings(environment=Environment.TEST)
    )

    assert "second email" in plan
    assert "second email" not in plan_text(
        parse("jobs", "cancel", "7", *OPERATOR_ARGUMENTS), Settings(environment=Environment.TEST)
    )


def test_a_check_that_fails_or_takes_too_long_is_reported_and_the_others_still_run() -> None:
    async def raises() -> Check:
        message = "secret-value in the message"
        raise ConnectionError(message)

    async def hangs() -> Check:
        await asyncio.sleep(10)
        return Check("hangs", "ok", "never")

    async def fine() -> Check:
        return Check("fine", "ok", "answers")

    async def run_all() -> tuple[Check, ...]:
        return (
            await _attempt("raises", 1.0, raises),
            await _attempt("hangs", 0.05, hangs),
            await _attempt("fine", 1.0, fine),
        )

    raised, hung, answered = asyncio.run(run_all())

    assert (raised.status, raised.detail) == ("failed", "ConnectionError")
    assert hung.status == "failed"
    assert "0.05" in hung.detail
    assert answered.status == "ok"


def test_the_report_is_not_ok_when_one_check_failed_and_a_warning_alone_keeps_it_ok() -> None:
    settings = Settings(environment=Environment.TEST)
    warning = Check("queue", "warning", "1 failed")
    failed = Check("database", "failed", "OperationalError")

    assert json.loads(render_report(settings, [warning], as_json=True))["ok"] is True
    assert json.loads(render_report(settings, [warning, failed], as_json=True))["ok"] is False


def test_a_report_with_no_database_still_names_every_check(
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = Settings(environment=Environment.TEST, database_url=None)

    exit_code = asyncio.run(run_report(settings, as_json=True))

    names = [check["name"] for check in json.loads(capsys.readouterr().out)["checks"]]
    assert exit_code == 1
    assert names == [
        "database",
        "migrations",
        "queue",
        "email_outbox",
        "orphan_objects",
        "recent_failures",
    ]


def test_a_release_flag_left_on_is_named_by_the_variable_that_turns_it_off() -> None:
    settings = production_settings().model_copy(update={"enabled_flags": frozenset({"sign_up"})})

    flags = [finding for finding in configuration_findings(settings) if "flag" in finding.detail]

    assert [(finding.name, finding.status) for finding in flags] == [("FLAG_<NAME>", "warning")]
    assert "FLAG_SIGN_UP" in flags[0].detail
