# ADR-0110: Mobile builds and distribution: Android built locally and in CI; signing, iOS builds, stores and over-the-air updates left to each project, with a build service as the documented path

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P1 (it decides what the foundation proves, what its CI costs, and which external accounts a project needs)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D10, questions MOB-Q5 and MOB-Q16

**What is decided.** Who builds the application, where, and how far the foundation goes. Two facts frame it. The foundation runs with no external account (the reason ADR-0017 and ADR-0020 exist), and publishing an application always needs two: Apple's developer program (99 USD a year) and Google Play (25 USD once). And an iOS build needs macOS, which the foundation cannot require: development is on Linux and WSL 2, with macOS untested (ADR-0088).

| Option | Pros | Cons |
| --- | --- | --- |
| **Split by what needs an account (chosen).** The foundation builds Android itself, locally and in CI, with no account (`expo prebuild`, then Gradle). Signing, iOS builds, store submission and over-the-air updates are set up by each project, as hosting is (ADR-0040); the documented path is Expo's build service (EAS), with its configuration file shipped as a template | A clone builds and runs the Android application with nothing to sign up for; CI proves the native build on every merge; a project gets a written path to both stores that needs no Mac | The foundation never proves a signed iOS build: the first one happens in a project; the template is exercised only when a project uses it |
| The build service for everything, from the foundation | One way to build, both platforms proven from day one | An external account and its token to run the foundation's CI; a free quota (15 Android and 15 iOS builds a month, low priority) that a merge queue exhausts in days; a queue outside the project's control in front of every merge |
| GitHub's macOS machines with Fastlane, for both platforms | No build service; everything stays in the CI already used; Fastlane is alive (2.243 on 11 December 2026) | In a private repository macOS minutes cost about ten times the Linux ones (0.062 against 0.006 USD); certificates and provisioning profiles handled by scripts the project maintains; Xcode problems debugged without a Mac |
| `eas build --local` in the project's own CI | Expo's build logic without its machines | Still needs an Expo account; no cache; iOS still needs a macOS machine |

**Justification.** The same line as hosting: the foundation proves what can be proven with no account and no Mac, and writes down the rest instead of half-building it. What it does prove is the part that breaks most often, the Android native build with its configuration plugins. For iOS, a build service is the only path that fits a Linux-only team, so it is the documented one; nothing in the code depends on it, and Fastlane on macOS runners stays possible.

## What the foundation ships

1. **`mise run setup:mobile`**, separate from `mise run setup`: it installs the mobile application's dependencies and the Java and Android toolchain, and creates an emulator. The toolchain's versions are pinned in a mise configuration of `mobile/` and the Android SDK packages in a versioned list, so the root `mise install` fetches none of it.
   - **The emulator needs hardware virtualization** (KVM on Linux). On a machine without it, such as many virtual machines and agent sandboxes, the mobile tasks stop at lint, type check, unit tests and the bundle export; a physical Android device over USB is the other way to run the application.
2. **`mise run dev:mobile`**: compiles the messages (ADR-0108), builds and installs the development build on the emulator or a connected device, and starts the bundler.
3. **Four build variants**, from `app.config.ts`: `development` (development build), `e2e` (release mode, for the end-to-end stack), `preview` (release mode, a project's test API) and `production`. Each has its own application identifier suffix, name and icon badge, so they coexist on one device.
4. **CI.** On pull requests that touch `mobile/`, a package or the API schema (`contract/openapi.json`): lint, type check, unit tests, and a production bundle export (it catches what only the bundler sees). In the merge queue, also for a change to `backend/` or `packages/auth/`: the Android `e2e` build on a Linux runner with KVM, then the end-to-end flows (ADR-0109). No signing key in CI: the build is signed with the debug key. Gradle and the Android SDK are cached between runs.
5. **`mobile/eas.json` as a template**, with a profile for each of `development`, `preview` and `production`, and `docs/starting-a-project.md` gains the steps: create the two store accounts, the build service account, the identifiers, the signing credentials (kept by the service or by the project, never in the repository), the first internal build, the first submission, and the store checklist below.
6. **A root `.easignore`**, so a build service uploads the mobile application and the packages, not the backends.
7. **Placeholder icon, adaptive icon and splash screen** in `mobile/assets/`, declared in `app.config.ts`; a project replaces the files.

## Configuration and environments

| Option for the API address | Pros | Cons |
| --- | --- | --- |
| **Fixed at build time, per variant (chosen)** | A released build can only talk to its own API; nothing to protect at run time; the usual practice | A new address needs a new build (or an over-the-air update) |
| Chosen at run time on a hidden screen | Testers switch environment without a new build | A way to point a production build at another server: a phishing aid; cached data and tokens of two environments mixed |
| Fetched from a fixed bootstrap address | One build for every environment, as the web has | A first address is still built in; a second service to keep up |

- The address is the one value the application cannot ask the API for. Everything else that differs per environment (enabled languages, sign-in providers, version gate, feature flags) comes from `GET /api/config`, as on the web (ADR-0082).
- `development` reads the address from an environment variable when the bundle is made (`EXPO_PUBLIC_API_URL`), so pointing at another machine needs no native rebuild. The Android emulator reaches the development machine at `10.0.2.2`; a physical device uses the machine's address on the local network. Plain HTTP is allowed in the `development` variant only.
- Nothing secret is ever in the build: every value compiled into an application can be read from it.
- **Any backend.** The application knows an address, not a backend: the same build works against FastAPI, Nest.js or Rust. One limit in time: on Nest.js and Rust the routes the mobile application needs (ADR-0107, ADR-0111, ADR-0135) arrive as those backends' last slices and are declared gaps until then (ADR-0125); the foundation's own flows run on the reference backend (ADR-0109).

## Version numbers

- One version, `MAJOR.MINOR.PATCH`, in `mobile/package.json`, read by `app.config.ts`: it is the store version and the `App-Version` header (ADR-0111). Both platforms carry the same version.
- The build number (`versionCode` on Android, `buildNumber` on iOS) is never written by hand: the build service increments it, or CI derives it from its run number.

## Left to each project, recorded as its own decisions

- **Signing keys** and who holds them; store listings, screenshots, privacy declarations and age rating.
- **Internal distribution** to testers. On iOS without TestFlight, each test device is registered by its identifier, at most one hundred a year.
- **Over-the-air updates** of the JavaScript (off by default; `expo-updates` is not installed).

  | Option when a project turns them on | Pros | Cons |
  | --- | --- | --- |
  | **Expo's update service (documented path)** | Works with the build service; free up to 1,000 monthly active users, then 19 USD a month (3,000) or 199 USD (50,000) plus usage | An external account; a price that grows with the audience |
  | A self-hosted server | The `expo-updates` protocol is a published specification with an example server; `hot-updater` (MIT) is a maintained alternative | A service to run and secure: it distributes code to every phone |
  | None | Nothing to run; every change goes through store review | A fix waits one to several days |

  An update cannot change native code, permissions or the SDK, and must match the native build it lands on: a project that turns updates on uses a runtime version derived from the native project (Expo's `fingerprint` policy), signs its updates, and follows the rule of ADR-0111 (an update stays within the API schema of its store version). Microsoft's CodePush service was retired on 31 March 2025 and is not an option.
- **Crash reporting** (ADR-0134).
- **Scanning the native dependencies.** The dependency scan of ADR-0078 reads the JavaScript lockfile; the Android and iOS libraries that the SDK and each native module bring are resolved at build time and are in no scanned file. A project that publishes adds a scan of the built application or of a Gradle lockfile.

## Store checklist (in `docs/starting-a-project.md`; rules as of December 2026, to re-read at each release)

- **Google Play:** target Android 16 (API level 36) for new applications and updates since 31 August 2026, which SDK 58 sets; support for 16 kB memory pages (updates refused from 1 February 2027 otherwise); a personal account created after 13 November 2023 must run a closed test with 12 testers for 14 days before publishing; the data safety form; account deletion reachable in the application and at a web address.
- **Apple:** built with Xcode 26 and the iOS 26 SDK since 28 April 2026 (the build service's image does it); a privacy manifest declaring the "required reason" APIs the application and its libraries use (declared in `app.config.ts`); privacy "nutrition labels"; account deletion started from inside the application (guideline 5.1.1(v)); an equivalent sign-in option when a third-party sign-in is offered (guideline 4.8).
- **Both:** a privacy policy address; a test account for the reviewer; the version gate present in the first submitted build (ADR-0111).

## Discussion

- **An optional iOS job.** GitHub's standard runners, macOS included, are free for a public repository. If the foundation's repository is public, a scheduled job (weekly, not blocking) can generate the iOS project and build it unsigned for the simulator, which needs no Apple account, and run the reference flow. It would catch an iOS-only break of a config plugin before a project does. It is proposed as a question (MOB-Q16), off by default, because its failures would have to be debugged without a Mac.
- **Review times** are part of every release: most Apple reviews end within one or two days, and Google's can take up to seven. This is why the API must keep serving installed versions (ADR-0111).
- **WSL 2 is not covered for the native part.** ADR-0088 holds that CI covers WSL 2 because it is the same system; for an emulator it is not, since it needs nested virtualization that a WSL 2 installation may lack. The Android build and emulator under WSL 2 are therefore untested, said as plainly as for macOS; everything that is not the emulator behaves as on Linux.
- **Install scripts.** pnpm runs no dependency's install script unless allowed (ADR-0028); the few that React Native's tooling needs are added one by one, each reviewed, to the workspace's single allow-list (ADR-0102 rule 10), which the Nest.js backend shares.
- **The package manager on the build service.** Its images ship pnpm 11; see ADR-0102.

**Depends on:** ADR-0028, ADR-0035, ADR-0037, ADR-0040, ADR-0043, ADR-0050, ADR-0078, ADR-0082, ADR-0088, ADR-0102, ADR-0107, ADR-0108, ADR-0109, ADR-0111, ADR-0125, ADR-0134, ADR-0138.

## Sources

- [Expo pricing (free and paid quotas, checked 2026-12-14)](https://expo.dev/pricing) and [plans](https://docs.expo.dev/billing/plans/)
- [EAS Build, monorepos](https://docs.expo.dev/build-reference/build-with-monorepos/), [local builds](https://docs.expo.dev/build-reference/local-builds/), [build infrastructure](https://docs.expo.dev/build-reference/infrastructure/), [internal distribution](https://docs.expo.dev/build/internal-distribution)
- [Expo Updates protocol specification](https://docs.expo.dev/technical-specs/expo-updates-1/), [custom updates server example](https://github.com/expo/custom-expo-updates-server), [`hot-updater`](https://registry.npmjs.org/hot-updater/latest)
- [Microsoft, App Center retirement](https://learn.microsoft.com/en-us/appcenter/retirement)
- [GitHub Actions runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) and [billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
- [Fastlane versions](https://rubygems.org/gems/fastlane)
- [Google Play, target API level](https://support.google.com/googleplay/android-developer/answer/11926878), [16 kB page sizes](https://developer.android.com/guide/practices/page-sizes), [testing requirement for new personal accounts](https://support.google.com/googleplay/android-developer/answer/14151465), [account deletion](https://support.google.com/googleplay/android-developer/answer/13327111), [registration fee](https://support.google.com/googleplay/android-developer/answer/6112435)
- [Apple, upcoming requirements](https://developer.apple.com/news/upcoming-requirements/), [third-party SDK requirements (privacy manifests)](https://developer.apple.com/support/third-party-SDK-requirements/), [Developer Program](https://developer.apple.com/programs/whats-included/), [App Review](https://developer.apple.com/distribute/app-review/)

## Changes from the previous draft

- New sections: configuration and environments (with the options for the API address), version numbers, the store checklist with the rules in force in December 2026, and the options for over-the-air updates with current prices.
- Prices and quotas re-checked: free plan 15 builds per platform a month and 1,000 update users; macOS minutes 0.062 USD in a private repository, free in a public one.
- New: the optional scheduled iOS simulator job for a public repository, as a question.
- `eas build --local` added as an option; icons and splash screen added to what is shipped; Gradle cache in CI.
- Crash reporting moved to its own record (ADR-0134).

## Consolidation notes

- **R5, R13:** "Any backend" now says that on Nest.js and Rust the mobile routes are those backends' last slices and declared gaps until then.
- **R18:** install scripts go to the workspace's single allow-list (ADR-0102 rule 10).
- **R1:** "the API schema" is `contract/openapi.json`.
- **R19:** "ADR-0101" (the mobile framework) became ADR-0138.
- **Own check:** the optional iOS job pointed to question MOB-Q5; the spec's question for it is MOB-Q16. Corrected.
