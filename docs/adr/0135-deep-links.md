# ADR-0135: Deep links: verified HTTPS links whose association files the backend serves from configuration; a private scheme in development only

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P2 (a real choice with a clear recommendation; it adds two small routes to the contract of every backend)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D18, question MOB-Q7; ADR-0107 (return address of provider sign-in), ADR-0132 (the `path` of a notification)

**What is decided.** A deep link is an address that opens a given screen of the application. Three uses exist: the return of a provider sign-in (ADR-0107), tapping a notification (ADR-0132), and links in emails or on the web. This decides which kind of address the application answers to, and who publishes the files that prove the application owns its web address.

| Option | Pros | Cons |
| --- | --- | --- |
| **Verified HTTPS links (Android App Links, iOS Universal Links) on the product's own address, association files served by the backend from typed configuration; a private scheme only in the `development` and `e2e` builds (chosen)** | The system checks that the application belongs to the web address, so no other application can receive the link; one address works everywhere: it opens the application when installed, the web page otherwise; what RFC 8252 prefers for sign-in returns | Two files to publish, tied to the application's identifier and signing key, so they exist only once a project has a signed build; verification failures are silent on the device |
| A private scheme everywhere (`myapp://profile`) | Nothing to publish; works at once | Any application can register the same scheme and receive the link; the link does nothing in a browser or when the application is not installed; mail clients often do not make such links clickable |
| A link service (Branch and the like) | Deferred deep links (the link survives an installation), attribution | A third party in every link; a price; Firebase's free equivalent (Dynamic Links) was shut down in 2025 |

**Justification.** The return address of a provider sign-in needs a verified link on Android in any build that reaches people (ADR-0107), so the association files are needed whatever is decided for the other uses. Once they exist, using the same mechanism for every link costs nothing more.

**Who serves the association files.** The files live at fixed addresses on the web origin: `/.well-known/assetlinks.json` (Android) and `/.well-known/apple-app-site-association` (iOS). Their content depends on the environment (the production application and the preview application have different identifiers and keys).

| Option | Pros | Cons |
| --- | --- | --- |
| **The backend answers the two addresses from its typed configuration (chosen)** | One image for every environment, the rule of ADR-0082; values exist once, with the other mobile settings; absent configuration means `404`, so a web-only project publishes nothing | Two more routes in the contract of each backend |
| Static files in the web application's `public/` folder | No backend code | One build per environment, which ADR-0082 refused; the single-page fallback and caching rules must be told about them |
| The host or CDN serves them | Nothing in the application | Depends on the host (ADR-0040); untestable in the foundation |

**The contract (identical in every backend).**

1. `GET /.well-known/assetlinks.json` and `GET /.well-known/apple-app-site-association` answer `200` with `Content-Type: application/json`, without redirect and without authentication, a body built from configuration; `404` when the mobile settings are empty. They are handled before the web application's fallback (ADR-0082's routing rules), and are not under `/api`, so they are not in the OpenAPI document (`contract/openapi.json`): their rules are written in `contract/behavior-cases.md`, and the conformance suite (`conformance/`, TypeScript, ADR-0124) tests them directly with plain `fetch`, as `CONF-` cases: content from settings, content type, no redirect, `404` when unset, not shadowed by the web fallback, the cache header.
2. **Settings** (their names are in `contract/settings.md`): the Android package name and the SHA-256 fingerprints of its signing certificates (a list: the upload key and the store's key differ); the iOS application identifiers (team and bundle); the list of path patterns that open the application.
3. **Cache:** `Cache-Control: public, max-age=3600`. Both systems fetch the files at installation and cache them; Apple fetches through its own servers.
4. **When each backend has them.** The reference backend first. On Nest.js and Rust the two routes arrive with the other mobile routes, as those backends' last slices, and are declared gaps until then (ADR-0125).

**Rules on the device.**

1. **Which paths open the application at first:** only the return path of provider sign-in (`/app-link/auth/callback`). Email links (complete a sign-up, reset a password) stay web pages (MOB-Q7): the web page already works on a phone, and opening the application would need those screens built natively.
2. **A project widens the list of paths in configuration**, not in code: screen addresses already mirror the web's (ADR-0105), so `/account/profile` can open either. The router turns an incoming address into a screen; an address it does not know opens the main screen.
3. **A link never bypasses the session guard**: a signed-out person who opens a link to a signed-in screen signs in first, then lands on it. A link's parameters are untrusted input, parsed like any other.
4. **Email tokens stay in the URL fragment** (ADR-0050). If a project later opens such links in the application, the token is read from the fragment and never logged or kept in navigation state.
5. **The private scheme** is registered only in the `development` and `e2e` variants (ADR-0110), where no association file can exist (no stable signing key, no public address).
6. **A development build, never Expo Go**: Expo Go cannot register verified links.

**Discussion.**

- **Testing.** The foundation tests the two routes (content from settings, `404` when empty) and the router's handling of an incoming address. That the systems actually verify the link can only be tested by a project, with its signed build and its public address; `docs/starting-a-project.md` gives the commands to check it on a device.
- **The web application's "open in the application" banner** (Apple's Smart App Banner and its Android equivalents) is a project's choice.

**Depends on:** ADR-0050, ADR-0082, ADR-0105, ADR-0107, ADR-0110, ADR-0124, ADR-0125, ADR-0132.

## Sources

- [Android, verify App Links](https://developer.android.com/training/app-links/verify-android-applinks)
- [Apple, supporting associated domains](https://developer.apple.com/documentation/xcode/supporting-associated-domains)
- [Expo, Android App Links and iOS Universal Links](https://docs.expo.dev/linking/overview/)
- [Expo, development builds FAQ (Expo Go cannot use App Links or Universal Links)](https://docs.expo.dev/develop/development-builds/faq/)
- [RFC 8252, section 7: redirect addresses for native applications](https://www.rfc-editor.org/rfc/rfc8252#section-7)
- [Firebase Dynamic Links deprecation](https://firebase.google.com/support/dynamic-links-faq) (shutdown date quoted from memory, not re-checked)

## Consolidation notes

- **R3, R4, R17:** the two `/.well-known/` routes have `CONF-` cases in the conformance suite (ADR-0124), although they are outside the OpenAPI document; their rules are in `contract/behavior-cases.md` and their settings in `contract/settings.md` (R1).
- **R5, R13:** contract point 4 is new: declared gaps on Nest.js and Rust until their last slices.
