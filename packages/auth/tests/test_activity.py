"""When the use of a session writes the account's last activity (C08, ADR-0079): at most daily."""

import datetime as dt

from foundation_auth.activity import ACTIVITY_INTERVAL, activity_is_due

NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.UTC)


def test_an_activity_never_recorded_is_due() -> None:
    assert activity_is_due(NOW, None)


def test_an_activity_recorded_less_than_a_day_ago_is_not_due() -> None:
    assert not activity_is_due(NOW, NOW - ACTIVITY_INTERVAL + dt.timedelta(seconds=1))


def test_an_activity_recorded_a_day_ago_or_more_is_due() -> None:
    assert activity_is_due(NOW, NOW - ACTIVITY_INTERVAL)
    assert activity_is_due(NOW, NOW - dt.timedelta(days=800))
