# feat: make trace sampling a setting

- **Task ID:** 2026-12-22-1241Z_none_trace-sampling
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 1 on feat/trace-sampling, base main
- **Feature flag:** none

## Context

ADR-0050 says a busy production can record a fraction of traces by configuration, but the sampler was only whatever the SDK read from the environment, unchecked by the application. The application now reads `OTEL_TRACES_SAMPLER` (the six standard sampler names) and `OTEL_TRACES_SAMPLER_ARG` (a ratio from 0 to 1) as settings, so a wrong value stops the process at start with the other settings' message. `start_telemetry` builds the tracer provider's sampler from them with `build_sampler`. The defaults, `parentbased_always_on` and 1.0, keep every trace, as development and tests did before. Both variables are listed in `contract/settings.md`, and `backend/AGENTS.md` describes them.

## Decisions made during the work

- To confirm: the two settings keep the standard OpenTelemetry names (`OTEL_TRACES_SAMPLER`, `OTEL_TRACES_SAMPLER_ARG`) rather than an `APP_` name, so any backend and any collector setup works unchanged, as ADR-0050 asks. Alternative: an `APP_TRACE_SAMPLE_RATIO` setting; it would not match the standard variables already documented.
- To confirm: only the six standard sampler names are accepted; the `xray` and `jaeger_remote` samplers of the specification are refused at start, since they need extensions this project does not install.
- To confirm: ADR-0050 itself is not edited, since it already states that sampling is configurable by environment variable; the settings contract and `backend/AGENTS.md` carry the detail.

## How to check

- `cd backend && uv run pytest tests/test_telemetry.py tests/test_settings_contract.py tests/test_settings.py`
- `OTEL_TRACES_SAMPLER=sometimes` or `OTEL_TRACES_SAMPLER_ARG=1.5` makes `Settings()` raise a validation error.
- `mise run lint` and `mise run typecheck`.

## Verification

Telemetry, settings and settings-contract tests, lint and typecheck pass, and `ci-check.sh` passes. The correctness and design reviewers found nothing blocking, and their minor findings were applied: stale comments, the `assert_never` arm, a test for each of the six names and for the start-up wiring, case-insensitive names with an empty value read as unset (as the OpenTelemetry specification reads them), and a note that `parentbased_*` samplers follow the caller's `traceparent` header, so a public API wanting a hard cap uses `traceidratio`. The arbiter triaged them as minor and non-blocking, and asked for a wiring test that fails if the sampler is not passed to the provider: the provider is now built by `build_tracer_provider`, which a test calls with an `always_off` setting. No red-test gate applied: the change is small and reversible.
