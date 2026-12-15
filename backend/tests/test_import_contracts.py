"""Each Import Linter contract reports a deliberate fault, and only its own (ADR-0003, ADR-0065).

Each case copies the application and the project's own configuration into a temporary
folder, adds a few modules holding one forbidden import, and runs `lint-imports` there.
A contract that stops matching (a renamed level, a wrong expression) fails here.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

LAYERS = "Each level uses only the ones below it (ADR-0003)"
INDEPENDENCE = "A feature never imports another feature (ADR-0003)"
PLATFORM_API = "A platform module is used through its api.py (ADR-0003)"
PLATFORM_CYCLE = "Platform modules do not import each other in a cycle (ADR-0003)"
HTTPX = "Only an adapter imports httpx (ADR-0047, ADR-0065)"
ALL_CONTRACTS = {LAYERS, INDEPENDENCE, PLATFORM_API, PLATFORM_CYCLE, HTTPX}

# Two platform modules, named apart from the real ones (the copy would overwrite them), and
# two features, each with the files a contract looks at.
CLEAN_MODULES = {
    "platform/accounts/__init__.py": "",
    "platform/accounts/api.py": "",
    "platform/accounts/models.py": "",
    "platform/invoices/__init__.py": "",
    "platform/invoices/api.py": "from app.platform.accounts import api as accounts_api\n",
    "features/items/__init__.py": "",
    "features/items/service.py": "from app.platform.accounts import api\nfrom app.core import clock\n",
    "features/orders/__init__.py": "",
    "features/orders/service.py": "from app.platform.invoices import api\n",
    "workflows/checkout.py": "from app.features.items import service\n",
}

FAULTS = [
    pytest.param(
        {"features/items/service.py": "from app.features.orders import service\n"},
        {INDEPENDENCE},
        id="feature to feature",
    ),
    pytest.param(
        {"core/leak.py": "from app.platform.accounts import api\n"},
        {LAYERS},
        id="core to platform",
    ),
    pytest.param(
        {"platform/accounts/models_user.py": "from app.features.items import service\n"},
        {LAYERS},
        id="platform to feature",
    ),
    pytest.param(
        {"features/items/service.py": "from app.platform.accounts import models\n"},
        {PLATFORM_API},
        id="platform internals instead of api.py",
    ),
    pytest.param(
        {"platform/invoices/api.py": "from app.platform.accounts import models\n"},
        {PLATFORM_API},
        id="platform internals of another platform module",
    ),
    pytest.param(
        {
            "platform/accounts/api.py": "from app.platform.invoices import api\n",
        },
        {PLATFORM_CYCLE},
        id="platform modules importing each other",
    ),
    pytest.param(
        {"core/web.py": "import httpx\n"},
        {HTTPX},
        id="httpx outside an adapter",
    ),
    pytest.param(
        {"core/mail/__init__.py": "", "core/mail/client.py": "import httpx\n"},
        {HTTPX},
        id="httpx in a module that is not named adapter",
    ),
    pytest.param(
        {"features/items/service.py": "from httpx import Client\n"},
        {HTTPX},
        id="httpx names imported outside an adapter",
    ),
]

ADAPTERS = {
    # Without its `__init__.py`, the folder is not part of the package and is never analyzed.
    "core/mail/__init__.py": "",
    "core/mail/adapter.py": "import httpx\n",
    "platform/payments/__init__.py": "",
    "platform/payments/adapter/__init__.py": "",
    "platform/payments/adapter/client.py": "import httpx\n",
}


def contract_statuses(output: str) -> dict[str, str]:
    return {
        match.group("name"): match.group("status")
        for match in re.finditer(
            r"^(?P<name>.+?) (?P<status>KEPT|BROKEN)(?: \(.*\))?$", output, re.MULTILINE
        )
    }


def check_contracts(backend_root: Path, folder: Path, modules: dict[str, str]) -> dict[str, str]:
    shutil.copytree(
        backend_root / "src" / "app",
        folder / "src" / "app",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(backend_root / "pyproject.toml", folder / "pyproject.toml")
    for relative_path, source in modules.items():
        module_file = folder / "src" / "app" / relative_path
        module_file.parent.mkdir(parents=True, exist_ok=True)
        module_file.write_text(source, encoding="utf-8")
    completed = subprocess.run(
        [str(Path(sys.executable).parent / "lint-imports"), "--no-cache"],
        capture_output=True,
        text=True,
        cwd=folder,
        # The copy comes before the installed application on the import path.
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(folder / "src")},
        check=False,
    )
    statuses = contract_statuses(completed.stdout)
    assert completed.returncode in {0, 1}, completed.stdout + completed.stderr
    assert set(statuses) == ALL_CONTRACTS, completed.stdout + completed.stderr
    assert (completed.returncode == 0) == (set(statuses.values()) == {"KEPT"})
    return statuses


def broken_contracts(statuses: dict[str, str]) -> set[str]:
    return {name for name, status in statuses.items() if status == "BROKEN"}


def test_the_application_as_it_is_keeps_every_contract(backend_root: Path, tmp_path: Path) -> None:
    assert broken_contracts(check_contracts(backend_root, tmp_path, {})) == set()


def test_imports_that_follow_the_levels_keep_every_contract(
    backend_root: Path, tmp_path: Path
) -> None:
    statuses = check_contracts(backend_root, tmp_path, CLEAN_MODULES)

    assert broken_contracts(statuses) == set()


def test_httpx_is_allowed_in_an_adapter_module_or_package(
    backend_root: Path, tmp_path: Path
) -> None:
    statuses = check_contracts(backend_root, tmp_path, CLEAN_MODULES | ADAPTERS)

    assert broken_contracts(statuses) == set()


@pytest.mark.parametrize(("fault", "expected_broken"), FAULTS)
def test_a_forbidden_import_breaks_its_contract_and_only_that_one(
    backend_root: Path, tmp_path: Path, fault: dict[str, str], expected_broken: set[str]
) -> None:
    statuses = check_contracts(backend_root, tmp_path, CLEAN_MODULES | fault)

    assert broken_contracts(statuses) == expected_broken
