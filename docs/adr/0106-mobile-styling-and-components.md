# ADR-0106: Mobile styling and components: Tailwind classes on native (Uniwind), components copied into the project

- **Status:** Proposed; once accepted, subject to the check named below, as ADR-0082 is to its test
- **Date:** 2026-12-14
- **Priority:** P1 (every screen of every derived project is written in it; changing later means rewriting every component)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D6, question MOB-Q9

**What is decided.** How the mobile application's styles are written and where its ready-made components come from, given that the web application uses Tailwind CSS 4 (ADR-0026) and shadcn/ui components copied into the project (ADR-0042).

| Option | Pros | Cons |
| --- | --- | --- |
| **Tailwind classes compiled for React Native by Uniwind (free edition), and React Native Reusables for the components, copied into `mobile/src/components/ui/` (chosen)** | The same vocabulary and the same theme file as the web application, on the same Tailwind major (Uniwind supports Tailwind 4 only); components are owned and editable, as on the web; React Native Reusables is the port of shadcn/ui and supports this engine; follows the newest React Native within days (a release note for 0.89, a demo on SDK 58); about 1.65 million npm downloads a week | Version 1 dates from 2026: young; a company product with a paid edition (the free one is enough here, see below); a build-time transform that each SDK upgrade must keep working; absent from the 2025 survey, which predates it |
| NativeWind | The best-known way to write Tailwind on React Native: 42 % "have used" in the State of React Native 2025 survey, about 2.8 million downloads a week | Its stable line (4.2) works with Tailwind 3 only, so the repository would hold two Tailwind majors and two theme formats; its Tailwind 4 line (version 5) is still a release candidate marked "not intended for production use", after more than a year in pre-release |
| React Native's own `StyleSheet`, with a typed theme object | No dependency and no transform: nothing can break at an SDK upgrade; what 90 % of React Native developers have used | A second way to write styles, unlike the web's; tokens exported to a second format; every component written from nothing, with its accessibility |
| Unistyles 3 | Fast (styles applied in native code, no re-render); typed themes and breakpoints; actively maintained | Not Tailwind: the `StyleSheet` vocabulary, so the same second language as the option above, plus a native module |
| A full kit with its own styling system (Tamagui 3, gluestack-ui 5, React Native Paper) | Many components ready on day one; Tamagui also targets the web | Their look and theming model are imposed, the cost ADR-0026 refused for the web; Tamagui's value is a shared web and native interface, which ADR-0130 does not take; gluestack-ui 5 itself now sits on NativeWind 5 or Uniwind, so it adds a layer over the same choice |

**Justification.** The reasoning of ADR-0026 and ADR-0042 holds on mobile: styles next to the markup, tokens in one place, components owned by the project. Among the engines that do this, the one that reads the same Tailwind major and the same theme file as the web application is chosen, so that "one theme" is a fact and not a conversion. On the owner's criteria: employability comes from Tailwind itself (the skill carries over from the web, whatever the engine); dynamism favors Uniwind, which is where the Tailwind-on-native effort is moving (React Native Reusables and gluestack-ui both support it); flexibility is kept because the class names are the same under NativeWind 5, so the engine can be swapped with a configuration change, not a rewrite of screens.

**This is the least certain of the mobile records, and plain `StyleSheet` is a serious alternative.** The foundation ships a handful of screens, and its stated aim is foundations that do not need rewriting; a styling engine that is about a year old is a risk at each SDK upgrade, and plain `StyleSheet` has none. The choice rests on what a derived project does next: it builds many screens, mostly written by agents that know Tailwind and the copied components, and a second styling language beside the web's would be a daily cost. If the owner weighs upgrade safety above that, `StyleSheet` is the answer (MOB-Q9).

**The check this record is subject to** (with the native build, MOB-S3). On an Android development build: the shared theme file gives the same colors and spacing as the web; dark mode follows the system; three components of React Native Reusables (a button, a text field, a dialog) render and pass their accessibility test; the production bundle builds. The same on iOS by the first project that builds it. If it fails: NativeWind 5 if it is stable by then, else `StyleSheet`; this record is superseded before more screens are built.

**Rules.**

1. **One theme.** Colors, radius, spacing and fonts are declared once, in the CSS theme file of `packages/theme` (ADR-0104), imported by the web application's styles and by the mobile engine. A token is never written as a literal in a component (the linter's rule against literal colors, ADR-0109).
2. **Components are copied, not installed**, into `mobile/src/components/ui/`, and updated deliberately, as on the web (ADR-0042). Only the components a screen uses are copied.
3. **Only the free edition's features.** Nothing in the foundation requires Uniwind Pro (its native engine, animation classes and theme transitions are paid, 99 USD per seat per year). A project may buy it; the foundation must build without it.
4. **Platform components first.** A screen uses the platform's navigation bars, tabs, sheets and pickers through the router and the library; a custom one needs a reason.
5. **Accessibility is tested.** Every interactive component carries a role and a label, checked by its unit test (ADR-0109); the text scales with the system's font size; touch targets are at least 44 by 44 points (iOS) and 48 by 48 dp (Android).
6. **Light and dark from the start**, following the system setting, with the same two token sets as the web.

**Discussion.**

- **The health of React Native Reusables.** Its repository is active (8.8k stars, not archived), but its command-line tool was last published in March 2026 and its primitives (`@rn-primitives/*`, about 1 million downloads a week) in July 2026. Because components are copied, a stall costs little: the copied files keep working and belong to the project. The primitives are a real dependency; if they stopped following React Native, the few used (dialog, select, slot) would be replaced by the platform's own or written by hand.
- **Animations and gestures** use React Native Reanimated and Gesture Handler directly when a screen needs them; they come with Expo's default template. Not styled through classes (a paid feature, rule 3).
- **Icons.** Lucide, as on the web (`lucide-react-native`), so icon names match.

**Depends on:** ADR-0026, ADR-0042, ADR-0104, ADR-0109, ADR-0130, ADR-0138.

## Sources

- [Uniwind, quick start ("only supports Tailwind 4")](https://docs.uniwind.dev/quickstart), [pricing: free and Pro editions](https://uniwind.dev/pricing), [FAQ (React Native Reusables)](https://docs.uniwind.dev/faq)
- [npm registry: `uniwind` 1.14.1 of 7 December 2026](https://registry.npmjs.org/uniwind), [`nativewind` 4.2.7 stable, 5.0.0-rc.2 of 30 November 2026](https://registry.npmjs.org/nativewind)
- [NativeWind 5: "pre-release … not intended for production use"](https://www.nativewind.dev/v5)
- [State of React Native 2025, styling](https://results.stateofreactnative.com/en-US/styling/) (the latest edition published on 2026-12-14)
- [Unistyles 3, getting started](https://www.unistyl.es/v3/start/getting-started)
- [Tamagui, installation](https://tamagui.dev/docs/intro/installation)
- [gluestack-ui 5, installation (on NativeWind 5 or Uniwind)](https://gluestack.io/ui/docs/home/getting-started/installation)
- [React Native Reusables](https://github.com/founded-labs/react-native-reusables)
- [Apple, Human Interface Guidelines: accessibility (44 pt targets)](https://developer.apple.com/design/human-interface-guidelines/accessibility) and [Android, touch target size (48 dp)](https://support.google.com/accessibility/android/answer/7101858)

## Changes from the previous draft

- Checked online on 2026-12-14: Uniwind is confirmed (1.14.1, Tailwind 4 only, follows React Native 0.89); NativeWind 5 is still a release candidate, so the reason for not taking NativeWind still holds.
- New: Uniwind has a paid edition. Rule 3 keeps the foundation on the free one.
- Unistyles is now a named option; survey and download figures are given; gluestack-ui 5 is described as a layer over the same engines.
- The health of React Native Reusables is stated with its last release dates, and what a stall would cost.
- Rules 5 and 6 gain touch-target sizes and dark mode; icons are named.
- Priority stated: P1.

## Consolidation notes

- **R19:** "ADR-0101" (the mobile framework) became ADR-0138. Nothing else changed.
