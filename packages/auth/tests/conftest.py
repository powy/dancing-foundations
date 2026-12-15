"""Carries each test's `req` identifiers into the JUnit report (CTR-R13)."""

import pytest

# The property the case coverage check of `scripts/` reads, as in the backend's tests.
REQUIREMENT_PROPERTY = "req"


@pytest.fixture(autouse=True)
def record_requirements(request: pytest.FixtureRequest) -> None:
    """Write each `req` marker of the test in the JUnit report: the report lists only outcomes."""
    for marker in request.node.iter_markers("req"):
        request.node.user_properties.append((REQUIREMENT_PROPERTY, marker.args[0]))
