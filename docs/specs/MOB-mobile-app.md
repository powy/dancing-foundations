# MOB: Mobile application (Android and iOS)

Scope: mobile
Status: draft

**How to read this spec.** Nothing here is approved. It replaces the first draft of 2026-12-13; requirement, decision, question and slice IDs of that draft are kept, new ones are added after them. Each important technical choice has its own decision record (ADR), status *Proposed*, with its alternatives, its reasons and its sources: ADR-0102 to ADR-0112 (revised), ADR-0130 to ADR-0137 (new) and ADR-0138 (the framework record, drafted as number 0101 and renumbered). The subjects shared with the backends have one record each, written outside this spec: ADR-0120 (API contract), ADR-0121 (database schema), ADR-0122 (authentication across backends), ADR-0123 (layout and CI), ADR-0124 (conformance suite), ADR-0125 (parity policy). This version was aligned with the other specs on 2026-12-14; the decisions that changed are MOB-D33 to MOB-D40, marked "from consolidation" with the ruling (R1 to R51 of `RECONCILIATION.md`) they come from. Each decision carries a priority: **P1** hard to change later, the owner must really decide; **P2** a real choice with a clear recommendation; **P3** almost made, listed for confirmation. The owner's answers go in the *Open questions* table: one line each, the default applies where a line is left empty.

## Goal

A project started from the foundation has an Android and an iOS application beside its web application: a placeholder main screen, sign-in, sign-up and a profile, talking to the same API with the same accounts. The application works unchanged with any of the interchangeable backends (FastAPI, Nest.js, Rust), because it knows only the API contract. It is built and tested on the reference backend (FastAPI) first; on Nest.js and Rust the routes it adds to the contract arrive as those backends' last slices and are declared gaps until then (ADR-0125). The repository is arranged so that the clients (web, mobile, backoffice) share the API contract and the pure rules, and so that later features (push notifications, ads, a desktop shell) have their place decided.

## Non-goals

- A shared interface between web and mobile: each has its own screens (ADR-0130, ADR-0104).
- Feature parity with the web application: organizations beyond the personal one, the example entity, files, the Activity page and the legal pages stay web-only at first.
- Built now: push notifications, an ad SDK, a crash-reporting SDK, over-the-air updates, a persisted cache, offline writes, biometric unlock, certificate pinning, device attestation, in-application purchases, tablet layouts. Each is designed around, with its place and its rules written (ADR-0112, ADR-0132 to ADR-0136), and not built.
- Publishing to the stores and signing: set up by each project, with a written path (ADR-0110).
- An iOS build made or tested by the foundation: nothing may require a Mac (ADR-0088, MOB-Q5).
- A desktop application (ADR-0137) and a web output of the mobile application (ADR-0130).

## The framework choice in one page

The owner asked for a real discussion of the framework. The full comparison is ADR-0138; this is the summary.

| | React Native + Expo **(recommended)** | Flutter | Kotlin Multiplatform | Capacitor (wrap the web application) | PWA only |
| --- | --- | --- | --- | --- | --- |
| Language | TypeScript, as the web | Dart | Kotlin | TypeScript, the web itself | TypeScript, the web itself |
| Shared with this repository | API client, schemas, rules, messages, theme | Nothing | Nothing | Everything | Everything |
| Interface | Native views | Its own rendering engine | Compose (its own engine on iOS) | A web view | The browser |
| Employability | Highest: one skill set for web and mobile | High for mobile roles; Dart is narrow | Growing | It is web development | It is web development |
| Desktop later | Weak; use a shell around the web application (ADR-0137) | Best | Good | The web application | The web application |
| Builds without a Mac | Android locally; iOS through a build service | Android only | Android only | Android only | Not applicable |
| Main cost | An SDK upgrade about three times a year | A second language, nothing shared | A second language, nothing shared | Not a native experience; store review of wrapped sites | No store, weak on iOS |

Default: **React Native with Expo**. Where it is weakest: desktop. The serious second option: Capacitor, for a project that only needs its web application in the stores.

**One code base for web and mobile?** No (ADR-0130): the Vite web application stays, the mobile application is separate, and both share everything that is not interface (ADR-0104). A universal application would replace the accepted web stack, and the tools that would keep web quality (Solito, One, React Strict DOM) are stalled, alpha or pre-1.0 in December 2026.

## Repository arrangement

Four ways to hold a mobile application next to the existing code were compared (ADR-0102, ADR-0103).

| | A. One repository, pnpm workspace, tasks by mise **(recommended)** | B. One repository with Nx | C. One repository with Turborepo | D. Separate repositories |
| --- | --- | --- | --- | --- |
| An API change and its clients | One pull request | One pull request | One pull request | Two or three, in order, through a published client |
| New tools | None | Nx, its plugins, in practice Nx Cloud | Turborepo | A package registry, release of the client |
| Who runs tasks | mise, as today | Nx beside mise | Turborepo beside mise | mise in each repository |
| What CI runs for a change | `ci_plan.py`, by hand, tested | Nx "affected" | Turborepo filters | Per repository |
| Other languages (Python, Rust) | Covered by mise | Outside the graph, or plugins | Outside | Unchanged |
| Cost to change later | Add Turborepo: one file | Remove Nx: rewrite tasks and CI | Remove: one file | Merge repositories: history and CI |

```
.
├── backend/  backend-nest/  backend-rust/     # one is kept by a project
├── frontend/                                  # the web application (unchanged stack)
├── mobile/                                    # this spec
├── backoffice/
├── packages/
│   ├── auth/            (Python)    auth-nest/  (TypeScript, the Nest.js backend's)
│   ├── api-client/      # generated from contract/openapi.json
│   ├── operator-api-client/         # the backoffice's, from contract/openapi-operator.json
│   └── shared/  theme/  messages/
├── contract/                                  # the contract files, owned by no backend (ADR-0120)
├── conformance/                               # the conformance suite, TypeScript (ADR-0124)
├── e2e/                                       # Playwright, web and backoffice
├── pnpm-workspace.yaml
└── mise.toml
```

## Part of the foundation, or an add-on

The mobile application is **in the foundation**, kept green by its CI, and removable by a list of deletions that a scheduled CI job applies and checks (ADR-0131, MOB-Q1). An add-on that nothing builds between two uses breaks silently; the foundation already ships file storage and organizations on the same principle.

## Default content: the screens of the mobile application

Proposed as entry C12 of the default content (MOB-D13).

| Screen | Signed in? | What it does | Web counterpart |
| --- | --- | --- | --- |
| Main screen, signed out | No | Product name, one sentence, "Sign in", "Sign up" | Landing page |
| Sign in | No | Email and password; provider buttons when configured; "Forgot password" opens the web page | Sign-in page |
| Sign up | No | Email address; the emailed link completes the sign-up on the web page | Sign-up page (first step) |
| Main screen, signed in | Yes | Greets the account by its display name; entry to the profile | Main page |
| Profile | Yes | Email, display name (editable), language (when several are enabled), "Sign out", "Sign out everywhere", "Delete my account" (opens the web page) | Profile and settings pages |
| Update required | Either | Blocking screen with a link to the store | None |
| Offline, error, "something went wrong" | Either | States with a retry or restart action, and the request identifier when there is one | Error states |

Web-only at first: complete a sign-up, reset a password, change email or password, sign-in methods, organizations, items, files, Activity, legal pages (opened as web pages from the profile when a project needs them in the application).

## What changes in the web application

Its stack and its decisions stay (ADR-0021 to ADR-0027, ADR-0042, ADR-0076). What moves:

| Change | Why | Record |
| --- | --- | --- |
| `frontend/` becomes a member of a root pnpm workspace; `frontend/pnpm-lock.yaml` is replaced by one root `pnpm-lock.yaml`; a private root `package.json` carries the package manager's version | One lockfile and one version of shared dependencies | ADR-0102 |
| The generated client moves from `frontend/src/lib/api/` to `packages/api-client/`; imports become `@app/api-client`; it is generated from the committed `contract/openapi.json`, never from a running backend; `mise run generate:client` and the freshness check point there; the client's set-up (base address, credentials, error handling) stays in `frontend/src/lib/` | The mobile application uses the same client | ADR-0104, ADR-0120 |
| The ban on the global `fetch` "outside `lib/api/`" becomes "outside the generated client and each application's client set-up" | Same rule, new path | ADR-0047, ADR-0104 |
| Versions of `react`, `typescript`, `zod` (version 4), TanStack Query and the translation library come from the workspace catalog; React's version follows the Expo SDK's | One React across applications | ADR-0138, ADR-0102 |
| Theme tokens (colors, radius, spacing) move to `packages/theme`, imported by the web styles | One theme for web and mobile | ADR-0106 |
| Pure rules, the problem-details parser, and the messages of API error codes move to `packages/shared` and `packages/messages` when the mobile application first needs them; hooks and components never do | Written once | ADR-0104, ADR-0108 |
| dependency-cruiser gains: no import of another application; packages import no application | Boundaries checked | ADR-0103 |
| The image build copies every member's manifest, installs with the root lockfile, and builds only `frontend` (and `backoffice`) | The image stays the same | ADR-0082, ADR-0102 |
| `ci_plan.py`: the root lockfile, `pnpm-workspace.yaml` and `packages/*` need the jobs of every TypeScript project; `mobile/` gets its own jobs; a change in `contract/` or `conformance/` needs every backend's jobs and every client's; the dependency scan reads the root lockfile | CI selection | ADR-0037, ADR-0078, ADR-0123 |
| Renovate groups the Expo SDK and what it pins into one update | An SDK is one change | ADR-0038, ADR-0138 |
| `GET /api/config` gains the `mobile` object (version fields), which the web application does not read | One configuration address | ADR-0111 |
| The dependency build scripts pnpm may run are in one allow-list for the whole workspace | One reviewed list, shared with the Nest.js backend | ADR-0102 |

## Accepted records changed when this spec is approved

An accepted record is not rewritten (ADR-0005); where a new record changes part of one, the old record's status line says so. Corrections of paths and samples that change no decision are made in place, with the slice that moves the code.

| Accepted text | Change | By |
| --- | --- | --- |
| ADR-0001: "with only two applications … without the extra tooling" | Extended to several applications; still no orchestrator | ADR-0102 |
| ADR-0018 and C02: bearer issuance "not built in the foundation"; one idle expiry | Built, behind a setting; lifetimes per transport | ADR-0107 |
| ADR-0018: rotation after a sensitive change; the Origin check on every unsafe request | No rotation for a bearer session; a request with neither `Origin` nor cookie passes (the custom header stays mandatory) | ADR-0107 |
| ADR-0017: the provider callback "creates a session exactly as a password login does" | A second ending for a flow started by the mobile application: no web session, a single-use code | ADR-0107 |
| ADR-0082: routing rules and the fields of `GET /api/config` | Two `/.well-known/` addresses handled before the fallback; the `mobile` object | ADR-0135, ADR-0111 |
| ADR-0082 and AGENTS.md rule 9: "add first, remove one release later" | For installed applications: remove when no supported version uses it | ADR-0111 |
| ADR-0088: "CI covers both, since it is the same system" | Not for the Android emulator under WSL 2, stated as untested | ADR-0110 |
| AGENTS.md rule 11 and CONTRIBUTING.md: requirement IDs in pytest, Vitest and Playwright | Also in Jest test names and Maestro flow names | ADR-0109 |
| ADR-0003's tree, ADR-0029, ADR-0047, AGENTS.md: the client in `frontend/src/lib/api/` | Path corrected to `packages/api-client/` | ADR-0104 (correction) |
| ADR-0035's sample tasks (`pnpm install … --dir frontend`) | Sample corrected for the workspace | ADR-0102 (correction) |
| The index's context line, "a foundation for web applications" | Web and mobile, if MOB-Q1 is answered yes | ADR-0131 |

## Requirements

- MOB-R1: On a Linux machine with hardware virtualization, `mise run setup:mobile` then `mise run dev:mobile` build and start the Android application on an emulator, against the API of `mise run dev`, with no external account, key or service.
- MOB-R2: `mise run setup` and every existing task run without installing the mobile application's dependencies or the Android toolchain; `lint` and `typecheck` then say that they leave the mobile application out, and CI never does.
- MOB-R3: After the move to the workspace, the web application builds, and its unit and end-to-end tests pass unchanged.
- MOB-R4: An import of one application by another fails the checks; so does, in `packages/shared`, an import of `react`, `react-dom`, `react-native` or a browser global.
- MOB-R5: Signed out, the application opens on a placeholder main screen: the product's name, a sentence, "Sign in" and "Sign up".
- MOB-R6: A person signs in with email and password; the session token is stored only in the device's secure storage; closing and reopening the application keeps them signed in.
- MOB-R7: Signed in, the main screen greets the account by its display name and gives access to the profile.
- MOB-R8: Signing out clears the stored token and the cached data in every case, and deletes the session on the server when the network allows. A `401` on any request clears them too and shows the sign-in screen.
- MOB-R9: The profile screen shows the email and the display name, lets the account change the display name and the language, and offers "Sign out" and "Sign out everywhere".
- MOB-R10: A person can start a sign-up from the application with an email address; the link received by email opens the web page that completes it (password, terms); they then sign in on the application.
- MOB-R11: With the bearer setting off (the default), the bearer routes answer `404`; with it on, a request carrying both a cookie and a bearer token is refused, and a token is refused on the transport it was not issued for. A bearer session has its own idle and absolute lifetimes, and an email change confirmed with its token ends the account's other sessions and keeps it. A request that changes state and carries neither an `Origin` nor a cookie passes the CSRF check with the custom header alone; with a cookie and no `Origin` it is refused.
- MOB-R12: The session token never appears in a log, a trace, a crash report, a route parameter or plain storage, on the device or on the server.
- MOB-R13: Every visible text comes from a message; English is enabled, the French draft is complete; a plural reads correctly for 0, 1 and 2 in both.
- MOB-R14: An application version below the minimum the API announces shows only an "update required" screen, and the API refuses its other requests with the code `app_update_required`.
- MOB-R15: A change to the API that removes or narrows anything present in the schema of a released application version at or above the minimum (a removed route or field, a new required parameter) fails CI, unless it is declared, with its reason, as never called by the application.
- MOB-R16: Without network, or when a request fails, a screen shows a state with a retry action; nothing is written offline. Offline is detected from the system's network state; requests have a time limit.
- MOB-R17: Every interactive element has an accessible role and label, texts follow the system's font size, and touch targets are at least 44 by 44 points.
- MOB-R18: Removing the mobile application from a derived project is a documented list of deletions; a scheduled CI job applies it and every remaining check passes.
- MOB-R19: When a provider is configured, a person signs in through it from the application, in the system browser, and returns signed in; no web session is left in the browser.
- MOB-R20: The sign-in screen offers "Forgot password" and the profile offers "Delete my account"; each opens the corresponding web page in the system browser.
- MOB-R21: Every request of the application carries its platform and version; a response containing an unknown field or an unknown enumeration value does not make a screen fail.
- MOB-R22: An API error is shown as the translated message of its problem code, with its parameters; field errors appear under their fields; an unknown code, or a response that is not a problem body, shows a generic message with the request identifier when there is one.
- MOB-R23: When the application returns to the foreground, stale data is refetched and `GET /api/config` is read again, so the version gate applies without a restart.
- MOB-R24: An error nothing handled shows a "something went wrong" screen with a restart action; the crash-reporting interface is called, and is never given the token, a password, an email address or a request body.
- MOB-R25: Light and dark appearance follow the system setting, with the colors of the shared theme.
- MOB-R26: Signed out, the language is the device's when it is enabled, else English; signed in, it is the account's setting; changing it in the profile applies at once and persists.
- MOB-R27: On the first launch after an installation, a token left by a previous installation is cleared before anything is shown.
- MOB-R28: Each open bearer session records a client name (platform and device model) sent at sign-in; no device identifier is collected.
- MOB-R29: The four build variants (`development`, `e2e`, `preview`, `production`) install side by side with distinct names; the `preview` and `production` configurations allow no plain HTTP, register no private link scheme, and contain no test certificate.
- MOB-R30: The backend answers `/.well-known/assetlinks.json` and `/.well-known/apple-app-site-association` from its configuration, as JSON without redirect, and `404` when the mobile settings are empty.
- MOB-R31: An incoming link to a signed-in screen, opened signed out, leads to sign-in and then to that screen; an unknown address opens the main screen.
- MOB-R32: A submission that creates something carries an `Idempotency-Key`, the same one when it is sent again after a lost answer.
- MOB-R33: The application calls the API only through the client generated from the committed `contract/openapi.json`, and contains no branch on which backend runs; every route it calls is in the list of this spec's Contracts section, and every addition this spec makes to the contract has a `CONF-` case in the conformance suite, the two `/.well-known/` routes included, or a `CASE-` where HTTP cannot see it (span attributes, a token absent from logs, a start-up refusal).

## Constraints

- The decisions already accepted: one origin and opaque sessions (ADR-0018), the API contract (ADR-0060 to ADR-0069, ADR-0083), the vocabulary (ADR-0090), translation from day one (ADR-0076), no visible text in code.
- The base does not change unless forced: every change to the web application or to an accepted record is listed above, with its reason.
- Backends are interchangeable: nothing in `mobile/` or `packages/` may depend on the backend's language. The reference backend (FastAPI) never waits: on Nest.js and Rust the mobile routes are those backends' last slices, declared as dated gaps in `backend-<name>/conformance-gaps.toml` until then (ADR-0125).
- The contract is files, not a backend: the client comes from `contract/openapi.json`, the kept release schemas are in `contract/releases/`, and each addition of this spec is proven on every backend by a `CONF-` case of the conformance suite in `conformance/` (TypeScript with Vitest, ADR-0124). What HTTP cannot see is a `CASE-` of `contract/behavior-cases.md`, tested inside each backend.
- Operators are a separate identity with their own sessions (ADR-0116). An account's session never carries operator rights, sessions have no "audience", and the operator API (`/api/operator`) never accepts the bearer transport.
- No external account or service to develop and test (the foundation's purpose): everything that needs one is left to the project.
- Nothing may require a Mac (ADR-0088).
- The bearer issuance changes the authentication package's public interface (ADR-0072): its tests are approved before its code.
- A record is accepted before the tool it names is used (ADR-0005): ADR-0106 and ADR-0108 are accepted "subject to" their check, which runs in MOB-S3.
- No build is submitted to a store before the version gate is in it (ADR-0111, rule 9).
- Tool versions come from the current official documentation when a slice starts, not from the versions quoted in the records (checked on 2026-12-14: Expo SDK 58, React Native 0.88, React 19.3).
- Each slice updates AGENTS.md (commands, where things are) and adds `mobile/AGENTS.md` rules as they appear.

## Open questions

Ordered by the cost of a wrong default. MOB-Q1 to MOB-Q14 come from the first draft; MOB-Q15 and later are new.

| ID | Question | Default assumption | If wrong | Answer | Why |
|---|---|---|---|---|---|
| MOB-Q1 | Does the foundation ship the mobile application by default, or is it an add-on a project applies? (ADR-0131) | In the foundation, removable by a tested list of deletions | The slices from S2 on become an add-on; only the workspace (S1) and the bearer issuance stay | | |
| MOB-Q15 | The framework: React Native with Expo, after the comparison of ADR-0138? | Yes | Flutter or Kotlin: nothing below ADR-0104 applies, and the shared packages lose their second user. Capacitor: `mobile/` becomes a thin shell in `frontend/` | | |
| MOB-Q2 | One repository with a pnpm workspace and no orchestrator (proposal A), or Nx, Turborepo, or separate repositories? | A | B or D reshape every slice; C adds one file | | |
| MOB-Q3 | Keep the folder names (`backend/`, `frontend/`, `mobile/`, `backoffice/`), or move to `apps/` and `packages/`, or rename `frontend/` to `web/`? | Keep the names; the full list is `backend/`, `backend-nest/`, `backend-rust/`, `frontend/`, `mobile/`, `backoffice/`, `packages/`, `contract/`, `conformance/`, `e2e/` | A rename is cheapest now, and touches every record and instruction | | |
| MOB-Q4 | When does this work start? | Once the example feature (`items`) exists, on FastAPI first (MOB-D36). The draft's default was earlier: S1 (workspace) as soon as the web application's skeleton is merged, the screens once the API has its first sign-up and sign-in path. S1 alone, which changes no behavior, may be done early, during the base's first steps, with the contract work (CTR-S1; ruling R39); the rest waits for the example feature | Starting S1 later means moving more files; starting the screens earlier means building on flows that do not exist | | |
| MOB-Q5 | Is it right that no Mac is available, so the foundation never builds iOS itself, and a project's iOS path is a build service account plus Apple's program? | Yes | With a Mac, or a paid macOS runner, iOS could be built and tested in the foundation | | |
| MOB-Q6 | Bearer sessions: one long-lived revocable token (idle 90 days, absolute one year), with no refresh-token rotation? | Yes | Rotation with reuse detection is a second token model, to build and test in every backend (ADR-0107) | | |
| MOB-Q9 | Styling: Tailwind classes on native with Uniwind (one theme and vocabulary with the web, a young engine with a paid edition the foundation does not use), or plain `StyleSheet` (nothing to break at an SDK upgrade, a second styling language)? ADR-0106 argues both. | Tailwind classes on native, subject to the check | `StyleSheet` means components written by hand | | |
| MOB-Q7 | Do email links (complete sign-up, reset password) open the application, or web pages? | Web pages at first | Links into the application need the completion screens built natively, and those paths added to the association files (ADR-0135) | | |
| MOB-Q8 | Is sign-up offered inside the application at first, or sign-in only? | Offered: start in the application, complete on the web page | Sign-in only is one screen less; offering sign-up brings the stores' rule on starting a deletion from the application (MOB-R20) | | |
| MOB-Q13 | Push notifications: designed now (table, routes, rules of ADR-0132), built by the project that needs them? | Yes | Building them needs Firebase and Apple accounts the foundation does not have; deciding nothing lets three backends diverge | | |
| MOB-Q16 | If the foundation's repository is public (free macOS runners), add a weekly, non-blocking iOS simulator build? | No, not at first | Yes: iOS breaks are seen earlier, and debugged without a Mac | | |
| MOB-Q17 | Crash reporting: an interface and no SDK by default, Sentry as the documented path for projects (ADR-0134)? | Yes | Building Sentry in links a native SDK and store declarations into every project | | |
| MOB-Q18 | Offline: online first, cache in memory, no persisted cache by default (ADR-0133)? | Yes | A persisted cache is one file plus its rules; offline-first is another architecture | | |
| MOB-Q10 | Organizations on mobile: the personal organization only, no switcher, at first? | Yes | A switcher and the membership screens are a slice of their own | | |
| MOB-Q11 | Ads: "designed, not built" in the foundation, Google AdMob as the default network later, and absent from the iOS build while they are Android-only? | Yes | Building them now links an ad SDK into every project | | |
| MOB-Q12 | One React version for every application, so the web's React upgrades wait for the Expo SDK (today 19.3.0 against 19.3.1). Acceptable? | Yes | A React version per application is possible with isolated installs, at the price of testing each upgrade twice | | |
| MOB-Q19 | Translation: keep Paraglide on mobile subject to its check; if the check fails, raise "i18next everywhere" to the base rather than keep two libraries (ADR-0108)? | Yes | Two translation libraries in one repository for a long time | | |
| MOB-Q20 | The route addresses of the bearer contract (ADR-0107) are proposals; do they follow the names of the cookie routes in C02 with a `/bearer` suffix? | Yes | Names are aligned before MOB-S4; they are part of the contract every backend implements | | |
| MOB-Q21 | Which backend do the mobile end-to-end flows run against in the merge queue? | The reference backend (FastAPI); the others are covered by the conformance suite (ADR-0124), and their one smoke journey in the queue is a browser journey (MOB-D37) | Running the emulator against each backend triples the slowest job | | |
| MOB-Q14 | The reason recorded for the choice of 2026-12-13 behind MOB-D4 (both applications kept, logic shared, interface separate): the web decisions are not reopened, and the contract and rules are what is costly to keep equal. Correct? | Correct | The reason is rewritten here, in ADR-0104 and in ADR-0130 | | |

## Decisions

Each line: the decision, its priority, why, and where it is detailed.

- MOB-D1 (by: agent, proposed, **P1**): React Native with Expo, native projects generated, development builds. Why: the TypeScript already written is reused, one skill set covers web and mobile, and nobody maintains an Xcode project. ADR: ADR-0138
- MOB-D2 (by: agent, proposed, **P1**): one repository, one pnpm workspace, tasks by mise, no orchestrator. Why: the contract has several clients; the tools needed are already there and span three languages. ADR: ADR-0102
- MOB-D3 (by: agent, proposed, **P2**): one top-level folder per application, shared code in `packages/`, the same inner layout everywhere. Why: nothing existing moves; boundaries are checked by tools, not by folder depth. ADR: ADR-0103
- MOB-D4 (by: me, 2026-12-13, direction; agent, detail, **P1**): web and mobile both kept, no universal application; the generated client and pure TypeScript shared; interfaces separate. Why (proposed, to confirm in MOB-Q14): the web decisions are not reopened, and the contract and rules are what is costly to keep equal. ADR: ADR-0130 (the comparison), ADR-0104 (what is shared)
- MOB-D5 (by: agent, proposed, **P2**): Expo Router. Why: file-based routes as on the web, whose own router does not run on React Native; the router Expo maintains first. ADR: ADR-0105
- MOB-D6 (by: agent, proposed, subject to its check, **P1**): Tailwind classes on native (Uniwind, free edition) and components copied from React Native Reusables. Why: one vocabulary and one theme with the web. ADR: ADR-0106
- MOB-D7 (by: agent, proposed, **P1**): bearer sessions issued by sibling routes, off by default, one long-lived revocable token in secure storage; provider sign-in through the backend, in the system browser, with a single-use code and PKCE. Why: an explicit, typed, switchable issuance path; one OIDC implementation per backend. ADR: ADR-0107
- MOB-D8 (by: agent, proposed, subject to its check, **P2**): the web's translation library and message format on mobile, with a plural-rules polyfill. Why: one format and one set of checks. ADR: ADR-0108
- MOB-D9 (by: agent, proposed, **P2**): Jest and React Native Testing Library; Maestro on an Android emulator in the merge queue; Biome. Why: what Expo documents and maintains, and the closest the platform allows to the web's tools. ADR: ADR-0109
- MOB-D10 (by: agent, proposed, **P1**): Android built locally and in CI; signing, iOS and stores left to each project, a build service as the documented path. Why: prove what needs no account, write down the rest. ADR: ADR-0110
- MOB-D11 (by: agent, proposed, **P1**): additive API changes, a minimum supported version in configuration, a blocking update screen, the schema of every supported release compared in CI. Why: installed applications cannot be redeployed. ADR: ADR-0111
- MOB-D12 (by: agent, proposed, **P3**): ads designed, not built: one module behind an interface, switched by the API, consent first, absent from iOS when Android-only. Why: linking an ad SDK has consequences outside the code. ADR: ADR-0112
- MOB-D13 (by: agent, proposed, **P2**): the mobile application's default screens become a new entry of the default content (C12): main screen (signed out, signed in), sign in, sign up, profile, update required, and the error states; everything else stays web-only at first. Why: the smallest set that proves the session, the contract and a form; the default content is where shipped screens are listed. ADR: none (table above)
- MOB-D14 (by: agent, proposed, **P1**): the mobile application is part of the foundation, with a removal list that CI applies. Why: an add-on nothing tests breaks silently. ADR: ADR-0131
- MOB-D15 (by: agent, proposed, **P1**): push notifications designed, not built: a `push_devices` table tied to sessions, two routes, a `PushSender` interface; Expo's push service as the default sender when a project builds it. Why: sending needs accounts the foundation cannot have; the contract must be the same in three backends. ADR: ADR-0132
- MOB-D16 (by: agent, proposed, **P2**): online first: TanStack Query with its cache in memory, network and foreground state wired in, no persisted cache, no offline write. Why: correct, stores nothing personal in plain storage, and blocks no richer option. ADR: ADR-0133
- MOB-D17 (by: agent, proposed, **P2**): crash reporting behind a small interface with a no-op implementation; a request identifier on every call; Sentry documented for projects; no OpenTelemetry SDK on the device. Why: nothing is exported by default (ADR-0050), and OpenTelemetry is not supported on React Native today. ADR: ADR-0134
- MOB-D18 (by: agent, proposed, **P2**): verified HTTPS links, their association files served by the backend from configuration; a private scheme in development and test builds only; at first only the provider sign-in return opens the application. Why: no other application can take a verified link, and one image serves every environment. ADR: ADR-0135
- MOB-D19 (by: agent, proposed, **P2**): the security baseline of OWASP MASVS built and checked; no certificate pinning, no root detection, no device attestation, no biometric lock by default, each with the way to add it. Why: the baseline protects everyone; the rest can lock out honest people and needs a product reason. ADR: ADR-0136
- MOB-D20 (by: agent, proposed, **P3**): desktop later through a shell around the web application (Tauri 2 by default, Electron as the alternative), not through React Native. Why: the web interface is the desktop interface; the React Native desktop ports lag. ADR: ADR-0137
- MOB-D21 (by: agent, proposed, **P3**): server state with TanStack Query and the generated option factories, as on the web (ADR-0024). Why: one way to fetch across applications. ADR: ADR-0133
- MOB-D22 (by: agent, proposed, **P3**): forms with react-hook-form and zod, as on the web (ADR-0025), fields through `Controller`; a form's schema is shared in `packages/shared` when both applications have the form. Alternative: TanStack Form (1.33, supports React Native), not taken because the web uses react-hook-form. ADR: ADR-0104
- MOB-D23 (by: agent, proposed, **P3**): API errors: one shared parser of RFC 9457 problem bodies in `packages/shared`; code-to-message mapping in `packages/messages`; field errors placed by `errors[].location`; unknown codes show a generic message with `request_id`. Why: the same behavior as the web, written once (ADR-0083). ADR: ADR-0104
- MOB-D24 (by: agent, proposed, **P2**): the API address is fixed at build time per variant; everything else comes from `GET /api/config`. Alternative: an address chosen at run time, rejected as a way to point a production build at another server. ADR: ADR-0110
- MOB-D25 (by: agent, proposed, **P2**): over-the-air updates off by default; Expo's update service as the documented path, a self-hosted server as the alternative; an update stays within its store version's API schema. Why: an update service is an external account, and distributes code to every phone. ADR: ADR-0110, ADR-0111
- MOB-D26 (by: agent, proposed, **P2**): account deletion, password reset, email and password change, and the completion of a sign-up are web pages opened in the system browser. Why: the stores' rule (deletion started from inside the application, and a web address for it) is met with pages that already exist; the re-authentication rules of ADR-0070 need no mobile variant. Alternative: native screens, a slice per flow. ADR: ADR-0107
- MOB-D27 (by: agent, proposed, **P3**): accessibility baseline: role and label on every interactive element, text that follows the system font size, touch targets of 44 points, checked by component tests and by Maestro selectors; no automated audit tool at first. Why: what both platforms' guidelines ask, at no extra tool. ADR: ADR-0106
- MOB-D28 (by: agent, proposed, **P3**): client-only state in React state and context; no global store library until a real need (the web's rule, ADR-0024). Alternative: Zustand from the start. ADR: none
- MOB-D29 (by: agent, proposed, **P3**): phones in portrait first; tablets get the phone layout; no landscape-specific layout. Why: the default screens are forms. ADR: none
- MOB-D30 (by: agent, proposed, **P3**): placeholder icon, adaptive icon and splash screen shipped in `mobile/assets/`; each variant has its own name and identifier suffix. ADR: ADR-0110
- MOB-D31 (by: agent, proposed, **P2**): the mobile end-to-end flows run against the reference backend only; the other backends are held to the contract by the conformance suite. Why: an emulator job per backend triples the slowest job for little proof. ADR: ADR-0131, ADR-0109 (confirmed by MOB-D37)
- MOB-D32 (by: agent, proposed, **P3**): the React Compiler follows the web application's setting (off until the web turns it on). Why: both applications behave alike; Expo's documentation still calls it an experiment. ADR: ADR-0138
- MOB-D33 (from consolidation, R19, **P3**): the mobile framework record is ADR-0138, not ADR-0101. Why: ADR-0005 says the second record to merge renumbers, and the end-to-end stack record, in an open pull request, keeps 0101. In the mobile documents "ADR-0101" now always means the end-to-end stack (among the mobile records, cited only in ADR-0109). ADR: ADR-0138
- MOB-D34 (from consolidation, R1, R2, R16, **P1**): the contract is the committed files of `contract/`, owned by no backend. The client in `packages/api-client` is generated from `contract/openapi.json`; the schemas of released application versions and their exceptions list are kept in `contract/releases/`; the backoffice's client is `packages/operator-api-client`, from `contract/openapi-operator.json`, and is not shared with the mobile application. Why: the contract must survive the deletion of any backend, and a derived project that keeps Nest.js or Rust generates the same files from it. Changes the draft's "the reference OpenAPI document". ADR: ADR-0120, ADR-0104, ADR-0111
- MOB-D35 (from consolidation, R3, R4, R17, **P1**): the mobile additions to the contract are accepted as listed in Contracts, and each has a `CONF-` case in the conformance suite: TypeScript with Vitest, in `conformance/`, black-box, run against each backend's image. The two `/.well-known/` routes are covered although they are outside the OpenAPI document. What HTTP cannot see (the token absent from logs, span attributes, a start-up refusal) is a `CASE-` each backend tests itself. Why: the suite is the proof that three backends behave alike; the draft only said "the conformance suite covers them". ADR: ADR-0124, ADR-0107, ADR-0111, ADR-0135
- MOB-D36 (from consolidation, R5, R13, **P1**): the mobile work starts once the example feature (`items`) exists and is built on FastAPI first, except MOB-S1 (the workspace, `packages/api-client` moved out), which may be done early, during the base's first steps, with the contract work (R39). On Nest.js and Rust the mobile routes are those backends' last slices, and dated declared gaps until then; Nest.js starts once the bearer routes of MOB-S4 exist on FastAPI. Why: the reference backend never waits, and every authentication change made after a backend starts is paid again in it. Changes the draft's default of MOB-Q4 for every slice but S1. ADR: ADR-0125, ADR-0107
- MOB-D37 (from consolidation, R12, **P2**): in the merge queue the Maestro flows run on the reference backend only; each other backend gets one smoke journey there, in the browser, and no mobile flow. Why: confirms MOB-D31 and says what the other backends do get. ADR: ADR-0123, ADR-0109
- MOB-D38 (from consolidation, R14, R17, **P1**): operators are a separate identity; nothing in the mobile contract uses a session "audience" or an operator grant on an account, and the operator API never accepts the bearer transport. Why: isolation by construction; a bearer token, which lives a year on a phone, can never reach the operator routes. The draft did not rely on an audience; the rule is now written (ADR-0107, contract point 11). ADR: ADR-0107, ADR-0116
- MOB-D39 (from consolidation, R18, R21, **P2**): one pnpm version for the whole workspace, pinned once: pnpm 12 if the check of MOB-S3 passes with Expo's tools, else pnpm 11 everywhere until Expo documents 12. ADR-0102 also carries the Nest.js backend's needs: `backend-nest`, `packages/auth-nest` and `conformance` as members, `zod` 4 in the catalog, a named catalog entry for TypeScript, one allow-list for dependency build scripts. Why: one record for the workspace, whoever its members are. ADR: ADR-0102
- MOB-D40 (from consolidation, R25 and the backoffice's cross-spec impact, **P3**): a desktop shell always uses the bearer transport, never a cross-site cookie, and the backoffice gets no desktop shell; the mobile application reads the `maintenance` and `announcement` fields of `GET /api/config` (ADR-0119) and shows a waiting screen or a banner, both delivered by the backoffice slice BKO-S9 (R40). Why: one transport for everything that is not a browser page on the API's origin; one configuration address for everything the application must learn before signing in. ADR: ADR-0137, ADR-0111

## Rejected alternatives

- Flutter, Kotlin Multiplatform, two native applications: rejected because nothing is shared with the web and a second language is added (ADR-0138).
- Capacitor, Tauri mobile, a PWA only: rejected as the default because the interface is a web view or the browser; Capacitor stays the documented second option (ADR-0138).
- React Native without a framework: rejected because native projects are maintained by hand (ADR-0138).
- A universal application (Expo web, Solito, One, Tamagui, React Strict DOM): rejected because it replaces the accepted web stack and the tools are not mature (ADR-0130).
- Nx: rejected because it duplicates mise and `ci_plan.py` (ADR-0102).
- Turborepo: rejected for now because nothing is slow enough to cache; it stays the first candidate (ADR-0102).
- Separate repositories: rejected because an API change becomes several pull requests through a published client (ADR-0102).
- `apps/` and `packages/`, or a `js/` subtree: rejected because every existing path would change for no check (ADR-0103).
- A mobile add-on, a generator, a second foundation: rejected because untested code rots, or two products to keep in step (ADR-0131).
- React Navigation used directly, React Native Navigation: rejected because navigators and links are kept in sync by hand, or sit outside Expo's generated projects (ADR-0105).
- NativeWind, Unistyles, a full component kit: rejected because of two Tailwind majors (its Tailwind 4 line is still a release candidate), a second styling language, or an imposed theming model; plain `StyleSheet` is kept as the serious alternative (ADR-0106).
- One sign-in route with two answer shapes, cookies on mobile, the backend as an OAuth server, refresh-token rotation, the application as its own OIDC client, providers' native SDKs: rejected because of imprecise types, storage that is not secure, a server to write three times, a second token model, or a second validation of providers (ADR-0107).
- i18next on mobile only, or everywhere; Lingui: rejected because of two message formats, or reopening an accepted decision (ADR-0108).
- Vitest with a community adapter, no component tests, Detox, Appium, ESLint with Prettier: rejected because of a beta adapter, feedback only in the merge queue, no support for the current React Native, set-up weight, or a second linter (ADR-0109).
- A build service or macOS runners required by the foundation: rejected because of an external account or cost in front of every merge (ADR-0110).
- A versioned API, header versions, or no compatibility rule: rejected because of versions kept forever in three backends, or failures with no message (ADR-0111).
- An ad SDK, a push sender or a crash-reporting SDK built into the foundation: rejected because each needs an external account or brings store declarations to products that do not use it (ADR-0112, ADR-0132, ADR-0134).
- A persisted cache by default, offline-first: rejected because of personal data at rest and rules to forget, or a different architecture (ADR-0133).
- OpenTelemetry on the device: rejected because it is not supported on React Native today (ADR-0134).
- A private link scheme in released builds, association files as static web files: rejected because any application can take the link, or one build per environment (ADR-0135).
- Certificate pinning, root detection, biometric lock by default: rejected because each can lock out honest people (ADR-0136).
- React Native for Windows and macOS for desktop: rejected because the ports lag and the mobile interface is the wrong start (ADR-0137).
- A desktop shell on the cookie, with CORS or a cross-site cookie: rejected because ADR-0018 excludes cross-site cookies and the bearer path exists and is tested (ADR-0137).
- The mobile flows on every backend in the merge queue, or a conformance suite in Python or on Playwright's runner: rejected because the emulator job would triple, and because every derived project keeps the TypeScript toolchain and no browser is involved (ADR-0123, ADR-0124).
- Every backend following each mobile contract change in the same pull request: rejected because the reference backend would wait for the slowest one; dated declared gaps instead (ADR-0125).

## Slices

Feature flag: none — the mobile application is not part of the deployed image, and the bearer routes have their own setting, off by default, answering `404` (ADR-0107).

| Slice | Behavior | Requirements | Safe on main | PR | Report | Status |
|---|---|---|---|---|---|---|
| MOB-S1 | The workspace: root `pnpm-workspace.yaml` and lockfile, the catalog, `packages/api-client` moved out of the web application, the boundary rules, the CI plan, the image build and the scans adapted | MOB-R3, MOB-R4 | Usable alone: no behavior changes | | none | todo |
| MOB-S2 | The application shell, without a native build: `mobile/` with the placeholder main screen (signed out), a call to `GET /api/config` through the shared client with its time limit and its offline and error states, messages and the device language, `packages/theme` moved out of the web application with light and dark, one copied component; lint (with the check of Biome's rules), type check and `test:mobile` | MOB-R2, MOB-R5, MOB-R13, MOB-R16, MOB-R17, MOB-R21, MOB-R25, MOB-R26, MOB-R33 | Usable alone: nothing deployed changes | | [report](../reports/MOB/S2_2026-12-26-0147Z_none_theme-package.md) | in review |
| MOB-S3 | The native build: `setup:mobile`, `dev:mobile`, the four variants with placeholder icon and splash, one Maestro flow in the merge queue; the checks of ADR-0106 and ADR-0108 on an Android build; the checks of ADR-0102 (pnpm version, catalog references) | MOB-R1, MOB-R2, MOB-R13, MOB-R29 | Usable alone | | none | todo |
| MOB-S4 | Bearer issuance in the reference backend's authentication package: the sibling sign-in route, the setting, lifetimes per transport, the client name on sessions, the security tests; the cases HTTP can see written as `CONF-` cases in `conformance/auth/`, the column added to `contract/schema.sql`, the settings to `contract/settings.md` | MOB-R11, MOB-R12, MOB-R28 | Usable alone: off by default | | [sign-in](../reports/MOB/S4_2026-12-25-0112Z_none_bearer-sign-in.md), [transport](../reports/MOB/S4_2026-12-25-0325Z_none_bearer-transport.md), [lifetimes](../reports/MOB/S4_2026-12-25-0523Z_none_bearer-lifetimes.md), [requests without origin](../reports/MOB/S4_2026-12-25-0610Z_none_bearer-requests-without-origin.md) | in review |
| MOB-S5 | Sign in and sign out on mobile: secure storage behind its interface, the first-launch clean-up, the signed-in group, the signed-in main screen, the `401` path, API errors shown from their codes; `packages/messages` (the API error messages, moved out of the web application) and `packages/shared` (the problem parser, the purity rules), at their first shared use | MOB-R4, MOB-R6, MOB-R7, MOB-R8, MOB-R12, MOB-R22, MOB-R27 | Usable alone | | none | todo |
| MOB-S6 | Sign up from the application, the profile screen with its form (idempotency key, concurrent-edit conflict), the language change, and the links to the web's password reset and account deletion pages | MOB-R9, MOB-R10, MOB-R20, MOB-R26, MOB-R32 | Usable alone | | none | todo |
| MOB-S7 | Version gate: the headers, the `mobile` object of the configuration, the update screen, the refresh on return to the foreground, the API's refusal with its `CONF-` cases, the kept schemas in `contract/releases/` and their comparison in CI | MOB-R14, MOB-R15, MOB-R21, MOB-R23 | Usable alone: the minimum defaults to the first version | | none | todo |
| MOB-S8 | For projects: the build service template, the steps and the store checklist in `docs/starting-a-project.md`, `docs/mobile-security-checklist.md`, the removal list and the scheduled job that applies it | MOB-R18 | Usable alone: documents and one scheduled job | | none | todo |
| MOB-S9 | Sign-in through an external provider on mobile: the start with a challenge, the callback's second ending, the exchange with its `CONF-` cases against the mock provider, the system browser session | MOB-R19 | Usable alone: providers are off by default | | none | todo |
| MOB-S10 | Links: the two association routes in the reference backend, their `CONF-` cases in the conformance suite, the router's handling of an incoming address behind the session guard | MOB-R30, MOB-R31 | Usable alone: `404` while the settings are empty | | none | todo |
| MOB-S11 | Failure handling: the root error boundary and its screen, the crash-reporting interface with its no-op implementation and its three call sites, the test of the release configuration | MOB-R24, MOB-R29 | Usable alone | | none | todo |

### Slicing rationale

The work starts once the example feature (`items`) exists and is built on the reference backend (MOB-D36), except S1. S1 changes no behavior and moves the generated client, the file every later slice imports, so it goes first and alone; it may be done early, during the base's first steps, with CTR-S1 (R39). S2 is the simplest complete path of the application in JavaScript (a screen, a call, a message, a style, an error state) and runs wherever the web's checks run; it moves the theme file out of the web application. S3 adds the slow part, the native build, and carries the checks whose failure would change other records (styling, translation, package manager), before any real screen is built. S4 is backend only and is the contract gate: its tests are approved first, and the same cases enter the conformance suite as `CONF-` cases so that the Nest.js and Rust backends implement them identically. Those backends do so in their own last slices (NEST-S8 in the Nest.js spec, RUST-S8 in the Rust spec); until then the cases are gaps they declare with an end date, and the Nest.js backend starts only once S4 exists on FastAPI. The slices that add to the contract (S4, S7, S9, S10) each deliver their `CONF-` cases with the reference backend's code. S5 and S6 are the screens the goal names; the last planned move of web files is in S5. S7 can come any time after S5 and must be merged before a first store release. S8 is documents and the job that keeps the removal list true. S9 waits for the provider adapter; S10 can precede it (S9 needs the verified link only in distributed builds; its own test uses the private scheme of the `e2e` build). S11 can come any time after S5. Each slice leaves `main` releasable: the image never contains the mobile application, the bearer routes are off by default, the association routes answer `404` without settings, and the version gate of S7 refuses nobody while the minimum is the first version.

Push notifications (ADR-0132), ads (ADR-0112), over-the-air updates and a crash-reporting SDK have no slice: they are built by the project that needs them.

## Contracts

### What the mobile application needs from the API, whatever the backend

Everything below is part of the one HTTP contract, written in the files of `contract/` (ADR-0120): the routes in `contract/openapi.json`, the error codes in `contract/problem-codes.json`, the rules OpenAPI cannot express in `contract/behavior-cases.md`. Every new or changed point (2 to 6, 8, 10, 12, 13, and the `mobile` object of 1) has a `CONF-` case in the conformance suite (`conformance/`, ADR-0124), or a `CASE-` of `contract/behavior-cases.md` where HTTP cannot see it; the points that already exist in the base are covered by the base's own cases. A backend that passes the suite on these points works with the mobile application unchanged. On Nest.js and Rust these points are declared gaps until those backends' last slices (ADR-0125). Route addresses marked *proposed* are aligned with the base's names before MOB-S4 (MOB-Q20).

| # | Need | Detail | Status in the base | Slice |
|---|---|---|---|---|
| 1 | Configuration | `GET /api/config`, public: enabled languages, active sign-in providers, feature flags (existing); plus `mobile: { android: { min_supported_version, latest_version, store_url }, ios: { … } }`. Later, when built: `push: { enabled }`, `ads`. From the backoffice spec (ADR-0119): the `maintenance` and `announcement` fields, which the application reads to show a waiting screen or a banner | Exists (ADR-0082); `mobile` object new (ADR-0111); `maintenance` and `announcement` fields from the backoffice spec | S2, S7 |
| 2 | Bearer sign-in | `POST /api/auth/sign-in/bearer` *(proposed)*, body `{ email, password, client_name }`; `200` with `{ token, expires_at }` and the account fields of the cookie route; no `Set-Cookie`; same failures and rate limits as the cookie route; `404` while the setting is off | New (ADR-0107) | S4 |
| 3 | Bearer transport on every authenticated route | `Authorization: Bearer <token>`; `401` with `WWW-Authenticate: Bearer` and a problem body when missing, unknown, expired or revoked; a request with both a cookie and a bearer token refused with `400`; a token refused on the other transport; the value never logged (a `CASE-`: HTTP cannot see it). Public API only: the operator API (`/api/operator`) never accepts it | Planned in ADR-0018, built here | S4 |
| 4 | Session lifetimes per transport | Bearer: idle 90 days, absolute one year, both settings; start-up refuses idle above absolute. A sensitive change ends the other sessions and keeps the current bearer token | New (ADR-0107) | S4 |
| 5 | Requests with no `Origin` and no cookie | Accepted on every route, those used signed out and those called with a bearer token (they cannot come from a browser page); a cookie of any name with no `Origin` is refused, so the application sends no cookie and stores none it receives, such as a proxy's (intended means: `credentials: "omit"`, to check on a real build in S5); the mandatory custom header of ADR-0018 still required; no CORS needed | Changes ADR-0018's CSRF text | S4 |
| 6 | Client name on a session | `client_name`, at most 100 characters, validated, stored in a nullable column of `sessions` (in `contract/schema.sql`; one migration per backend, with its own tool) | New | S4 |
| 7 | Routes shared with the web, called with the bearer token | Start a sign-up (email); sign out; sign out everywhere; read the current account and profile; update the display name (`PATCH`, `ETag` and `If-Match` per ADR-0067); update the language setting | Exist (C02, C04) | S5, S6 |
| 8 | Version gate | Request headers `App-Platform` (`android`, `ios`) and `App-Version` (`MAJOR.MINOR.PATCH`) parsed identically; a bearer request below the minimum, or without valid headers, gets `403` with code `app_update_required`, except on `GET /api/config` and sign-out; start-up refuses a minimum above the latest (a `CASE-`) | New (ADR-0111) | S7 |
| 9 | Errors | `application/problem+json` with `code`, `params`, `errors[].location`, `errors[].code`, `request_id`; headers `Retry-After` and `WWW-Authenticate` preserved; a new code may appear at any time (the application shows a generic message) | Exists (ADR-0083) | S5 |
| 10 | Request identifier | The header the web application sends, validated by the server, echoed as `request_id` in problem bodies; `App-Platform` and `App-Version` recorded on the request span and as a metric dimension (ADR-0134; a `CASE-`: HTTP cannot see a span) | Exists (ADR-0050); span attributes new | S5, S7 |
| 11 | Replays and conflicts | `Idempotency-Key` accepted on creations (ADR-0068); `412` and `428` on concurrent edits (ADR-0067) | Exist | S6 |
| 12 | Provider sign-in for the application | `GET /api/auth/providers/{provider}/start?transport=bearer&code_challenge=…&code_challenge_method=S256` *(proposed)*; the callback, for such a flow, sets no cookie and redirects to the configured return address with a single-use code (60 seconds, stored hashed) or an error code; `POST /api/auth/providers/exchange/bearer` *(proposed)*, body `{ code, code_verifier, client_name }`, answer as in 2 | New (ADR-0107), changes ADR-0017's callback | S9 |
| 13 | Association files | `GET /.well-known/assetlinks.json` and `GET /.well-known/apple-app-site-association`: JSON from settings (Android package and certificate fingerprints, iOS application identifiers, path patterns), no redirect, no authentication, before the web fallback; `404` when unset. Not under `/api`, so not in the OpenAPI document: the conformance suite tests them directly, as `CONF-` cases | New (ADR-0135) | S10 |
| 14 | Web pages the application opens | Complete a sign-up, reset a password, delete the account: pages of the web application, at stable addresses, usable on a phone-sized screen | Exist (C01); the phone-size requirement is new | S6 |
| 15 | Push registration (reserved, not built) | `PUT` and `DELETE /api/account/push-device`; table `push_devices` with a cascade from `sessions`; a `PushSender` interface. Not in the files of `contract/` until a project builds it | Reserved (ADR-0132) | none |
| 16 | Compatibility rule | No removal or narrowing of anything in the schema of a supported released application version (the files of `contract/releases/` compared with `contract/openapi.json`); the header names, the `mobile` fields of the configuration, the problem envelope and `app_update_required` never change incompatibly | New (ADR-0111) | S7 |

Database changes, the same contract schema for every backend (`contract/schema.sql`, ADR-0121; each backend writes its own migration and CI compares the result): one nullable column `client_name` on `sessions` (S4); storage of the single-use exchange code and of the application's PKCE challenge with the package's other tokens and short-lived records (S9); `push_devices` only when a project builds push.

Settings every backend reads (their names are written once, in `contract/settings.md`; the conformance stack sets them in `contract/conformance.env`): bearer issuance on or off; bearer idle and absolute lifetimes; the mobile return address of provider sign-in; minimum and latest versions and store address per platform; the Android package name and certificate fingerprints, the iOS application identifiers and the link path patterns.

### Other contracts

- `packages/api-client`: the generated client's new place (S1), generated from the committed `contract/openapi.json`. The generator's configuration stays inside this package (and `packages/operator-api-client`, the backoffice's): `@hey-api/openapi-ts` looks stalled and may have to be replaced (ADR-0104).
- `packages/shared`, `packages/messages`, `packages/theme`: created at their second use (S2, S5).
- `contract/releases/`: the kept schema of each released application version and the exceptions list beside them (S7).
- `conformance/`: the `CONF-` cases of this spec's additions, delivered by S4, S7, S9 and S10 with the reference backend's code; the mock OIDC provider is reachable by the conformance stack.
- On the device, one small interface per platform service in `mobile/src/lib/`: session storage (S5), crash reporting (S11); push and ads when built.
- For a project, not the foundation: the values of the association files, tied to the application's signing key (ADR-0135).
- The waiting screen for maintenance mode and the announcement banner are delivered by the backoffice slice BKO-S9 (ADR-0119), on mobile only where the mobile application exists by then. Both are read from the `maintenance` and `announcement` fields of `GET /api/config`, which stays served during maintenance; the other public routes, except health and webhook reception, then answer `503` with the code `maintenance`, shown by the same screen.

## Test plan

"Conformance" below means `CONF-` cases of the suite in `conformance/` (TypeScript with Vitest, ADR-0124), run against every backend; "integration" means the reference backend's own tests. The Maestro flows ("e2e") run in the merge queue on the reference backend only (ADR-0109).

| Requirement | Level(s) | Tests |
|---|---|---|
| MOB-R1 | e2e (CI job) | The Android build and one flow in the merge queue |
| MOB-R2 | CI | The existing jobs on a runner without the toolchain; `setup` installs no mobile dependency |
| MOB-R3 | unit, e2e | The web application's existing suites, unchanged |
| MOB-R4 | unit (tool configuration) | One deliberate fault per rule, as `scripts/tests/test_lint_rules.py` does |
| MOB-R5 | unit (components), e2e | Component test of the main screen; Maestro reference flow |
| MOB-R6 | integration, e2e | The package's tests for the bearer route; Maestro: sign in, restart |
| MOB-R7 | unit (components), e2e | Signed-in main screen; Maestro reference flow |
| MOB-R8 | unit, e2e | The `401` path and the offline sign-out with a mocked network; Maestro: sign out |
| MOB-R9 | unit (components), e2e | Profile form states; Maestro: change the display name |
| MOB-R10 | e2e | Maestro: start a sign-up, find the email in Mailpit |
| MOB-R11 | integration (security suite), conformance | `404` when off; cookie and bearer together refused; a token on the other transport refused; each lifetime; the sessions left by an email change; a request with neither `Origin` nor cookie, with and without the custom header |
| MOB-R12 | integration (security suite), unit | The token absent from server logs and spans; never passed to plain storage, navigation or the reporting interface |
| MOB-R13 | unit, device | The acceptance tests of ADR-0076 that apply, under Jest and on the Android build |
| MOB-R14 | integration, conformance, unit | The API's refusal and its exempt routes; the update screen |
| MOB-R15 | CI | A deliberately breaking schema fails the job, against an old and a recent kept schema; the same removal passes once declared in the exceptions list |
| MOB-R16 | unit (components) | Failed, timed-out and offline request states, with the network state replaced |
| MOB-R17 | unit (components), e2e | Roles and labels queried by Testing Library; Maestro finds elements by label |
| MOB-R18 | CI (scheduled) | The removal list applied; every remaining check passes |
| MOB-R19 | integration, conformance, e2e | The exchange and its refusals (wrong verifier, used code, expired code); Maestro against the mock provider, on the `e2e` build and its private-scheme return address |
| MOB-R20 | unit (components) | The two links open the configured web addresses |
| MOB-R21 | integration, unit | Headers present on every call of the client set-up; a response "from the future" renders |
| MOB-R22 | unit | The shared parser on a problem body, an unknown code, an HTML `502`, no body; a field error placed under its field |
| MOB-R23 | unit | A foreground event refetches a stale query and the configuration; a raised minimum shows the update screen |
| MOB-R24 | unit | A component that throws shows the error screen; the reporter receives the error and none of the forbidden values |
| MOB-R25 | unit, device | Token values in light and dark; part of the check of ADR-0106 |
| MOB-R26 | unit | Device language enabled, not enabled, account setting, change persisted |
| MOB-R27 | unit | First-launch flag absent with a stored token: the token is cleared |
| MOB-R28 | integration, conformance | The client name stored, limited and validated |
| MOB-R29 | unit (configuration), device | The generated configuration of each variant: identifiers, plain-HTTP rule, link schemes; two variants installed together |
| MOB-R30 | integration, conformance | Both addresses: content from settings, content type, no redirect, `404` when unset, not shadowed by the web fallback |
| MOB-R31 | unit | An incoming address signed out, then signed in; an unknown address |
| MOB-R32 | unit | A retried submission sends the same key; a new submission a new one |
| MOB-R33 | unit (tool configuration), review | A `fetch` outside the client set-up fails the lint; the Contracts list compared with the calls in a review of each slice |

## Glossary additions

Applied to `docs/glossary.md` when this spec is approved (ADR-0090): *web application* (the browser client, `frontend/`); *mobile application* (the Android and iOS client, `mobile/`); *main screen* (the mobile counterpart of the main page); *bearer session* (a session whose token is sent in the `Authorization` header); *application version* (the version of an installed mobile application, as shown in the store); *build variant* (one of `development`, `e2e`, `preview`, `production`); *verified link* (an HTTPS address the system has checked as belonging to the application); *push device* (the registration of one session's device for notifications); *placement* (a named slot where an ad may appear).

## Closing

## Consolidation notes

- final check: MOB-S1 may be done early, during the base's first steps (MOB-Q4, MOB-D36, slicing rationale), R39.
- final check: the maintenance screen and the announcement banner are delivered by BKO-S9 and read the `maintenance` and `announcement` fields of `GET /api/config` (MOB-D40, Contracts), R40.
- final check: an addition HTTP cannot see has a `CASE-`, not a `CONF-` (MOB-R33, Contracts), R32.
- final check: the Rust slice for the mobile routes is named RUST-S8, R42.
- final check: point 10 names the metric dimension of ADR-0134, as NEST-S8 and RUST-S8 do, R17.
