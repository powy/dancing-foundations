"""The root Ruff configuration reports each rule the decision records rely on (ADR-0013).

Each case is a small piece of code holding one deliberate fault, linted as if it were a
file of the repository; the test names the rule codes Ruff must report on it, and no other.
A rule that stops reporting (removed from the selection, renamed by an upgrade, ignored
for a path by mistake) fails here. The base families have one fault each too, and code
exactly at the complexity and argument limits must report nothing: moving a limit either
way fails here.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE_FILE = "scripts/src/repo_checks/example.py"
TEST_FILE = "scripts/tests/test_example.py"
BACKEND_FILE = "backend/src/app/core/example.py"
PLATFORM_API_FILE = "backend/src/app/platform/accounts/api.py"
PLATFORM_SERVICE_FILE = "backend/src/app/platform/accounts/service.py"
CLOCK_HELPER_FILE = "backend/src/app/core/clock.py"
IDENTIFIER_HELPER_FILE = "backend/src/app/core/identifiers.py"
SETTINGS_FILE = "backend/src/app/core/config.py"


def branches(count: int) -> str:
    """Return `count` `if` statements: a function holding them has a complexity of count + 1."""
    return "\n".join(
        f'    if number == {value}:\n        return "{value}"' for value in range(count)
    )


FAULTY_CODE = [
    pytest.param(
        "import time\n\n\nasync def wait_one_second() -> None:\n    time.sleep(1)\n",
        {"ASYNC251"},
        id="blocking call in async code (ADR-0009)",
    ),
    pytest.param(
        "def parse_number(text: str) -> int:\n"
        "    try:\n        return int(text)\n    except:\n        return 0\n",
        {"E722"},
        id="bare except (ADR-0091)",
    ),
    pytest.param(
        "def parse_number(text: str) -> int:\n"
        "    try:\n        return int(text)\n    except Exception:\n        return 0\n",
        {"BLE001"},
        id="catch-all except (ADR-0091)",
    ),
    pytest.param(
        "def check_number(text: str) -> None:\n"
        "    try:\n        int(text)\n    except ValueError:\n        pass\n",
        {"S110"},
        id="silent except, even for a named exception (ADR-0091)",
    ),
    pytest.param(
        "def count_numbers(texts: list[str]) -> int:\n"
        "    count = 0\n"
        "    for text in texts:\n"
        "        try:\n            int(text)\n        except ValueError:\n            continue\n"
        "        count += 1\n"
        "    return count\n",
        {"S112"},
        id="silent except in a loop, even for a named exception (ADR-0091)",
    ),
    pytest.param(
        'def refuse() -> None:\n    raise Exception("refused")\n',
        {"TRY002"},
        id="plain Exception raised (ADR-0091)",
    ),
    pytest.param(
        "def evaluate(expression: str) -> object:\n    return eval(expression)\n",
        {"S307"},
        id="dangerous pattern (ADR-0078)",
    ),
    pytest.param(
        "def is_positive(number: int) -> bool:\n    assert number != 0\n    return number > 0\n",
        {"S101"},
        id="assert outside tests (ADR-0078)",
    ),
    pytest.param(
        "import subprocess\n\n\n"
        "def run_command(command: list[str]) -> int:\n"
        "    return subprocess.run(command, check=False).returncode\n",
        {"S603"},
        id="subprocess outside tests (ADR-0078)",
    ),
    pytest.param(
        "import requests\n\nSESSION_TYPE = requests.Session\n",
        {"TID251"},
        id="banned HTTP library: requests (ADR-0047)",
    ),
    pytest.param(
        "import urllib.request\n\nOPENER_TYPE = urllib.request.OpenerDirector\n",
        {"TID251"},
        id="banned HTTP library: urllib.request (ADR-0047)",
    ),
    pytest.param(
        "import structlog\n\nLOGGER = structlog.get_logger()\n",
        {"TID251"},
        id="banned logging library: structlog (ADR-0047)",
    ),
    pytest.param(
        "from loguru import logger\n\nLOGGER = logger\n",
        {"TID251"},
        id="banned logging library: loguru (ADR-0047)",
    ),
    pytest.param(
        "import datetime\n\nNEW_YEAR = datetime.datetime(2026, 1, 1)\n",
        {"DTZ001"},
        id="naive datetime (ADR-0047)",
    ),
    pytest.param(
        'def greet() -> None:\n    print("hello")\n',
        {"T201"},
        id="print (ADR-0047)",
    ),
    pytest.param(
        "# TODO: remove this constant\nLIMIT = 3\n",
        {"TD003"},
        id="TODO without a ticket (ADR-0047)",
    ),
    pytest.param(
        "def ParseNumber(text: str) -> int:\n    return int(text)\n",
        {"N802"},
        id="naming convention (ADR-0047)",
    ),
    pytest.param(
        f'def name_number(number: int) -> str:\n{branches(10)}\n    return "other"\n',
        {"C901"},
        id="function complexity of 11 (ADR-0047)",
    ),
    pytest.param(
        "def add(first: int, second: int, third: int, fourth: int, fifth: int, sixth: int) -> int:\n"
        "    return first + second + third + fourth + fifth + sixth\n",
        {"PLR0913"},
        id="argument count of 6 (ADR-0047)",
    ),
    pytest.param(
        "import os\nimport json\n\nSEPARATOR = os.sep\nDECODER = json.JSONDecoder\n",
        {"I001"},
        id="import order",
    ),
    pytest.param(
        "import json\n\nLIMIT = 3\n",
        {"F401"},
        id="unused import",
    ),
    pytest.param(
        "LIMIT = 3 \n",
        {"W291"},
        id="trailing whitespace (base family W)",
    ),
    pytest.param(
        'NAME = "you"\nGREETING = "hello {}".format(NAME)\n',
        {"UP032"},
        id="outdated syntax (base family UP)",
    ),
    pytest.param(
        "def add(item: int, items: list[int] = []) -> list[int]:\n"
        "    items.append(item)\n"
        "    return items\n",
        {"B006"},
        id="likely bug (base family B)",
    ),
]

CODE_AT_THE_LIMIT = [
    pytest.param(
        f'def name_number(number: int) -> str:\n{branches(9)}\n    return "other"\n',
        id="complexity of exactly 10",
    ),
    pytest.param(
        "def add(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
        "    return first + second + third + fourth + fifth\n",
        id="exactly five arguments",
    ),
]


def reported_rule_codes(repository_root: Path, file_path: str, source: str) -> set[str]:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            "--output-format",
            "json",
            "--stdin-filename",
            str(repository_root / file_path),
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
        cwd=repository_root,
        check=False,
    )
    assert completed.returncode in {0, 1}, completed.stderr
    return {str(diagnostic["code"]) for diagnostic in json.loads(completed.stdout)}


def format_check_exit_code(repository_root: Path, file_path: str, source: str) -> int:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "format",
            "--check",
            "--no-cache",
            "--stdin-filename",
            str(repository_root / file_path),
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
        cwd=repository_root,
        check=False,
    )
    return completed.returncode


@pytest.mark.parametrize(("source", "expected_codes"), FAULTY_CODE)
def test_a_fault_is_reported_with_its_rule_code(
    repository_root: Path, source: str, expected_codes: set[str]
) -> None:
    assert reported_rule_codes(repository_root, SOURCE_FILE, source) == expected_codes


@pytest.mark.parametrize("source", CODE_AT_THE_LIMIT)
def test_code_at_a_limit_is_not_reported(repository_root: Path, source: str) -> None:
    # With the fault just over each limit, this pins the limits themselves: a lower
    # `max-complexity` or `max-args` fails here.
    assert reported_rule_codes(repository_root, SOURCE_FILE, source) == set()


def test_code_without_fault_is_not_reported(repository_root: Path) -> None:
    source = "def double(number: int) -> int:\n    return number * 2\n"

    assert reported_rule_codes(repository_root, SOURCE_FILE, source) == set()


def test_assert_is_allowed_in_tests(repository_root: Path) -> None:
    source = "def test_two_is_positive() -> None:\n    assert 2 > 0\n"

    assert reported_rule_codes(repository_root, TEST_FILE, source) == set()


def test_subprocess_is_allowed_in_tests(repository_root: Path) -> None:
    source = (
        "import subprocess\n\n\n"
        "def test_true_succeeds() -> None:\n"
        '    assert subprocess.run(["/usr/bin/true"], check=False).returncode == 0\n'
    )

    assert reported_rule_codes(repository_root, TEST_FILE, source) == set()


BANNED_ALTERNATIVES = [
    pytest.param(
        "import os\n\nHOME = os.environ['HOME']\n",
        {"TID251"},
        id="os.environ (ADR-0047)",
    ),
    pytest.param(
        "import os\n\nHOME = os.getenv('HOME')\n",
        {"TID251"},
        id="os.getenv (ADR-0047)",
    ),
    pytest.param(
        "from os import environ\n\nHOME = environ['HOME']\n",
        {"TID251"},
        id="environ imported by name (ADR-0047)",
    ),
    pytest.param(
        "from datetime import UTC, datetime\n\nNOW = datetime.now(UTC)\n",
        {"TID251"},
        id="datetime.now, even with a time zone (ADR-0047)",
    ),
    pytest.param(
        "from datetime import datetime\n\nNOW = datetime.utcnow()\n",
        {"TID251", "DTZ003"},
        id="datetime.utcnow (ADR-0047)",
    ),
    pytest.param(
        "from datetime import date\n\nTODAY = date.today()\n",
        {"TID251", "DTZ011"},
        id="date.today (ADR-0047)",
    ),
    pytest.param(
        "import time\n\nSTARTED_AT = time.time()\n",
        {"TID251"},
        id="time.time (ADR-0047)",
    ),
    pytest.param(
        "import uuid\n\nIDENTIFIER = uuid.uuid4()\n",
        {"TID251"},
        id="uuid.uuid4 (ADR-0084)",
    ),
    pytest.param(
        "import uuid\n\nIDENTIFIER = uuid.uuid1()\n",
        {"TID251"},
        id="uuid.uuid1 (ADR-0084)",
    ),
    pytest.param(
        'def announce() -> None:\n    print("started")\n',
        {"T201"},
        id="print in the application (ADR-0047)",
    ),
]


@pytest.mark.parametrize(("source", "expected_codes"), BANNED_ALTERNATIVES)
def test_a_banned_alternative_is_reported_in_the_application(
    repository_root: Path, source: str, expected_codes: set[str]
) -> None:
    assert reported_rule_codes(repository_root, BACKEND_FILE, source) == expected_codes


@pytest.mark.parametrize(
    ("file_path", "source"),
    [
        pytest.param(
            CLOCK_HELPER_FILE,
            "from datetime import UTC, datetime\n\nNOW = datetime.now(UTC)  # noqa: TID251\n",
            id="the clock helper reads the clock",
        ),
        pytest.param(
            IDENTIFIER_HELPER_FILE,
            "import uuid\n\nIDENTIFIER = uuid.uuid4()  # noqa: TID251\n",
            id="the identifier helper makes version 4 identifiers",
        ),
        pytest.param(
            SOURCE_FILE,
            "import os\n\nENVIRONMENT = dict(os.environ)  # noqa: TID251\n",
            id="a check of the repository, where it says so at the line",
        ),
        pytest.param(
            TEST_FILE,
            "import uuid\n\nIDENTIFIER = uuid.uuid4()\n",
            id="a test of the repository's checks",
        ),
    ],
)
def test_the_one_place_that_makes_a_banned_call_is_not_reported(
    repository_root: Path, file_path: str, source: str
) -> None:
    assert reported_rule_codes(repository_root, file_path, source) == set()


def test_a_helper_is_exempt_at_its_line_only(repository_root: Path) -> None:
    source = "import requests\n\nSESSION = requests.Session\n"

    assert reported_rule_codes(repository_root, CLOCK_HELPER_FILE, source) == {"TID251"}


def test_the_settings_module_is_not_exempt_from_the_ban_on_reading_the_environment(
    repository_root: Path,
) -> None:
    # The settings library reads the environment itself, so the module has no need to.
    source = "import os\n\nHOME = os.environ['HOME']\n"

    assert reported_rule_codes(repository_root, SETTINGS_FILE, source) == {"TID251"}


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("import os\n\nENVIRONMENT = dict(os.environ)\n", id="the environment"),
        pytest.param("import requests\n\nSESSION = requests.Session\n", id="a library"),
    ],
)
def test_the_bans_apply_to_the_repository_checks_unless_a_line_says_otherwise(
    repository_root: Path, source: str
) -> None:
    assert reported_rule_codes(repository_root, SOURCE_FILE, source) == {"TID251"}


UNDOCUMENTED_INTERFACE = "def create_account(name: str) -> str:\n    return name\n"
DOCUMENTED_INTERFACE = (
    '"""Accounts, for the other modules."""\n\n\n'
    "def create_account(name: str) -> str:\n"
    '    """Return the identifier of the account created with this name."""\n'
    "    return name\n"
)


def test_a_platform_api_without_docstrings_is_reported(repository_root: Path) -> None:
    assert reported_rule_codes(repository_root, PLATFORM_API_FILE, UNDOCUMENTED_INTERFACE) == {
        "D100",
        "D103",
    }


def test_a_documented_platform_api_is_not_reported(repository_root: Path) -> None:
    assert reported_rule_codes(repository_root, PLATFORM_API_FILE, DOCUMENTED_INTERFACE) == set()


@pytest.mark.parametrize("file_path", [PLATFORM_SERVICE_FILE, BACKEND_FILE, SOURCE_FILE])
def test_docstrings_are_not_asked_for_outside_the_platform_apis(
    repository_root: Path, file_path: str
) -> None:
    assert reported_rule_codes(repository_root, file_path, UNDOCUMENTED_INTERFACE) == set()


def test_other_rules_still_apply_in_tests(repository_root: Path) -> None:
    source = 'def test_greeting() -> None:\n    print("hello")\n'

    assert reported_rule_codes(repository_root, TEST_FILE, source) == {"T201"}


def test_badly_formatted_code_fails_the_format_check(repository_root: Path) -> None:
    source = "def double(number: int) -> int:\n    return number*2\n"

    assert format_check_exit_code(repository_root, SOURCE_FILE, source) == 1


def test_a_line_of_one_hundred_characters_passes_the_format_check(repository_root: Path) -> None:
    function_name = "double_" + "x" * 58
    source = (
        f"def {function_name}(number_to_double: int) -> int:\n    return number_to_double * 2\n"
    )
    assert len(source.splitlines()[0]) == 100

    assert format_check_exit_code(repository_root, SOURCE_FILE, source) == 0


def test_a_line_of_one_hundred_and_one_characters_fails_the_format_check(
    repository_root: Path,
) -> None:
    function_name = "double_" + "x" * 59
    source = (
        f"def {function_name}(number_to_double: int) -> int:\n    return number_to_double * 2\n"
    )
    assert len(source.splitlines()[0]) == 101

    assert format_check_exit_code(repository_root, SOURCE_FILE, source) == 1
