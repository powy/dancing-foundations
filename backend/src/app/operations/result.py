"""What a command returns, and how it is written: text for a person, one JSON object with `--json`.

The exit codes are the same for every command (ADR-0074, point 6): `0` when it did what was
asked, or showed what it would (`--dry-run`); `1` when it refused or could not (an unknown
target, a state that forbids it, no confirmation, no database); `2` on a wrong argument.
"""

import datetime as dt
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

DONE_EXIT_CODE = 0
REFUSED_EXIT_CODE = 1
USAGE_EXIT_CODE = 2


@dataclass(frozen=True)
class CommandResult:
    """The exit code, the JSON document and the lines a person reads."""

    exit_code: int
    document: Mapping[str, Any]
    lines: tuple[str, ...]


def refused(reason: str) -> CommandResult:
    """A command that did nothing, and why."""
    return CommandResult(REFUSED_EXIT_CODE, {"ok": False, "error": reason}, (f"refused: {reason}",))


def _json_default(value: object) -> str:
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, uuid.UUID):
        return str(value)
    message = f"not serializable: {type(value).__name__}"
    raise TypeError(message)


def render(result: CommandResult, *, as_json: bool) -> str:
    """The text printed on the standard output, ending with a line break."""
    if as_json:
        return json.dumps(result.document, default=_json_default, sort_keys=True) + "\n"
    return "\n".join(result.lines) + "\n"


def instant_text(value: dt.datetime | None) -> str:
    """An instant as the contract writes it, or a dash."""
    if value is None:
        return "-"
    return _json_default(value)
