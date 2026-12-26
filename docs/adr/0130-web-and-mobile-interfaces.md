# ADR-0130: Web and mobile are two applications sharing logic, not one universal application

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P1 (the other way round would replace the accepted web application; after screens exist, merging or splitting interfaces is a rewrite)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D4 (direction chosen by the owner on 2026-12-13: both applications kept, logic shared, interface separate), question MOB-Q14. ADR-0104 says what is shared and how

**What is decided.** React Native can also produce a web application: the same screens run in the browser through React Native for Web. A "universal application" is one code base for the web, Android and iOS. This record decides whether the foundation takes that road, replacing or doubling the Vite web application, or keeps two applications that share everything except the interface.

| Option | Pros | Cons |
| --- | --- | --- |
| **Two applications: the Vite web application (unchanged) and the Expo mobile application; the API client, schemas, rules, messages and theme tokens shared as packages (chosen)** | The accepted web decisions stay (ADR-0022 to ADR-0026, ADR-0042): real HTML, shadcn/ui, TanStack Router; each interface uses its platform's own components; the contract and the rules, the parts that are costly to keep equal, exist once | Screens are written twice; a visual change is made twice |
| A universal Expo application: Expo Router for the web too (React Native for Web), the Vite application dropped | One set of screens and one router for three platforms; the web output is officially supported and server rendering became stable in SDK 58 | Replaces the whole accepted frontend stack; shadcn/ui and every DOM component library cannot be used (they render HTML elements, React Native renders its own primitives); the browser receives a native layout translated to `div`s: larger bundles and weaker accessibility and responsive behavior unless worked on, as the author of React Native for Web himself writes; tables, dense forms and data grids, which a backoffice-like product needs, have few native-first components |
| A universal interface layer beside two shells: Solito with Next.js and Expo, or Tamagui components, or One | Keeps a real web framework for the web; shares screens | Solito has had no release since October 2025; One labels itself alpha (web "developing", Android "early"); Tamagui imposes its own styling and theme model on both sides (ADR-0106); each is a bet on a small project for the most visible part of the product |
| React Strict DOM (Meta): write web-style components that also run on native | The direction Meta points to for one React across platforms | Still version 0.0.x (0.0.55, January 2026); not ready to carry a foundation |
| The reverse: the web application inside the mobile one (Capacitor web view) | One interface, the existing one | A web page in a shell, with the limits listed in ADR-0138 |

**Justification.**

1. **The base does not change unless forced**, and nothing forces it. The web application is decided, reviewed and being built on a stack chosen for the web. A universal application would reopen six accepted records to save writing a handful of screens twice.
2. **What is expensive to keep equal is not the screens.** It is the contract with the API, the validation rules, the error messages and the tokens. Those are plain TypeScript and are shared (ADR-0104). A sign-in screen on a phone is not the web form made narrower: navigation, keyboard handling, lists and gestures differ, and the best result on each side comes from its own components.
3. **The universal tools are not mature enough to be a default.** The official one (Expo web) is solid for mobile-first products. The layers that would let the web keep its quality (Solito, One, React Strict DOM) are stalled, alpha or pre-1.0. Nicolas Gallagher, author of React Native for Web, wrote in November 2025 that these abstractions bring "bundle size increases and some runtime performance overhead" on the web and that React Native code "often lacks the accessibility and responsive design optimizations required on the web".
4. **Employability.** "React web application with Tailwind and shadcn/ui" and "React Native application with Expo" are the two most common React profiles. A universal code base is a rarer set-up, and its web half teaches habits that do not transfer to ordinary web projects.

**What keeps the door open.** A project that is mobile-first and wants one code base can turn on Expo's web output in `mobile/` and drop `frontend/`; nothing in the mobile application prevents it:

- the mobile application's styles are Tailwind classes, which also work in the browser with the same engine (ADR-0106);
- screen addresses mirror the web's (ADR-0105), so links keep working;
- everything under `packages/` is platform-neutral.

The foundation does not test that path.

**Rules.**

1. **No interface code in `packages/`**: no component, no hook, nothing that imports `react-dom` or `react-native` (ADR-0104 rule 1).
2. **The mobile application does not target the web.** `expo start --web` is not a task, `react-native-web` and `react-dom` are not dependencies of `mobile/`.
3. **Parity is by feature name, not by pixel.** A feature keeps the same name and the same API calls in both applications (ADR-0103 rule 3); its screens may differ.

**Depends on:** ADR-0022, ADR-0023, ADR-0026, ADR-0042, ADR-0104, ADR-0105, ADR-0106, ADR-0138.

## Sources

- [Expo, web output and server rendering in SDK 58](https://expo.dev/changelog/sdk-58)
- [Nicolas Gallagher, "One React for web and native", 24 November 2025](https://nicolasgallagher.com/one-react-for-web-and-native/)
- [npm registry: `react-native-web` 0.21.4 of 8 October 2026](https://registry.npmjs.org/react-native-web), [`solito` 5.0.0 of 21 October 2025](https://registry.npmjs.org/solito), [`react-strict-dom` 0.0.55 of 9 January 2026](https://registry.npmjs.org/react-strict-dom)
- [One, status page (alpha)](https://onestack.dev/docs/status)
- [React Native Reusables (the React Native port of shadcn/ui, which itself is DOM only)](https://github.com/founded-labs/react-native-reusables)

## Consolidation notes

- **R19:** "ADR-0101" (the mobile framework) became ADR-0138. Nothing else changed.
