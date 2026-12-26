"""The parser and the dispatch of the operations command line (ADR-0074).

Every command that changes something takes `--operator` (the handle the person declares) and
`--reason` (mandatory), shows the environment and the target before it acts, and asks for
confirmation: typed on a terminal, or `--yes` for an automated run. `--dry-run` shows what the
service would decide and writes nothing. The commands read the settings once, at the start.
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.config import Settings, invalid_setting_names, load_settings
from app.core.database import DatabaseNotConfiguredError, create_database_engine
from app.core.logs import configure_logging
from app.core.operator import (
    InvalidOperatorContextError,
    OperatorContext,
    mask_email,
    operator_context,
)
from app.operations import accounts, files, jobs, operators, organizations
from app.operations.jobs import RETRY_WARNING
from app.operations.result import (
    REFUSED_EXIT_CODE,
    CommandResult,
    refused,
    render,
)
from app.platform.operators.api import OperatorRole, operator_address

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 500
CONFIRMATION_WORD = "yes"
# The commands that change something: exactly those that take `_add_write_options`; a test
# checks that each refuses to run without an operator and a reason.
CHANGING_COMMANDS = frozenset(
    {
        ("jobs", "retry"),
        ("jobs", "cancel"),
        ("accounts", "block"),
        ("accounts", "unblock"),
        ("accounts", "revoke-sessions"),
        ("accounts", "start-deletion"),
        ("operators", "create"),
        ("operators", "reset"),
    }
)


@dataclass(frozen=True)
class Invocation:
    """A parsed command: what it is, and whether it changes anything."""

    group: str
    command: str
    arguments: argparse.Namespace

    @property
    def changes_something(self) -> bool:
        return (self.group, self.command) in CHANGING_COMMANDS


def _limit(value: str) -> int:
    number = int(value)
    if not 1 <= number <= MAX_LIST_LIMIT:
        message = f"between 1 and {MAX_LIST_LIMIT}"
        raise argparse.ArgumentTypeError(message)
    return number


def _add_write_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--operator", required=True, help="who acts, as declared: a handle such as `ana.martin`"
    )
    parser.add_argument(
        "--reason",
        required=True,
        help="why, written in the audit log: no address, name or other personal data",
    )
    parser.add_argument("--yes", action="store_true", help="act without asking, for a script")
    parser.add_argument(
        "--dry-run", action="store_true", help="show what would happen and write nothing"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.operations",
        description=(
            "Operations commands (ADR-0074). Also: `python -m app.diagnostics`, "
            "`python -m app.check_configuration`, `python -m app.storage_check`."
        ),
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    groups = parser.add_subparsers(dest="group", required=True)

    job_group = groups.add_parser("jobs", help="the queue's failed and stalled jobs")
    job_commands = job_group.add_subparsers(dest="command", required=True)
    listing = job_commands.add_parser("list", help="list the failed and the stalled jobs")
    listing.add_argument("--failed", action="store_true", help="only the failed jobs")
    listing.add_argument("--stalled", action="store_true", help="only the stalled jobs")
    listing.add_argument("--limit", type=_limit, default=DEFAULT_LIST_LIMIT)
    show = job_commands.add_parser("show", help="show one job: its names, never its values")
    show.add_argument("job_id", type=int)
    for name, help_text in (
        ("retry", "queue a failed or stalled job again; a worker runs it later"),
        ("cancel", "cancel a job that has not started"),
    ):
        action = job_commands.add_parser(name, help=help_text)
        action.add_argument("job_id", type=int)
        _add_write_options(action)

    account_group = groups.add_parser("accounts", help="find an account, block it, delete it")
    account_commands = account_group.add_subparsers(dest="command", required=True)
    find = account_commands.add_parser(
        "find", help="show an account, its address masked, and its sign-in methods"
    )
    find.add_argument("--id", dest="account_id", type=uuid.UUID)
    find.add_argument("--email", dest="address")
    for name, help_text in (
        ("block", "make an active account unusable at once"),
        ("unblock", "give a blocked account its sign-in back"),
        ("revoke-sessions", "delete every session of the account"),
        ("start-deletion", "block the account and queue its deletion"),
    ):
        action = account_commands.add_parser(name, help=help_text)
        action.add_argument("account_id", type=uuid.UUID)
        _add_write_options(action)
        if name == "start-deletion":
            action.add_argument(
                "--language", help="the language of the confirmation email; the first enabled"
            )

    organization_group = groups.add_parser("organizations", help="read an organization")
    organization_commands = organization_group.add_subparsers(dest="command", required=True)
    members = organization_commands.add_parser("members", help="members and owners")
    members.add_argument("organization_id", type=uuid.UUID)

    file_group = groups.add_parser("files", help="the stored files")
    file_commands = file_group.add_subparsers(dest="command", required=True)
    file_commands.add_parser("reconcile", help="count the orphan objects; deletes nothing")

    operator_group = groups.add_parser("operators", help="the people who run the backoffice")
    operator_commands = operator_group.add_subparsers(dest="command", required=True)
    create = operator_commands.add_parser(
        "create", help="invite an operator: emails the link, shows the enrollment code once"
    )
    create.add_argument("--email", dest="address", required=True)
    create.add_argument("--name", dest="display_name", required=True, help="the name shown")
    create.add_argument("--role", required=True, choices=[role.value for role in OperatorRole])
    create.add_argument("--language", help="the language of the emails; the first enabled")
    _add_write_options(create)
    reset = operator_commands.add_parser(
        "reset", help="end everything an operator signs in with, and invite them again"
    )
    reset.add_argument("--email", dest="address", required=True)
    _add_write_options(reset)
    operator_commands.add_parser(
        "totp-code", help="development and tests: the current code of the fixed secret"
    )
    return parser


def invocation_of(arguments: argparse.Namespace) -> Invocation:
    return Invocation(arguments.group, arguments.command, arguments)


def plan_text(invocation: Invocation, settings: Settings) -> str:
    """The environment and the target, shown before a change (ADR-0074, point 5)."""
    if invocation.group == "operators":
        # An operator is named by address, and a host keeps this text: the address is masked, and
        # what is not an address is not shown at all.
        target = mask_email(operator_address(invocation.arguments.address) or "")
        if invocation.command == "create":
            target = f"{target} as {invocation.arguments.role}"
    else:
        target = next(
            (
                str(value)
                for name in ("account_id", "job_id")
                if (value := getattr(invocation.arguments, name, None)) is not None
            ),
            "-",
        )
    plan = (
        f"environment: {settings.environment.value}\n"
        f"action: {invocation.group} {invocation.command}\n"
        f"target: {target}\n"
        f"reason: {invocation.arguments.reason}"
    )
    # A retry may repeat an external effect: said before it runs, not after (ADR-0074, point 4).
    if (invocation.group, invocation.command) == ("jobs", "retry"):
        return f"{plan}\nwarning: {RETRY_WARNING}"
    return plan


def confirmation_refusal(
    invocation: Invocation, *, interactive: bool, answer: Callable[[], str]
) -> str | None:
    """Why the command must not go on, or `None` when it was confirmed or only previews."""
    if invocation.arguments.dry_run or invocation.arguments.yes:
        return None
    if not interactive:
        return "no terminal to confirm on: pass --yes to act, or --dry-run to preview"
    return None if answer().strip().lower() == CONFIRMATION_WORD else "not confirmed"


class UnknownCommandError(Exception):
    """The parser accepted a command that nothing here answers: a bug of this module."""


async def execute(
    invocation: Invocation, engine: AsyncEngine, settings: Settings, context: OperatorContext | None
) -> CommandResult:
    """Run one command on the engine: each has its own case.

    `operators totp-code`, which needs no engine, is answered by `run`.
    """
    if invocation.changes_something and context is None:
        return refused("this command needs an operator and a reason")
    match invocation.group:
        case "jobs":
            return await _jobs(invocation, engine, settings, context)
        case "accounts":
            return await _accounts(invocation, engine, settings, context)
        case "organizations":
            return await organizations.members(engine, invocation.arguments.organization_id)
        case "files":
            return await files.reconcile(engine, settings)
        case "operators":
            return await _operators(invocation, engine, settings, context)
        case _:
            raise UnknownCommandError(invocation.group)


async def _jobs(
    invocation: Invocation, engine: AsyncEngine, settings: Settings, context: OperatorContext | None
) -> CommandResult:
    arguments = invocation.arguments
    if settings.database_url is None:
        return refused("the database is not configured (APP_DATABASE_URL)")
    database_url = settings.database_url.get_secret_value()
    match (invocation.command, context):
        case ("list", _):
            both = not arguments.failed and not arguments.stalled
            return await jobs.list_failed_or_stalled(
                engine,
                failed=arguments.failed or both,
                stalled=arguments.stalled or both,
                limit=arguments.limit,
            )
        case ("show", _):
            return await jobs.show(engine, arguments.job_id)
        case ("retry", OperatorContext() as operator):
            return await jobs.retry(
                engine, database_url, arguments.job_id, operator, dry_run=arguments.dry_run
            )
        case ("cancel", OperatorContext() as operator):
            return await jobs.cancel(
                engine, database_url, arguments.job_id, operator, dry_run=arguments.dry_run
            )
        case _:
            raise UnknownCommandError(invocation.command)


async def _accounts(
    invocation: Invocation, engine: AsyncEngine, settings: Settings, context: OperatorContext | None
) -> CommandResult:
    arguments = invocation.arguments
    match (invocation.command, context):
        case ("find", _):
            return await accounts.find(
                engine, account_id=arguments.account_id, address=arguments.address
            )
        case ("block", OperatorContext() as operator):
            action = accounts.block
        case ("unblock", OperatorContext() as operator):
            action = accounts.unblock
        case ("revoke-sessions", OperatorContext() as operator):
            action = accounts.revoke
        case ("start-deletion", OperatorContext() as operator):
            language = arguments.language or settings.enabled_locales[0]
            if language not in settings.enabled_locales:
                return refused("the language is not one the application offers")
            return await accounts.start_deletion(
                engine,
                arguments.account_id,
                operator,
                language=language,
                public_url_is_set=settings.public_url is not None,
                dry_run=arguments.dry_run,
            )
        case _:
            raise UnknownCommandError(invocation.command)
    return await action(engine, arguments.account_id, operator, dry_run=arguments.dry_run)


async def _operators(
    invocation: Invocation, engine: AsyncEngine, settings: Settings, context: OperatorContext | None
) -> CommandResult:
    arguments = invocation.arguments
    match (invocation.command, context):
        case ("create", OperatorContext() as operator):
            return await operators.create(
                engine,
                settings,
                operator,
                address=arguments.address,
                display_name=arguments.display_name,
                role=OperatorRole(arguments.role),
                language=arguments.language,
                dry_run=arguments.dry_run,
            )
        case ("reset", OperatorContext() as operator):
            return await operators.reset(
                engine,
                settings,
                operator,
                address=arguments.address,
                dry_run=arguments.dry_run,
            )
        case _:
            raise UnknownCommandError(invocation.command)


async def run(
    invocation: Invocation, settings: Settings, context: OperatorContext | None
) -> CommandResult:
    if (invocation.group, invocation.command) == ("operators", "totp-code"):
        # The one command that needs no database, so it runs where none is configured.
        return operators.totp_code(settings, utc_now())
    engine = create_database_engine(settings)
    try:
        return await execute(invocation, engine, settings, context)
    finally:
        await engine.dispose()


def _prompt() -> str:
    sys.stderr.write(f"type `{CONFIRMATION_WORD}` to go on: ")
    sys.stderr.flush()
    return sys.stdin.readline()


def main(arguments: Sequence[str] | None = None) -> None:
    invocation = invocation_of(build_parser().parse_args(arguments))
    as_json = invocation.arguments.json
    try:
        settings = load_settings()
    except ValidationError as error:
        names = ", ".join(invalid_setting_names(error))
        sys.stdout.write(render(refused(f"the settings are invalid: {names}"), as_json=as_json))
        sys.exit(REFUSED_EXIT_CODE)
    configure_logging(settings.log_level)
    context: OperatorContext | None = None
    if invocation.changes_something:
        try:
            context = operator_context(
                invocation.arguments.operator, settings.environment, invocation.arguments.reason
            )
        except InvalidOperatorContextError as error:
            sys.stdout.write(render(refused(str(error)), as_json=as_json))
            sys.exit(REFUSED_EXIT_CODE)
        sys.stderr.write(plan_text(invocation, settings) + "\n")
        reason = confirmation_refusal(invocation, interactive=sys.stdin.isatty(), answer=_prompt)
        if reason is not None:
            sys.stdout.write(render(refused(reason), as_json=as_json))
            sys.exit(REFUSED_EXIT_CODE)
    try:
        result = asyncio.run(run(invocation, settings, context))
    except (DatabaseNotConfiguredError, SQLAlchemyError, OSError) as error:
        # Only the kind of failure: an error's text can name a host or hold a value.
        result = refused(
            f"the database is not configured or not reachable ({type(error).__name__})"
        )
    sys.stdout.write(render(result, as_json=as_json))
    sys.exit(result.exit_code)
