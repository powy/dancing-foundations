"""`docs/limits.md` names every setting that is a limit, and gives each limit its real default.

A default is written as a person reads it (`1 GiB`, `30 attempts in 15 minutes`) and compared, as a
number, with the setting's default in `contract/settings.md` or with the constant the line names.
"""

import datetime as dt
import importlib
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

HEADER = "| Limit | For whom | Default | Set by | When it is reached |"
SETTING_ROW = re.compile(r"^\| `([A-Z0-9_]+)` \| \w+ \| `([^`]*)` \|", re.MULTILINE)
SETTING_NAME = re.compile(r"`([A-Z0-9_]+)`(?! in )")
CONSTANT = re.compile(r"`([^`]+)` in `([^`]+)`")
# `NAME`, or `NAME["key"].attribute` for a limit held in a table of them.
CONSTANT_EXPRESSION = re.compile(r'(\w+)(?:\["(\w+)"\]\.(\w+))?')
# Whole numbers only: a decimal one is not read, so its line fails.
QUANTITY = re.compile(r"(?<![\d.,])([\d,]+) ([A-Za-z]+)")
# Any other unit (`characters`, `attempts`) counts one by one.
UNIT_SIZES = {
    "minutes": 60,
    "hour": 3600,
    "hours": 3600,
    "days": 86400,
    "MiB": 1024**2,
    "GiB": 1024**3,
}

# The settings that limit nothing a person, a client or an operator meets. A new setting goes here
# or in the document: the test fails until one of the two is chosen.
NOT_LIMITS = frozenset(
    {
        # What the process is, where it listens and what it connects to.
        "APP_ENVIRONMENT",
        "APP_DATABASE_URL",
        "APP_MIGRATION_DATABASE_URL",
        "APP_DATABASE_APPLICATION_ROLE",
        "APP_HOST",
        "APP_PORT",
        "APP_TRUSTED_PROXY_ADDRESSES",
        "ENABLED_LOCALES",
        "APP_EMAIL_SMTP_HOST",
        "APP_EMAIL_SMTP_PORT",
        "APP_EMAIL_PROVIDER",
        "APP_EMAIL_RESEND_API_KEY",
        "APP_EMAIL_RESEND_BASE_URL",
        "APP_EMAIL_RESEND_WEBHOOK_SECRETS",
        "APP_EMAIL_FROM_ADDRESS",
        "APP_SESSION_COOKIE_NAME",
        "APP_SESSION_COOKIE_SECURE",
        "APP_BEARER_SESSIONS_ENABLED",
        "APP_PUBLIC_URL",
        "APP_BACKOFFICE_URL",
        "APP_OPERATOR_FIXED_TOTP_SECRET",
        "APP_OPERATOR_TOTP_KEY",
        "APP_APPLICATION_NAME",
        "APP_TERMS_VERSION",
        "APP_RATE_LIMIT_SECRET",
        "APP_OIDC_ISSUER",
        "APP_OIDC_CLIENT_ID",
        "APP_OIDC_CLIENT_SECRET",
        "APP_FRONTEND_DIRECTORY",
        "APP_STORAGE_DIRECTORY",
        "APP_STORAGE_SIGNING_SECRET",
        "APP_STORAGE_S3_BUCKET",
        "APP_STORAGE_S3_ENDPOINT",
        "APP_STORAGE_S3_REGION",
        "APP_STORAGE_S3_ACCESS_KEY_ID",
        "APP_STORAGE_S3_SECRET_ACCESS_KEY",
        "APP_LOG_LEVEL",
        "OTEL_SERVICE_NAME",
        "OTEL_TRACES_SAMPLER",
        "OTEL_TRACES_SAMPLER_ARG",
        "OTEL_EXPORTER_OTLP_ENDPOINT",
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
        # The capacity and the technical timeouts of a process.
        "APP_DATABASE_POOL_SIZE",
        "APP_DATABASE_MAX_OVERFLOW",
        "APP_DATABASE_POOL_TIMEOUT_SECONDS",
        "APP_DATABASE_POOL_RECYCLE_SECONDS",
        "APP_READINESS_TIMEOUT_SECONDS",
        "APP_KEEP_ALIVE_TIMEOUT_SECONDS",
        "APP_SHUTDOWN_DRAIN_SECONDS",
        "APP_SHUTDOWN_TIMEOUT_SECONDS",
        "APP_PLATFORM_GRACE_PERIOD_SECONDS",
        "APP_EMAIL_SMTP_TIMEOUT_SECONDS",
        "APP_EMAIL_RESEND_TIMEOUT_SECONDS",
        "APP_RATE_LIMIT_TIMEOUT_SECONDS",
        "APP_OIDC_TIMEOUT_SECONDS",
        "APP_ARGON2_MEMORY_KIB",
        "APP_ARGON2_TIME_COST",
        "APP_ARGON2_PARALLELISM",
        "APP_ARGON2_MEMORY_BUDGET_MIB",
        "APP_ARGON2_PROCESSES",
    }
)


@dataclass(frozen=True)
class Limit:
    """One line of the document: what it limits, its default and what sets it, as written."""

    name: str
    default: str
    set_by: str


@pytest.fixture
def limits(repository_root: Path) -> list[Limit]:
    text = (repository_root / "docs" / "limits.md").read_text(encoding="utf-8")
    found: list[Limit] = []
    for table in text.split(HEADER)[1:]:
        # The end of the header's line, the line of dashes, then the limits up to a blank line.
        for line in table.split("\n\n")[0].splitlines()[2:]:
            name, _who, default, set_by, _reached = line.strip("| ").split(" | ")
            found.append(Limit(name, default, set_by))
    rows = [line for line in text.splitlines() if line.lstrip().startswith("|")]
    # Each table has two more lines: its header and its line of dashes.
    assert len(rows) == len(found) + 2 * text.count(HEADER), "a line of a table was not read"
    return found


@pytest.fixture
def setting_defaults(repository_root: Path) -> dict[str, str]:
    text = (repository_root / "contract" / "settings.md").read_text(encoding="utf-8")
    section = text.split("## Environment variables\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("|")][2:]
    found = SETTING_ROW.findall(section)
    assert len(found) == len(rows), "a setting's line was not read"
    return dict(found)


def quantities(default: str) -> list[float]:
    """`30 attempts in 15 minutes` as `[30, 900]`: each number times the size of its unit."""
    return [
        int(number.replace(",", "")) * UNIT_SIZES.get(unit, 1)
        for number, unit in QUANTITY.findall(default)
    ]


def constant_value(expression: str, path: str, repository_root: Path) -> float:
    """The value of a constant of the code: a number, or a duration in seconds."""
    file = repository_root / path
    assert file.is_file(), f"{path} is not a file"
    match = CONSTANT_EXPRESSION.fullmatch(expression)
    assert match is not None, f"{expression} is not the name of a constant"
    name, key, attribute = match.groups()
    if file.suffix == ".tsx":
        source = file.read_text(encoding="utf-8")
        [number] = re.findall(rf"^export const {name} = (\d+);$", source, re.MULTILINE)
        return float(number)
    module = path.partition("/src/")[2].removesuffix(".py").replace("/", ".")
    value = getattr(importlib.import_module(module), name)
    if key is not None:
        value = getattr(value[key], attribute)
    return value.total_seconds() if isinstance(value, dt.timedelta) else float(value)


def test_every_setting_that_is_a_limit_is_in_the_document_and_no_other(
    limits: list[Limit], setting_defaults: dict[str, str]
) -> None:
    named = {name for limit in limits for name in SETTING_NAME.findall(limit.set_by)}

    assert setting_defaults.keys() >= NOT_LIMITS, "in NOT_LIMITS but no longer a setting"
    limiting = setting_defaults.keys() - NOT_LIMITS
    assert limiting - named == set(), "a setting is neither in docs/limits.md nor in NOT_LIMITS"
    assert named - limiting == set(), "in docs/limits.md, but in NOT_LIMITS or no longer a setting"


def test_each_default_is_the_one_of_its_setting_or_constant(
    limits: list[Limit], setting_defaults: dict[str, str], repository_root: Path
) -> None:
    written = {limit.name: quantities(limit.default) for limit in limits}
    real = {
        limit.name: [float(setting_defaults[name]) for name in SETTING_NAME.findall(limit.set_by)]
        + [
            constant_value(expression, path, repository_root)
            for expression, path in CONSTANT.findall(limit.set_by)
        ]
        for limit in limits
    }

    assert len(written) == len(limits), "two lines have the same name"
    assert all(real.values()), "a line names neither a setting nor a constant"
    assert written == real
