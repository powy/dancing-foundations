# ADR-0111: API compatibility with installed applications: additive changes, a minimum supported version, a blocking update screen

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P1 (part of the API contract every backend implements; what an old installed application understands can never be changed afterwards)
- **Topic:** API contract
- **Related:** spec decision MOB-D11. When accepted, it changes ADR-0082 and rule 9 of AGENTS.md (the delay before a removal, for installed applications); their text then says so

**Why it matters.** ADR-0082 keeps the API compatible with "the frontend of the previous release": an open browser tab is replaced within hours. An installed application is not. A release waits for a store review, then for each person to update, and some never do. Without a rule, removing a field breaks an unknown number of phones, with nothing on screen but an error.

| Option | Pros | Cons |
| --- | --- | --- |
| **Additive changes only, plus a minimum supported application version that the API announces and enforces (chosen)** | One API to maintain, in each backend; the web application's rule (add first, remove later) is kept and only its delay changes; a removal has a precise condition, checked by CI; an old application shows "update required" instead of failing in unknown ways | Fields stay longer before they can be removed; raising the minimum locks out the people who have not updated, so it is a product decision each time |
| Versioned API (`/api/v1`, `/api/v2`), old versions kept running | A breaking change is possible at any time; each application version talks to its own API | Every version is code to keep, test and secure, over one database schema that keeps changing, and here in up to three backends; the web application gains nothing from it; in practice old versions are kept far longer than planned |
| A version in a header or media type (date-based versions, as Stripe or GitHub do) | Fine-grained; no address change | The same cost as above, plus a transformation layer per version; built for public APIs with unknown clients, which this is not |
| No rule: release often, rely on over-the-air updates | Nothing to build | Over-the-air updates cannot follow a native change and are not turned on by default (ADR-0110); a person offline for a month still starts an old bundle |

**Justification.** The API already has one compatibility rule; installed applications need the same rule with a longer delay and an explicit end. A version number in the address would be a second mechanism, paid for on every route and in every backend, to permit breaking changes that the add-then-remove rule already makes unnecessary. The API is private to the project's own clients: the project controls both sides, which is the case where "evolve, do not version" is the usual advice.

**Rules.**

1. **The application says what it is.** Every request of the mobile application carries `App-Platform` (`android` or `ios`; another bearer client, such as a command-line or desktop client, would add its own value and its own minimum) and `App-Version`: three integers, `MAJOR.MINOR.PATCH`, the version shown in the store, compared number by number. They are diagnostic and gating data, never a credential. A bearer request without them, or with a malformed version, is treated as below the minimum.
2. **The API says what it accepts.** `GET /api/config` (ADR-0082) gains a `mobile` object with, per platform, `min_supported_version`, `latest_version` and `store_url` (the address the update screen opens; `null` until the project has a store listing). The application reads them at start and when it returns to the foreground.
3. **The minimum is typed configuration**, not a value edited at run time: it changes by a reviewed change, together with the kept schemas of rule 7. A minimum above the latest version is refused at start-up. (Maintenance mode and ads are run-time switches, ADR-0119; this is not one. The backoffice shows the minimum and latest versions read-only.)
4. **Below the minimum: a blocking screen.** The application shows "update required" with a link to the store, and nothing else. The API also refuses the requests of such a version with status `403` and a problem detail of code `app_update_required` (ADR-0083; `426 Upgrade Required` was considered and is about switching protocols, with an `Upgrade` header this answer has no use for), on every route but `GET /api/config` and sign-out, so the gate does not depend on the application's goodwill. Below `latest_version`, a dismissible notice at most.
5. **Add first; remove when no supported version uses it.** A field, a route or an accepted value is removed only when every released application version at or above the minimum has stopped using it. For what only the web application uses, the delay of ADR-0082 is unchanged, through the exceptions list of rule 7.
6. **Tolerant applications.** The mobile application ignores unknown fields and shows a generic state for an unknown value of an enumeration (a new status, a new error code, ADR-0083), instead of failing: the API can then add values without waiting for it. The generated client is configured so that reading a response never rejects one for an unknown field or value (no strict zod parsing of responses on mobile); this is tested with a response from "the future".
7. **Checked by CI, against every supported release.** At each release of the application, the API's schema of that moment (the committed `contract/openapi.json`, ADR-0120) is copied to `contract/releases/`, one file named after the release's version. A job compares the current schema with each kept one and fails on a breaking difference (a removed route or field, a new required parameter, a narrowed type): a field added after the minimum and used by a newer release is thus protected too. The job compares whole schemas, not what the application calls, so it also refuses the removal of something only the web application ever used. Such a removal is declared in an exceptions list kept beside the schemas, in `contract/releases/` (the route or field, and the reason no released application version calls it), read in review; the job fails on anything not listed. Raising the minimum deletes the kept schemas below it, and the exceptions that no longer apply, in the same change. The comparison tool is oasdiff, the one ADR-0120 already uses as a gate between two backends' documents: one pinned binary for both jobs.
8. **What can never change incompatibly.** The two header names, the `mobile` version fields of `GET /api/config`, the problem envelope and the code `app_update_required`: they are what an arbitrarily old application needs in order to learn that it must update.
9. **No store release before the gate.** A build that does not send the headers and show the screen can never be told to update: the first build submitted to a store contains rules 1 to 4.
10. **Raising the minimum is a deliberate act**, recorded with its reason: a security fix in the application, or a removal that is worth locking old versions out. Never as a side effect of a release.

**With several backends.** Rules 1 to 4 and 8 are part of the contract every backend implements. Each has a `CONF-` case in the conformance suite (`conformance/`, TypeScript, ADR-0124): the headers parsed the same way, the same `403` and code, the same exempt routes, the `mobile` object of `GET /api/config`. The refusal to start with a minimum above the latest cannot be seen through HTTP: it is a `CASE-` of `contract/behavior-cases.md`, tested inside each backend. The code `app_update_required` is in `contract/problem-codes.json` and the settings in `contract/settings.md`. Rule 7 needs no change: it compares `contract/openapi.json` with the files of `contract/releases/`, whatever backend generated them; a derived project that keeps Nest.js or Rust generates `contract/openapi.json` from that backend and keeps its releases in the same folder. On the Nest.js and Rust backends the gate arrives as that backend's last slices and is a declared gap until then (ADR-0125).

**Discussion.**

- **One version line for both platforms.** Android and iOS releases carry the same version numbers, so one set of kept schemas serves both; the minimum can still differ per platform, and the schemas are kept from the lower one.
- **Over-the-air updates do not change the version.** An update of the JavaScript alone (ADR-0110) keeps the store version, so it must stay within the kept schema of that version: it may stop using a field, never start using one newer than its release's schema without a new store version. The simple rule: an over-the-air update is a fix, not a feature that needs a new API field.
- **The stores' own update prompts** (Google Play in-app updates, a look-up of the App Store version) were considered for the screen. They tell that a newer version exists, not that the API refuses the current one, and they depend on store services. The screen uses the API's answer; a project may add the store's prompt on top.
- **Maintenance mode and the announcement** reach the application the same way (ADR-0119, backoffice spec). The mobile application reads both from `GET /api/config`: it shows the maintenance waiting screen while the `maintenance` field says the mode is on, and the `announcement` field as a dismissible banner (both delivered by the backoffice slice BKO-S9). While maintenance is on, the public API answers `503` with the code `maintenance` and a `Retry-After` header; `GET /api/config` is still served, which is how the application learns that the mode ended. Both gates leave `GET /api/config` open, for the same reason.
- **Idempotency.** An application that retries after a network loss may replay a request late; a project with an offline queue sets the idempotency window to seven days, as ADR-0079 already says.
- **Not enforced for the web.** The web application sends no version: it is reloaded, not updated (ADR-0082).
- **How long old versions live** is not known in advance; the `App-Version` header, counted in the metrics (ADR-0050), is what tells a project when a minimum can be raised.

**Depends on:** ADR-0050, ADR-0075, ADR-0079, ADR-0082, ADR-0083, ADR-0110, ADR-0119, ADR-0120, ADR-0124, ADR-0125.

## Sources

- [Apple, App Review times](https://developer.apple.com/distribute/app-review/)
- [Google Play, review times](https://support.google.com/googleplay/android-developer/answer/9859751)
- [RFC 9110, section 15.5.22: 426 Upgrade Required](https://www.rfc-editor.org/rfc/rfc9110#name-426-upgrade-required)
- [EAS Update, what an update can change](https://docs.expo.dev/eas-update/introduction)
- [Google Play, in-app updates](https://developer.android.com/guide/playcore/in-app-updates)
- [oasdiff](https://github.com/oasdiff/oasdiff) (maintenance status not re-checked on 2026-12-14; to check when the job is built)

## Changes from the previous draft

- `GET /api/config`: the version fields are grouped in a `mobile` object and gain `store_url`, so the update screen has an address to open without a new build.
- A section says what every backend must implement and what the conformance suite must cover.
- The schema compared is the committed reference OpenAPI document.
- Rule 6 names the consequence for the generated client (no strict parsing of responses on mobile).
- New discussion points: header-based versioning as an option, over-the-air updates and the kept schema, the stores' own update prompts.

## Consolidation notes

- **R1, R2:** the kept schemas are copies of `contract/openapi.json` in `contract/releases/`, with the exceptions list beside them. The Rust report proposed `backend-rust/openapi.json` for a Rust project; under R1 and R2 the file is `contract/openapi.json` whichever backend generates it.
- **R2:** the comparison tool is no longer "to choose": oasdiff, shared with ADR-0120.
- **R3, R4, R17:** "With several backends" names the `CONF-` cases, and the one `CASE-` (the start-up refusal, which HTTP cannot see).
- **R5, R13:** the gate is a declared gap on Nest.js and Rust until their last slices.
- **BKO cross-spec impact (ADR-0119):** the maintenance waiting screen and the announcement are read from `GET /api/config`; the backoffice shows the versions read-only.
- final check: oasdiff is a gate in ADR-0120, not only an explanation, R29; the `maintenance` and `announcement` fields are named and their slice is BKO-S9, R40.
