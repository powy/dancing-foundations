"""The configuration check: `python -m app.check_configuration` (ADR-0074, C09).

It reads the settings the way the application does and says what a production deployment must
still fix: a secret that is missing, a development value of the kinds it knows, an address that is not the
public one. It reads no database and writes nothing, and it prints a setting's name and whether
it is set, never its value. Exit code 0 when no check failed (warnings are printed and do not
fail), 1 when one failed or the settings are invalid, 2 on a wrong argument.
`--json` prints `{"ok", "environment", "checks": [{"name", "status", "detail"}]}`, a status being
`ok`, `warning` or `failed`.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Literal
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.core.config import Environment, Settings, invalid_setting_names, load_settings
from app.core.logs import configure_logging

FAILED_EXIT_CODE = 1
DEFAULT_APPLICATION_NAME = "Application"
DEVELOPMENT_EMAIL_SENDER = "noreply@localhost"
Status = Literal["ok", "warning", "failed"]


@dataclass(frozen=True)
class Finding:
    """One thing checked: its name (a setting, or a group), its status and what to do."""

    name: str
    status: Status
    detail: str


def _finding(name: str, ok: bool, problem: str, *, severity: Status = "failed") -> Finding:  # noqa: FBT001
    return Finding(name, "ok", "as expected") if ok else Finding(name, severity, problem)


def _is_a_backoffice_address(backoffice_url: str | None, public_url: str | None) -> bool:
    """Unset, or an https address on another host name than the public one (ADR-0114, rule 2).

    The public address serves an `/invite` page too, which would receive an operator's token.
    """
    if backoffice_url is None:
        return True
    host = urlsplit(backoffice_url).hostname
    is_public = public_url is not None and host == urlsplit(public_url).hostname
    return backoffice_url.startswith("https://") and not is_public


def configuration_findings(settings: Settings) -> tuple[Finding, ...]:
    """Every check of a production deployment, as plain findings; a pure function of the settings.

    In development and test the same checks run but a development value is a warning, since
    those environments are meant to hold them.
    """
    production = settings.environment is Environment.PRODUCTION
    severity: Status = "failed" if production else "warning"
    public_url = settings.public_url
    return (
        _finding("APP_ENVIRONMENT", production, "not `production`", severity="warning"),
        _finding("APP_DATABASE_URL", settings.database_url is not None, "not set"),
        _finding(
            "APP_MIGRATION_DATABASE_URL",
            settings.migration_database_url is not None,
            "not set: the migration step needs it",
            severity="warning",
        ),
        _finding(
            "APP_PUBLIC_URL",
            public_url is not None and public_url.startswith("https://"),
            "not set, or not an https address",
            severity=severity,
        ),
        _finding(
            "APP_BACKOFFICE_URL",
            _is_a_backoffice_address(settings.backoffice_url, public_url),
            "not an https address, or on the public host name: the backoffice has its own",
            severity=severity,
        ),
        _finding(
            "APP_OPERATOR_TOTP_KEY",
            settings.backoffice_url is None or settings.operator_totp_key is not None,
            "not set: the backoffice encrypts the operators' authenticator secrets with it",
            severity=severity,
        ),
        _finding(
            "APP_SESSION_COOKIE_SECURE",
            settings.session_cookie_secure,
            "false: the session cookie travels over plain HTTP",
            severity=severity,
        ),
        _finding(
            "APP_RATE_LIMIT_SECRET",
            settings.rate_limit_secret is not None,
            "not set: rate limiting needs its secret",
            severity=severity,
        ),
        _finding(
            "APP_EMAIL_SMTP_HOST",
            settings.email_provider == "resend" or settings.email_smtp_host is not None,
            "not set: no email can be sent",
            severity=severity,
        ),
        _finding(
            "APP_EMAIL_FROM_ADDRESS",
            settings.email_from_address != DEVELOPMENT_EMAIL_SENDER,
            "the development sender",
            severity=severity,
        ),
        _finding(
            "APP_APPLICATION_NAME",
            settings.application_name != DEFAULT_APPLICATION_NAME,
            "the default name: it appears in emails",
            severity="warning",
        ),
        _finding(
            "APP_STORAGE_DIRECTORY",
            settings.storage_directory is not None
            and settings.storage_signing_secret_bytes() is not None,
            "no storage configured: files cannot be uploaded",
            severity="warning",
        ),
        _finding(
            # Each flag has its own variable (ADR-0089): no `APP_ENABLED_FLAGS` exists to set.
            "FLAG_<NAME>",
            not settings.enabled_flags,
            "release flags are on: "
            + ", ".join(f"FLAG_{name.upper()}" for name in sorted(settings.enabled_flags)),
            severity="warning",
        ),
        _finding(
            "APP_OIDC_CLIENT_SECRET",
            settings.oidc_issuer is None or settings.oidc_client_secret is not None,
            "an identity provider is named but its client secret is not set",
        ),
    )


def parse_arguments(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.check_configuration",
        description="Check the production configuration: secrets present, no demo values.",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    return parser.parse_args(arguments)


def render(settings: Settings, findings: tuple[Finding, ...], *, as_json: bool) -> str:
    ok = all(finding.status != "failed" for finding in findings)
    if as_json:
        document = {
            "ok": ok,
            "environment": settings.environment.value,
            "checks": [asdict(finding) for finding in findings],
        }
        return json.dumps(document) + "\n"
    lines = [f"environment: {settings.environment.value}"]
    lines += [f"{finding.status:<8}{finding.name}: {finding.detail}" for finding in findings]
    return "\n".join(lines) + "\n"


def main(arguments: Sequence[str] | None = None) -> None:
    parsed = parse_arguments(arguments)
    try:
        settings = load_settings()
    except ValidationError as error:
        names = invalid_setting_names(error)
        message = f"the settings are invalid: {', '.join(names)}"
        sys.stdout.write(
            json.dumps({"ok": False, "error": message}) + "\n" if parsed.json else message + "\n"
        )
        sys.exit(FAILED_EXIT_CODE)
    configure_logging(settings.log_level)
    findings = configuration_findings(settings)
    sys.stdout.write(render(settings, findings, as_json=parsed.json))
    if any(finding.status == "failed" for finding in findings):
        sys.exit(FAILED_EXIT_CODE)


if __name__ == "__main__":
    main()
