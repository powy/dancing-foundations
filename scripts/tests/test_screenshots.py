"""The pictures of the README, taken from the running application by one command.

The first group reads the files and needs nothing running. The second, marked `screenshots`, starts
the end-to-end stack (ADR-0101) on the image that `mise run build:image` made and lets Playwright's
container write the pictures: it runs with `mise run screenshots`, never with the unit tests.
"""

import re
import time
import tomllib
from pathlib import Path

import pytest
from test_end_to_end_stack import SuiteStack

PICTURES_FOLDER = "docs/screenshots"
SCRIPT = "e2e/screenshots/readme.spec.ts"
SUITE_CONFIGURATION = "screenshots.config.ts"


def pictures_the_script_takes(repository_root: Path) -> list[str]:
    script = (repository_root / SCRIPT).read_text(encoding="utf-8")
    return sorted(f"{name}.png" for name in re.findall(r'takePicture\(\w+, "([\w-]+)"\)', script))


# --- The files -----------------------------------------------------------------------


def test_the_readme_shows_each_picture_the_script_takes_and_no_other(
    repository_root: Path,
) -> None:
    readme = (repository_root / "README.md").read_text(encoding="utf-8")
    taken = pictures_the_script_takes(repository_root)
    # An alternative text is part of the pattern: a picture without one is not found.
    shown = sorted(re.findall(rf"!\[[^\]]+\]\({PICTURES_FOLDER}/([\w-]+\.png)\)", readme))
    committed = sorted(path.name for path in (repository_root / PICTURES_FOLDER).iterdir())

    assert taken, "the script takes no picture"
    assert shown == taken
    assert committed == taken


def test_one_command_builds_the_current_pages_and_takes_the_pictures(
    repository_root: Path,
) -> None:
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]

    # The image is built first, so the pictures are those of the checkout's own pages.
    assert tasks["screenshots"]["depends"] == ["build:image", "web:install"]
    assert "pytest -m screenshots" in tasks["screenshots"]["run"]


# --- The real stack ------------------------------------------------------------------


@pytest.mark.screenshots
def test_the_pictures_are_taken_from_the_stack(repository_root: Path) -> None:
    folder = repository_root / PICTURES_FOLDER
    # Made by the caller, so the container's account can write in it.
    folder.mkdir(exist_ok=True)
    stack = SuiteStack(repository_root)
    # A stack a former run left behind would hold the network's address, and its accounts.
    stack.compose("down", "--volumes", "--remove-orphans", check=False)
    started = time.time_ns()
    try:
        stack.compose("up", "--detach", "--wait", capture=False)
        # The repository is mounted read-only in this container: only this folder is opened.
        result = stack.compose(
            "run", "--rm", "--volume", f"{folder}:/work/{PICTURES_FOLDER}", "playwright",
            "npx", "--no-install", "playwright", "test", f"--config={SUITE_CONFIGURATION}",
            capture=False, check=False,
        )  # fmt: skip
        if result.returncode != 0:
            stack.compose("logs", "--no-color", check=False, capture=False)
    finally:
        stack.compose("down", "--volumes", "--remove-orphans", check=False)

    assert result.returncode == 0
    # A picture left by a former run is older: each one was written by this run.
    written = sorted(path.name for path in folder.iterdir() if path.stat().st_mtime_ns >= started)
    assert written == pictures_the_script_takes(repository_root)
