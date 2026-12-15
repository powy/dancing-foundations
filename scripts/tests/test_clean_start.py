"""The clean-start check sees the stack answer, and fails when a part does not."""

from repo_checks.clean_start import (
    TIMEOUT_SECONDS,
    Probe,
    probes_for,
    report,
    unanswered,
    wait_until_answering,
)


def test_the_probes_use_the_default_ports() -> None:
    urls = [probe.url for probe in probes_for({})]

    assert urls == [
        "http://127.0.0.1:8000/healthz",
        "http://127.0.0.1:8000/readyz",
        "http://127.0.0.1:5173/",
        "http://127.0.0.1:5173/healthz",
    ]


def test_the_probes_follow_the_configured_ports() -> None:
    urls = [probe.url for probe in probes_for({"API_PORT": "9000", "WEB_PORT": "9001"})]

    assert urls[0] == "http://127.0.0.1:9000/healthz"
    assert urls[2] == "http://127.0.0.1:9001/"


def test_a_probe_that_does_not_answer_200_is_missing() -> None:
    probes = probes_for({})
    statuses = {probes[0].url: 200, probes[1].url: 503, probes[2].url: None, probes[3].url: 200}

    assert unanswered(probes, statuses.get) == [probes[1], probes[2]]


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_the_wait_ends_when_every_probe_answers() -> None:
    probes = probes_for({})
    time = FakeTime()
    calls = {"count": 0}

    def status_of(_url: str) -> int | None:
        calls["count"] += 1
        return 200 if calls["count"] > 2 * len(probes) else None

    missing = wait_until_answering(
        probes, status_of, clock=time.clock, sleep=time.sleep, is_running=lambda: True
    )

    assert missing == []


def test_a_probe_that_never_answers_fails_after_the_timeout() -> None:
    probes = probes_for({})
    time = FakeTime()

    def status_of(url: str) -> int | None:
        return None if url == probes[3].url else 200

    missing = wait_until_answering(
        probes, status_of, clock=time.clock, sleep=time.sleep, is_running=lambda: True
    )

    assert missing == [probes[3]]
    assert time.now >= TIMEOUT_SECONDS


def test_the_wait_stops_at_once_when_the_stack_has_exited() -> None:
    probes = probes_for({})
    time = FakeTime()

    missing = wait_until_answering(
        probes, lambda _url: None, clock=time.clock, sleep=time.sleep, is_running=lambda: False
    )

    assert missing == list(probes)
    assert time.now == 0


def test_the_report_marks_what_failed() -> None:
    probes = (Probe("one", "http://a"), Probe("two", "http://b"))

    assert report(probes, [probes[1]]).splitlines() == [
        "ok   one: http://a",
        "FAIL two: http://b",
    ]
