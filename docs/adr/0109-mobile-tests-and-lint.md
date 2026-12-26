# ADR-0109: Mobile tests and lint: Jest with React Native Testing Library, Maestro on an Android emulator, Biome

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P2 (three real choices, each with a clear recommendation; tests can be moved to another runner later at a known cost)
- **Topic:** Testing
- **Related:** spec decision MOB-D9

Three choices, one per level, each made to stay as close as the platform allows to what the web application already uses (ADR-0027, ADR-0033, ADR-0034).

## Unit and component tests

| Option | Pros | Cons |
| --- | --- | --- |
| **Jest 30 with the `jest-expo` preset and React Native Testing Library 14 (chosen)** | The only set-up Expo documents and maintains for each SDK (`jest-expo` 58 accepts Jest 29 or 30; a pnpm-specific setting is documented); Testing Library's queries are the ones the web tests use, so tests read the same; version 14 supports React Native 0.88 | A second test runner in the repository, with its own configuration; Testing Library 14 makes `render` and `fireEvent` asynchronous, unlike the web's |
| Vitest, the web's runner, with a community adapter | One runner everywhere | Not documented by Expo or by Vitest; `vitest-native` calls itself beta ("some APIs may still shift before 1.0"); `vitest-react-native` is at 0.1.5 |
| No component tests: rules tested in `packages/` with Vitest, screens only by end-to-end flows | One runner; nothing to configure for React Native | Form errors, empty and failed states of a screen are then checked only on an emulator, in the merge queue: minutes instead of seconds, and never in a pull request |

**Justification.** The states of a screen (loading, empty, error, a field's message) are where interface bugs live, and they need a test that runs in seconds. Jest is the runner React Native and Expo support; a foundation upgraded three times a year should not also carry a beta adapter between its runner and its framework.

- The pure code of `packages/` is plain TypeScript and is tested with Vitest, like the web application. Jest is confined to `mobile/`.
- Same isolation rules as ADR-0033: a new query client per test, retries off. Requirement IDs in the test name (`it("MOB-R6: …")`).
- **The network in tests.** MSW's own React Native integration is marked "at your own risk" and is not used. Handlers run in Jest's Node process; whether they intercept the `fetch` that `jest-expo` installs is checked with the first component test, and if not, the client under test is given Node's `fetch`.
- **Platform services are replaced through their interfaces** (secure storage, crash reporting, network state: ADR-0103 rule 5), not by mocking a library's module.

## End-to-end tests

| Option | Pros | Cons |
| --- | --- | --- |
| **Maestro, on an Android emulator, against the end-to-end stack (chosen)** | The only end-to-end tool Expo documents (it has a Maestro job type in its own CI); flows are short YAML files that people and agents read and write easily; black-box: it drives the real application build, as a person would; Apache-2.0, the command line (2.13) is free and runs on Linux with Java 17 | Less control than code (no access to the application's internals); iOS needs a Mac to run and real iOS devices are not supported; its hosted service costs 250 USD per device per month and is not used |
| Detox | Gray-box: waits on the application's own activity, so few timing failures; tests in TypeScript | Officially supports React Native 0.77 to 0.84 only, so not the 0.88 of SDK 58; Expo support is "community-driven"; slow release rhythm in 2026 |
| Appium | The widest standard, any platform | The most set-up, the slowest feedback, for capabilities nothing needs yet |

**Justification.** The end-to-end level exists to prove the built application against the real stack, for a handful of journeys. The tool that asks the least to write and read those journeys, runs on the machines the project has, and follows the framework's versions, is enough. Detox was the standard a few years ago; it is behind the current React Native today.

- **Where they run.** In the merge queue only, with the Playwright tests (ADR-0043): an emulator start costs minutes. The job is needed by a change to `mobile/`, to a package, to the API schema (`contract/openapi.json`), to `backend/` or to `packages/auth/`, since a backend change can break the application. Locally with `mise run e2e:mobile`, on a machine with an emulator (ADR-0110).
- **Which backend.** The reference backend (FastAPI) only, in the merge queue (ADR-0123). The other backends are held to the same behavior by the conformance suite (ADR-0124), where every route the mobile application adds to the contract has a `CONF-` case. The one smoke journey each other backend gets in the merge queue is a browser journey, not a mobile flow. A derived project that keeps another backend runs these same flows against it: nothing in them names a backend.
- **What they test.** The `e2e` build variant (ADR-0110): release mode, differing from the production variant only by the API address and by trusting the test proxy's certificate, both stated in `app.config.ts`. It talks to the end-to-end stack of ADR-0034 and ADR-0101 (production image, worker, database, HTTPS proxy, mail catcher, mock OIDC provider), the one the conformance suite also uses, reached from the emulator at the host's address, with the bearer routes turned on in that stack's own settings (ADR-0107).
- **The reference journey**: sign in with a seeded account, see the main screen, open the profile, close and reopen the application, sign out. A second flow starts a sign-up and finds its email in Mailpit through an HTTP step.
- **Requirement IDs** are in each flow's `name` (`name: "MOB-R6: stays signed in after a restart"`) and file name, so `git grep MOB-R6` finds them (ADR-0030).
- **Elements are found by accessibility label or `testID`**, never by position, so the flows also check that labels exist.
- **iOS is not tested end to end by the foundation**: it needs macOS, which the foundation cannot require (ADR-0088). A project that publishes on iOS runs the same flows on a macOS runner or a device service; the flows are written to run on both platforms. See ADR-0110 for the optional scheduled iOS job.

## Lint and format

| Option | Pros | Cons |
| --- | --- | --- |
| **Biome, as in the whole repository (chosen)** | The tool of the whole repository (ADR-0027): one configuration, one formatter; the previous draft reports a React Native rule domain (raw text outside a text component, literal colors, deep imports) that turns on with the dependency | Not Expo's default; no equivalent of the React Compiler's lint rules |
| ESLint with `eslint-config-expo` and Prettier | Expo's default; includes the React Compiler rules | A second linter and formatter, for one application |

**Justification.** ADR-0027's: one fast tool and one configuration for the repository, with ESLint added for a named missing rule only. The same check ADR-0027 runs for the web at its first code is run here with the first mobile slice: the rules the mobile application needs (raw text outside a text component, hooks dependencies, the bans of ADR-0047, literal colors) exist in the pinned Biome version; ESLint is added for the missing ones only.

- `tsc --noEmit` and dependency-cruiser run as in the web application (ADR-0003). `expo-doctor` and Expo's version check join the lint task: they catch versions that do not match the SDK (ADR-0138).
- **Tasks.** `mise run lint` and `mise run typecheck` cover `mobile/` when its dependencies are installed (`mise run setup:mobile`); otherwise they say in one line that they leave it out, and so do the hooks. CI always installs them for a change that needs the mobile jobs, so nothing reaches `main` unchecked. `mise run test:mobile` runs its unit tests; `mise run e2e:mobile` its flows.

**Depends on:** ADR-0003, ADR-0027, ADR-0030, ADR-0033, ADR-0034, ADR-0043, ADR-0088, ADR-0101 (the end-to-end stack), ADR-0107, ADR-0110, ADR-0123, ADR-0124, ADR-0131, ADR-0138.

## Sources

- [Expo, unit testing (Jest with `jest-expo`, pnpm setting)](https://docs.expo.dev/develop/unit-testing/)
- [npm registry: `jest-expo` 58.0.16](https://registry.npmjs.org/jest-expo/latest), [`jest` 30.5.2](https://registry.npmjs.org/jest/latest)
- [React Native Testing Library releases (14.1.1 of 1 December 2026)](https://github.com/callstack/react-native-testing-library/releases)
- [vitest-native guide (beta)](https://vitest-native.danfry.dev/guide/)
- [MSW, React Native integration](https://mswjs.io/docs/integrations/react-native)
- [Maestro](https://github.com/mobile-dev-inc/maestro), [installation](https://docs.maestro.dev/maestro-cli/how-to-install-maestro-cli), [pricing](https://maestro.dev/pricing)
- [Expo, end-to-end tests with Maestro](https://docs.expo.dev/eas/workflows/examples/e2e-tests/)
- [Detox, environment set-up (supported React Native versions)](https://wix.github.io/Detox/docs/introduction/environment-setup)
- [GitHub Actions, hardware-accelerated Android virtualization on Linux runners](https://github.blog/changelog/2024-04-02-github-actions-hardware-accelerated-android-virtualization-now-available/)
- [Biome, linter domains](https://biomejs.dev/linter/domains/) (the React Native domain was not re-checked on 2026-12-14)
- [Expo, using ESLint](https://docs.expo.dev/guides/using-eslint)

## Changes from the previous draft

- Checked online on 2026-12-14; the three choices are confirmed, with stronger reasons: Vitest has two community adapters, neither official (the draft knew one, stale); Detox does not support the React Native version of SDK 58 (the draft said "its next major is in alpha"); Maestro is the only end-to-end tool Expo documents.
- Versions named: Jest 30, `jest-expo` 58, Testing Library 14 (asynchronous `render`), Maestro 2.13 and its hosted price.
- Biome: the React Native rule domain is no longer asserted as fact; a check with the first slice, with ESLint as the fallback for missing rules, as ADR-0027 does for the web.
- New points: platform services replaced through interfaces in tests; which backend the flows run against; elements found by accessibility label.

## Consolidation notes

- **R12:** "Which backend" now states the ruling: Maestro flows in the merge queue on the reference backend only; the other backends' smoke journey is a browser journey.
- **R3, R4, R17:** the proof for the other backends is the conformance suite of ADR-0124 (TypeScript, in `conformance/`), with a `CONF-` case per mobile addition. The pure code of `packages/` and the conformance suite both run on Vitest; Jest stays confined to `mobile/`.
- **R19:** "ADR-0101" meaning the mobile framework became ADR-0138. One reference to ADR-0101 is kept and one added on purpose: they mean the end-to-end stack record, which this record really uses.
- **R1:** "the API schema" is `contract/openapi.json`.
