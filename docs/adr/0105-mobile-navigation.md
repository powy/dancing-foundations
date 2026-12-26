# ADR-0105: Mobile navigation: Expo Router

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P2 (a real choice, a clear recommendation; changing it later means moving every screen file)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D5

| Option | Pros | Cons |
| --- | --- | --- |
| **Expo Router: file-based routes in `mobile/src/app/` (chosen)** | The default of a new Expo project, versioned with the SDK (58.1.0); a screen is a file, as in the web application (ADR-0023), so both trees read the same way; every screen has an address, which gives deep links without a separate table (ADR-0135); native stacks, and native tabs stable since SDK 58 | Typed routes are still marked beta; tied to the SDK's rhythm; since SDK 56 it no longer sits on React Navigation, and SDK 58 removed most of the React Navigation API it had kept, so code and libraries written for React Navigation need adapting |
| React Navigation 7, used directly with its static configuration | The long-standing standard, known by most React Native developers; types inferred from the configuration | Navigators and the deep-link table are written and kept in sync by hand; version 8 is still in alpha and changes the API; no longer what Expo's own router builds on, so the two are drifting apart |
| React Native Navigation (Wix): every screen a native view controller | The most native behavior and memory use | Its own native set-up outside Expo's generated projects, against ADR-0138; a smaller community; no file-based routes |

**Justification.** The web application's router, TanStack Router, does not run on React Native (it depends on `react-dom`), so the question is which mobile router keeps the two applications closest in shape. File-based routes do: a page of the web application and a screen of the mobile one are found the same way, and the rule "routes compose features, features never import each other" (ADR-0003) is checked by the same tool with the same configuration. It is also the path Expo maintains and documents first, which matters more since the router and React Navigation separated.

**Rules.**

1. **Routes hold no logic.** A file in `src/app/` composes components of `features/` and reads route parameters; it is the only place that knows the address of a screen.
2. **Two groups.** `(public)/` for the screens reachable signed out, `(app)/` for the rest; the layout of `(app)/` redirects to sign-in without a session (ADR-0107). An address never grants access by itself: the API refuses what the account may not see.
3. **Addresses mirror the web's where a screen has a web page**: the profile is `/account/profile` on both (C01), so a link can later open either (ADR-0135). The organization is not in the mobile addresses at first: the application works in the personal organization (MOB-Q10); when it shows several, its addresses take the web's form, `/o/{organization_id}/…` (ADR-0054).
4. **Typed routes are turned on** (`experiments.typedRoutes`); if the beta breaks at an SDK upgrade, it is turned off for that upgrade rather than blocking it.
5. **No direct import of `@react-navigation/*`** in application code, and no library that requires it, without a note saying why: such imports "generally won't work out of the box" since SDK 56.
6. **The router's server features are not used**: no data loaders, no server rendering, no middleware, no API routes. They exist for Expo's web and server output (ADR-0130); data comes from the API through TanStack Query.
7. **The session token is never a route parameter** (ADR-0107).

**Depends on:** ADR-0003, ADR-0023, ADR-0054, ADR-0107, ADR-0130, ADR-0135, ADR-0138.

## Sources

- [Expo Router reference](https://docs.expo.dev/versions/latest/sdk/router) and [typed routes (beta)](https://docs.expo.dev/router/reference/typed-routes/)
- [Expo SDK 56: the router no longer depends on React Navigation](https://expo.dev/changelog/sdk-56) and [SDK 58: navigation core reworked, native tabs stable](https://expo.dev/changelog/sdk-58)
- [React Navigation blog (7.5 stable, 8 in alpha)](https://reactnavigation.org/blog/)
- [TanStack Router overview](https://tanstack.com/router/latest/docs/framework/react/overview)

## Changes from the previous draft

- Corrected wording: the draft said application code "cannot import React Navigation" since SDK 56. The changelog says such imports "generally won't work out of the box" and that SDK 58 removed most of the kept API; rule 5 states it as a rule with an exception path.
- React Navigation 8 is in alpha (the draft said pre-release); native tabs stable in SDK 58 added.
- Rules 5, 6 and 7 are new. Priority stated: P2.

## Consolidation notes

- **R19:** "ADR-0101" (the mobile framework) became ADR-0138. Nothing else changed.
