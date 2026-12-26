"""The git hooks of `lefthook.yml`, run by Git itself in a temporary repository (ADR-0036).

Each test makes a real commit or push in a copy of the repository's configuration, with the
hooks installed by lefthook. The tools are the pinned ones; uv builds each copy its own
Python environment from its cache.
"""

import os
import shutil
import tomllib
from pathlib import Path

import pytest
from temporary_repository import (
    SCANNER_BAIT,
    SCANNER_BAIT_END,
    SCANNER_BAIT_START,
    TemporaryRepository,
)

CONFIGURATION_FILES = [
    ".gitignore",
    "lefthook.yml",
    "mise.toml",
    "ruff.toml",
    "scripts/.python-version",
    "scripts/pyproject.toml",
    "scripts/uv.lock",
    "frontend/package.json",
    "packages/api-client/package.json",
    "packages/api-client/tsconfig.json",
    "packages/theme/package.json",
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "frontend/biome.json",
    "frontend/tsconfig.json",
    # Biome loads its plugins, and the type check compiles the messages first (ADR-0076).
    "frontend/biome-plugins/no-hardcoded-attribute-text.grit",
    "frontend/biome-plugins/no-hardcoded-text.grit",
    "frontend/project.inlang/settings.json",
    "frontend/messages/en.json",
    "frontend/messages/fr.json",
    "frontend/messages/languages.json",
    "frontend/tools/compile-messages.ts",
    "frontend/tools/messages-project.ts",
    "frontend/tools/pseudo.ts",
    "e2e/package.json",
    "e2e/biome.json",
    "e2e/tsconfig.json",
]
MESSAGE = "feat(example): add an example\n\nThe hooks need a change to check.\n"
CLEAN_SOURCE = "def double(number: int) -> int:\n    return number * 2\n"
# Unsorted imports and a missing space: Ruff fixes both.
FIXABLE_SOURCE = "import sys\nimport os\n\nNAMES = [os.name,sys.platform]\n"
FIXED_SOURCE = "import os\nimport sys\n\nNAMES = [os.name, sys.platform]\n"
EXAMPLE_FILE = "scripts/src/repo_checks/example.py"
FRONTEND_FILE = "frontend/src/lib/example.ts"
# Unsorted imports and a missing space: Biome fixes both.
FRONTEND_FIXABLE_SOURCE = (
    'import { b } from "./b";\nimport { a } from "./a";\nexport const names = [a,b];\n'
)
E2E_FILE = "e2e/tests/example.spec.ts"
FRONTEND_FIXED_SOURCE = (
    'import { a } from "./a";\nimport { b } from "./b";\nexport const names = [a, b];\n'
)


@pytest.fixture
def repository(repository_root: Path, tmp_path: Path) -> TemporaryRepository:
    folder = tmp_path / "repository"
    for file_path in CONFIGURATION_FILES:
        target = folder / file_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repository_root / file_path, target)
    shutil.copytree(
        repository_root / "scripts" / "src",
        folder / "scripts" / "src",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for name in ("a", "b"):
        (folder / "frontend" / "src" / "lib").mkdir(parents=True, exist_ok=True)
        (folder / "frontend" / "src" / "lib" / f"{name}.ts").write_text(
            f'export const {name} = "{name}";\n', encoding="utf-8"
        )
    # The suite's type check needs a file to read.
    (folder / "e2e" / "tests").mkdir(parents=True, exist_ok=True)
    (folder / "e2e" / "tests" / "clean.ts").write_text(
        "export const ready = true;\n", encoding="utf-8"
    )
    # The same for the client package's.
    (folder / "packages" / "api-client" / "src").mkdir(parents=True, exist_ok=True)
    (folder / "packages" / "api-client" / "src" / "clean.ts").write_text(
        "export const ready = true;\n", encoding="utf-8"
    )
    (folder / "scripts" / "tests").mkdir()
    (folder / "scripts" / "tests" / "test_example.py").write_text(
        "def test_two_is_positive() -> None:\n    assert 2 > 0\n", encoding="utf-8"
    )
    # The developer's environment, so mise and uv find their tools and caches where they
    # are, minus what points at the environment these tests run in: uv builds the
    # temporary repository its own, and must not re-install the package into ours.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in {"VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"}
    } | {
        # The developer's own git configuration must not change what the hooks do.
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_AUTHOR_NAME": "Ada Lovelace",
        "GIT_AUTHOR_EMAIL": "ada@example.org",
        "GIT_COMMITTER_NAME": "Ada Lovelace",
        "GIT_COMMITTER_EMAIL": "ada@example.org",
        # mise refuses a configuration file it was not told to trust.
        "MISE_TRUSTED_CONFIG_PATHS": str(folder),
    }
    repository = TemporaryRepository(folder, environment)
    repository.succeed("git", "init", "--initial-branch", "main")
    repository.succeed("lefthook", "install")
    # The tools are installed from the same lockfile, into the copy: the packages come from pnpm's
    # store, hard-linked. Linking this checkout's folders instead lets pnpm, which installs
    # whenever it finds the workspace changed, rewrite the links of this checkout (ADR-0102).
    (folder / ".git" / "info" / "exclude").write_text("node_modules\n", encoding="utf-8")
    repository.succeed("pnpm", "install", "--frozen-lockfile", "--prefer-offline")
    repository.succeed("git", "add", ".")
    repository.succeed("git", "commit", "--message", "build: add the configuration\n\nThe base.\n")
    return repository


def test_setup_installs_the_hooks(repository_root: Path) -> None:
    mise_configuration = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))

    assert "lefthook install" in mise_configuration["tasks"]["setup"]["run"]


def test_a_clean_change_with_a_conforming_message_is_committed(
    repository: TemporaryRepository,
) -> None:
    repository.write(EXAMPLE_FILE, CLEAN_SOURCE)
    repository.succeed("git", "add", EXAMPLE_FILE)

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code == 0, outcome.output
    assert repository.commit_count() == 2


def test_a_message_that_breaks_the_format_stops_the_commit(
    repository: TemporaryRepository,
) -> None:
    repository.write(EXAMPLE_FILE, CLEAN_SOURCE)
    repository.succeed("git", "add", EXAMPLE_FILE)

    outcome = repository.git("commit", "--message", "WIP")

    assert outcome.exit_code != 0
    assert "type(scope): what changes" in outcome.output
    assert repository.commit_count() == 1


def test_a_merge_commit_keeps_the_message_git_writes(repository: TemporaryRepository) -> None:
    repository.succeed("git", "switch", "--create", "feat/example")
    repository.write(EXAMPLE_FILE, CLEAN_SOURCE)
    repository.succeed("git", "add", EXAMPLE_FILE)
    repository.succeed("git", "commit", "--message", MESSAGE)
    repository.succeed("git", "switch", "main")

    outcome = repository.git("merge", "--no-ff", "--no-edit", "feat/example")

    assert outcome.exit_code == 0, outcome.output
    assert repository.succeed("git", "log", "-1", "--format=%s").startswith("Merge branch")


def test_a_revert_keeps_the_message_git_writes(repository: TemporaryRepository) -> None:
    repository.write(EXAMPLE_FILE, CLEAN_SOURCE)
    repository.succeed("git", "add", EXAMPLE_FILE)
    repository.succeed("git", "commit", "--message", MESSAGE)

    outcome = repository.git("revert", "--no-edit", "HEAD")

    assert outcome.exit_code == 0, outcome.output
    assert repository.succeed("git", "log", "-1", "--format=%s").startswith('Revert "feat(example)')


def test_a_staged_secret_stops_the_commit_and_is_not_printed(
    repository: TemporaryRepository,
) -> None:
    repository.write("settings.txt", f"github_token = {SCANNER_BAIT}\n")
    repository.succeed("git", "add", "settings.txt")

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code != 0
    assert "leaks found: 1" in outcome.output
    assert SCANNER_BAIT_START not in outcome.output
    assert SCANNER_BAIT_END not in outcome.output
    assert repository.commit_count() == 1


def test_an_inline_allow_comment_does_not_hide_a_secret(repository: TemporaryRepository) -> None:
    # ADR-0092: an exception has a reason and a date, in the ignore file; a comment has neither.
    repository.write("settings.txt", f"github_token = {SCANNER_BAIT}  # gitleaks:allow\n")
    repository.succeed("git", "add", "settings.txt")

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code != 0
    assert "leaks found: 1" in outcome.output
    assert repository.commit_count() == 1


def test_a_fault_ruff_cannot_fix_stops_the_commit(repository: TemporaryRepository) -> None:
    repository.write(EXAMPLE_FILE, 'def greet() -> None:\n    print("hello")\n')
    repository.succeed("git", "add", EXAMPLE_FILE)

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code != 0
    assert "T201" in outcome.output
    assert repository.commit_count() == 1


def test_a_fixable_fault_is_fixed_in_the_commit(repository: TemporaryRepository) -> None:
    repository.write(EXAMPLE_FILE, FIXABLE_SOURCE)
    repository.succeed("git", "add", EXAMPLE_FILE)

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code == 0, outcome.output
    assert repository.committed(EXAMPLE_FILE) == FIXED_SOURCE
    assert repository.read(EXAMPLE_FILE) == FIXED_SOURCE


def test_a_fix_does_not_pull_unstaged_changes_into_the_commit(
    repository: TemporaryRepository,
) -> None:
    # ADR-0036: the behavior to see on the chosen lefthook version before relying on
    # `stage_fixed`.
    unstaged_line = "LIMIT = 3\n"
    repository.write(EXAMPLE_FILE, FIXABLE_SOURCE)
    repository.succeed("git", "add", EXAMPLE_FILE)
    repository.write(EXAMPLE_FILE, FIXABLE_SOURCE + unstaged_line)

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code == 0, outcome.output
    assert repository.committed(EXAMPLE_FILE) == FIXED_SOURCE
    assert unstaged_line in repository.read(EXAMPLE_FILE)
    assert repository.succeed("git", "status", "--porcelain").strip() == f"M {EXAMPLE_FILE}"


def test_a_file_that_is_not_python_is_committed_without_ruff(
    repository: TemporaryRepository,
) -> None:
    repository.write("notes.txt", "import sys\nimport os\n")
    repository.succeed("git", "add", "notes.txt")

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code == 0, outcome.output
    assert repository.committed("notes.txt") == "import sys\nimport os\n"


@pytest.fixture
def remote(repository: TemporaryRepository, tmp_path: Path) -> str:
    remote_folder = tmp_path / "remote.git"
    repository.succeed("git", "init", "--bare", str(remote_folder))
    repository.succeed("git", "remote", "add", "origin", str(remote_folder))
    return "origin"


def test_a_push_without_type_error_goes_through(
    repository: TemporaryRepository, remote: str
) -> None:
    outcome = repository.git("push", remote, "main")

    assert outcome.exit_code == 0, outcome.output
    assert repository.succeed("git", "ls-remote", remote, "main").strip() != ""


def test_a_type_error_stops_the_push(repository: TemporaryRepository, remote: str) -> None:
    repository.write(EXAMPLE_FILE, "def double(number: int) -> int:\n    return str(number)\n")
    repository.succeed("git", "add", EXAMPLE_FILE)
    repository.succeed("git", "commit", "--message", MESSAGE)

    outcome = repository.git("push", remote, "main")

    assert outcome.exit_code != 0
    assert "return-value" in outcome.output
    assert repository.succeed("git", "ls-remote", remote, "main").strip() == ""


def test_a_fixable_fault_of_the_frontend_is_fixed_in_the_commit(
    repository: TemporaryRepository,
) -> None:
    repository.write(FRONTEND_FILE, FRONTEND_FIXABLE_SOURCE)
    repository.succeed("git", "add", FRONTEND_FILE)

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code == 0, outcome.output
    assert repository.committed(FRONTEND_FILE) == FRONTEND_FIXED_SOURCE


def test_a_fault_biome_cannot_fix_stops_the_commit(repository: TemporaryRepository) -> None:
    repository.write(FRONTEND_FILE, 'export const load = () => fetch("/api/items");\n')
    repository.succeed("git", "add", FRONTEND_FILE)

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code != 0
    assert "noRestrictedGlobals" in outcome.output
    assert repository.commit_count() == 1


def test_a_type_error_of_the_frontend_stops_the_push(
    repository: TemporaryRepository, remote: str
) -> None:
    repository.write(FRONTEND_FILE, 'export const count: number = "three";\n')
    repository.succeed("git", "add", FRONTEND_FILE)
    repository.succeed("git", "commit", "--message", MESSAGE)

    outcome = repository.git("push", remote, "main")

    assert outcome.exit_code != 0
    assert "TS2322" in outcome.output
    assert repository.succeed("git", "ls-remote", remote, "main").strip() == ""


def test_a_fixable_fault_of_the_end_to_end_suite_is_fixed_in_the_commit(
    repository: TemporaryRepository,
) -> None:
    repository.write(E2E_FILE, FRONTEND_FIXABLE_SOURCE)
    repository.succeed("git", "add", E2E_FILE)

    outcome = repository.git("commit", "--message", MESSAGE)

    assert outcome.exit_code == 0, outcome.output
    assert repository.committed(E2E_FILE) == FRONTEND_FIXED_SOURCE


def test_a_type_error_of_the_end_to_end_suite_stops_the_push(
    repository: TemporaryRepository, remote: str
) -> None:
    repository.write(E2E_FILE, 'export const count: number = "three";\n')
    repository.succeed("git", "add", E2E_FILE)
    repository.succeed("git", "commit", "--message", MESSAGE)

    outcome = repository.git("push", remote, "main")

    assert outcome.exit_code != 0
    assert "TS2322" in outcome.output
    assert repository.succeed("git", "ls-remote", remote, "main").strip() == ""
