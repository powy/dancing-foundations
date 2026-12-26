# ADR-0108: Mobile translation: the same library and message format as the web (Paraglide JS), compiled by its command line

- **Status:** Proposed; once accepted, subject to the check named below, as ADR-0082 is to its test
- **Date:** 2026-12-14
- **Priority:** P2 (a real choice with a clear recommendation; the fallback is known and the check is cheap)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D8

**What is decided.** ADR-0076 chose Paraglide JS for the web application, for message functions whose keys and parameters are checked by the compiler. This decides what the mobile application uses, knowing that Paraglide documents Vite and web frameworks only: no plugin for Metro (React Native's bundler) and no React Native page.

| Option | Pros | Cons |
| --- | --- | --- |
| **Paraglide JS on mobile too, compiled by its command line before the bundler runs, with a plural-rules polyfill (chosen)** | One message format, one way to write a text, one set of checks (missing key, missing parameter, catalog comparison, pseudo-locale) across the repository; a shared catalog is possible; the output is plain functions, with no hook or provider to adapt | Not documented on React Native by its authors: no bundler plugin, so a compile step in the tasks (with its watch mode in development); plurals rely on `Intl.PluralRules`, which React Native's engine (Hermes) does not list among its supported `Intl` functions, hence the polyfill |
| i18next with react-i18next on mobile, Paraglide on the web | By far the most used on React Native (about 30 million downloads a week for react-i18next), proven on Hermes; the alternative ADR-0076 already documents; the more "employable" name | Two message formats and two sets of checks in one repository; a text shared by both applications is written twice; an agent must know which one applies where |
| i18next everywhere, replacing Paraglide on the web | One library, proven on both, the most widely known | Reopens an accepted decision, against the rule that the base does not change unless forced; a one-day check can settle the risk instead |
| Lingui everywhere | Compiled messages, documented React Native support, ICU format | Same objection: reopens ADR-0076 |

**Justification.** ADR-0076's reason was that the guarantee comes from the tool and not from attention. Keeping one format extends that guarantee to the mobile application, and lets the messages both applications must agree on (the API error codes of ADR-0083) be written once. The risk is real but small and cheap to measure: the compiled output is ordinary JavaScript modules, which Metro bundles like any other, and the one known gap (plural rules) has a standard polyfill. So it is measured first, and the fallback is written down.

**An honest note for the owner.** If the base were being decided today with mobile in scope, i18next everywhere would be a defensible choice: one library, documented on every platform. It is not proposed because the base decision is accepted and nothing forces a change. If the check below fails, the right answer is to raise that question to the base, not to live with two libraries for long.

**The check this record is subject to** (with the native build, MOB-S3; the same tests run under Jest from MOB-S2). On an Android development build, with the acceptance tests of ADR-0076 that apply: a simple message; a required parameter; a plural for 0, 1 and 2 in French and English; an API error code with parameters; a language change that persists; a missing key that fails `tsc`. The same on iOS by the first project that builds it. If compiled messages cannot run under Metro, i18next is taken for the mobile application and this record is superseded.

**Rules.**

1. **Catalogs per application, one shared.** `mobile/messages/{en,fr}.json` for the mobile texts. The messages of API error codes (ADR-0083) are identical everywhere and live in `packages/messages`, compiled once and used by every application; it is created when the mobile application shows its first API error (ADR-0104).
2. **The same writing rules** as ADR-0076: complete sentences, the French draft in the same change, no visible text in the code (the linter's rule on raw text, ADR-0109).
3. **Language.** The account's setting when signed in, else the device's language among the enabled ones (read with `expo-localization`), else English. The enabled languages come from `GET /api/config`, as on the web.
4. **No reload.** The web reloads the page on a language change; the mobile application restarts its navigation tree from the root instead, after saving the setting.
5. **Plural rules are polyfilled from the first build** (`@formatjs/intl-pluralrules` with the data of the enabled languages only), loaded once at start. It is removed the day Hermes documents `Intl.PluralRules` on both platforms and the plural test passes without it.
6. **`Intl` with the language passed explicitly** (ADR-0063). The engine's other gaps are known and avoided: on iOS no compact notation and no `signDisplay`; `formatToParts` not available everywhere. Shared formatting code does not use them; a formatting helper that needs one is tested on both platforms.
7. **Generated message functions are not committed**; `mise run dev:mobile`, the tests and the builds run the compile step first.
8. **Right-to-left languages** are not enabled or tested by the foundation (neither on the web). Layout uses `start` and `end`, never `left` and `right`, so that a project enabling one is not blocked.

**Discussion.**

- **Paraglide's version.** ADR-0076 cites Paraglide 2.21; the current version is 3.5 (9 December 2026). The web application and the mobile one use the same major, from the workspace catalog (ADR-0102). Which major the base takes is the base's matter; this record only requires that it be one. The stale version in ADR-0076 is now listed with the findings on the base's records.
- **Store listings** (name, description, screenshots per language) are not in the catalogs: they are entered in the stores by each project.

**Depends on:** ADR-0063, ADR-0076, ADR-0083, ADR-0104, ADR-0109, ADR-0138.

## Sources

- [Paraglide JS 3.5.1, README (Vite and web frameworks; no React Native section)](https://unpkg.com/@inlang/paraglide-js@3.5.1/README.md)
- [Paraglide JS, compiling messages](https://paraglidejs.com/en/compiling-messages)
- [Paraglide JS, issue 551 "Add to the React Native Directory", closed 13 October 2026](https://github.com/opral/paraglide-js/issues/551)
- [Hermes, Intl APIs (Collator, NumberFormat, DateTimeFormat; PluralRules not listed)](https://github.com/facebook/hermes/blob/main/doc/IntlAPIs.md)
- [FormatJS, Intl.PluralRules polyfill](https://formatjs.github.io/docs/polyfills/intl-pluralrules) and [React Native with Hermes](https://formatjs.github.io/docs/guides/react-native-hermes)
- [npm registry: `react-i18next` 18.0.3, `i18next` 27.2.12, `@lingui/core` 6.13.0](https://registry.npmjs.org/react-i18next)
- [Expo Localization](https://docs.expo.dev/versions/latest/sdk/localization/)

## Changes from the previous draft

- Checked online on 2026-12-14: Paraglide still documents no React Native support; Hermes still does not list `Intl.PluralRules`. The plural polyfill therefore moves from "added if the test fails" to "present from the first build" (rule 5).
- Paraglide is now at major 3; the record notes that ADR-0076 cites 2.21.
- Lingui added as an option; download figures added; a plain note says what would be chosen if the base were open.
- Rule 8 (right-to-left) is new. Priority stated: P2.

## Consolidation notes

- **R19:** "ADR-0101" (the mobile framework) became ADR-0138.
- **R26:** the note that ADR-0076 cites Paraglide 2.21 while 3.5 is current is now a finding on the base's records.
- **R9, for the reader:** the shared `.po` catalogs of `contract/emails/` are for emails rendered by the backends. They do not change this record: the applications' messages stay Paraglide catalogs.
