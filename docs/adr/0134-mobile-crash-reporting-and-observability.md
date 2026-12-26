# ADR-0134: Mobile crash reporting and observability: a small interface, no SDK by default, a request identifier on every call

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P2 (a real choice with a clear recommendation; the SDK behind the interface can be added or replaced in one file)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D17. Follows ADR-0050 (instrumentation in the code, export off, the telemetry backend deferred to each project)

**What is decided.** A crash on a phone leaves nothing on the server. To learn about it, the application must report it somewhere. This decides what the foundation ships for errors, crashes and tracing on mobile, knowing that the backend uses OpenTelemetry with export off by default (ADR-0050) and that the foundation uses no external account.

| Option | Pros | Cons |
| --- | --- | --- |
| **A small reporting interface with a no-op implementation, an error boundary, and a request identifier sent on every API call; the reporting SDK is added by each project, Sentry as the documented path (chosen)** | Nothing leaves the device by default, as nothing leaves the server; no native SDK to declare to the stores in an application that reports nothing; the call sites (error boundary, unhandled rejections, the API client's failures) exist and are tested, so turning reporting on is one file; a failure on screen can be matched to the backend's logs and traces through the request identifier | Until a project adds an SDK, native crashes are seen only in the stores' own consoles |
| Sentry built into the foundation, inactive without a key | The most used crash reporter on React Native, with an Expo config plugin and source-map upload; works with a self-hosted server or with GlitchTip, an open-source server that accepts the same SDK | A native SDK linked into every application, with its privacy-manifest and data-safety entries, for a service the foundation cannot use; ADR-0050 deferred the telemetry backend for the same reason |
| Expo's own service (`expo-observe`) | From the framework's vendor: performance metrics, JavaScript errors and native crashes; free up to 100,000 events a month | New (error and crash reporting announced generally available on 10 December 2026, with native traces not yet symbolicated according to its documentation); ties observability to the Expo account |
| OpenTelemetry on the device, exporting to the same collector as the backend | One standard end to end, the stated direction of ADR-0050 | Not ready: OpenTelemetry's JavaScript packages are "not explicitly supported" on React Native and "might break compatibility with minor version updates"; no crash reporting; the community SDK's native half is experimental |

**Justification.** The same line as ADR-0050: the code is instrumented, nothing is exported, the backend is a project's choice. On mobile the "instrumentation" is the set of places where an error is caught, and they are worth getting right once. OpenTelemetry would be the consistent choice and is honestly not usable on React Native today; saying so is better than shipping it. Sentry is the path to document because it is the mainstream tool, its SDK is open source, and it is not a lock-in: GlitchTip or a self-hosted Sentry accept the same SDK.

**Rules.**

1. **One interface**, `mobile/src/lib/crash-reporting`: `reportError(error, context)`, `setAccount(id | null)`, `addBreadcrumb(message)`. The default implementation writes to the console in development and does nothing in release builds.
2. **Three call sites, tested:** the root error boundary of the router (it shows a "something went wrong" screen with a restart action and the request identifier when there is one); the global handler of unhandled promise rejections; the API client's set-up, for a response that is not a known problem (a `500`, an unparseable body).
3. **Never reported:** the session token, a password, a request or response body, an email address. `setAccount` receives the account's identifier only. The rule of ADR-0050 (no secret or personal data in telemetry) applies to the device.
4. **A request identifier on every API call**, in the header and format the web application uses (ADR-0050); the server answers with `request_id` in every problem body (ADR-0083). Error screens show it, so a person can quote it to support.
5. **No trace context is generated on the device** by default. A project that adds an SDK which propagates `traceparent` gets device-to-database traces without a backend change, because the backends' OpenTelemetry instrumentation reads that header.
6. **The `App-Version` and `App-Platform` headers** (ADR-0111) are recorded by the backend as span attributes and as a metric dimension: the cheapest mobile observability there is (which versions are in use, which version produces errors).

**For the project that turns reporting on** (in `docs/starting-a-project.md`): add `@sentry/react-native` (8.39, config plugin `@sentry/react-native/expo`), implement the interface with it, upload source maps in the build, declare the collection in the stores' privacy forms, set the sampling. Sentry's free plan covers 5,000 errors a month for one person; GlitchTip is the self-hosted alternative (sessions are not supported there).

**For the backends.** Accept and validate the request identifier header as ADR-0050 says; record `App-Platform` and `App-Version` on the request span; keep extracting `traceparent`. Nothing else. How it is held equal: the header's name and accepted format are in `contract/behavior-cases.md`, and its validation and its echo as `request_id` in a problem body are `CONF-` cases of the conformance suite (ADR-0124). The span attributes cannot be seen through HTTP: they are a `CASE-` that each backend tests itself. The log keys (`request_id`, `trace_id`, `span_id`) are the shared process interface of ADR-0123.

**Depends on:** ADR-0050, ADR-0083, ADR-0103, ADR-0110, ADR-0111, ADR-0123, ADR-0124.

## Sources

- [Expo, using Sentry](https://docs.expo.dev/guides/using-sentry/) and [npm registry: `@sentry/react-native` 8.39.0](https://registry.npmjs.org/@sentry/react-native/latest)
- [Sentry pricing](https://sentry.io/pricing/), [self-hosted Sentry](https://develop.sentry.dev/self-hosted/), [GlitchTip with the React Native SDK](https://glitchtip.com/sdkdocs/react-native)
- [Expo Observe, introduction](https://docs.expo.dev/eas/observe/introduction/) and [general availability of error and crash reporting, 10 December 2026](https://expo.dev/blog/observe-error-and-crash-reporting-ga)
- [OpenTelemetry JavaScript (browser support experimental)](https://opentelemetry.io/docs/languages/js/) and [OpenTelemetry demo, React Native application ("not explicitly supported")](https://opentelemetry.io/docs/demo/services/react-native-app/)
- [Callstack, react-native-open-telemetry](https://github.com/callstack/react-native-open-telemetry)

## Consolidation notes

- **R3, R4, R17:** "For the backends" says how the observability headers are tested: `CONF-` cases for what HTTP shows (the request identifier), a `CASE-` for the span attributes, which HTTP cannot show. R17 asks a `CONF-` case for every item; for span attributes only a `CASE-` is possible (reported to the coordinator).
- **R10:** the log keys are the process interface of ADR-0123.
