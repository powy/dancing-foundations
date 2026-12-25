# ADR-0107: Mobile sessions and sign-in: bearer tokens issued by their own routes, kept in the device's secure storage; provider sign-in through the backend

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P1 (it changes the authentication contract every backend implements, and the public interface of the authentication package)
- **Topic:** Authentication and organizations
- **Related:** spec decision MOB-D7, questions MOB-Q6 and MOB-Q7. When accepted, it changes ADR-0018 and C02 (bearer issuance is built; lifetimes per transport); their status lines then say so. Also changed, in the same way: ADR-0018's rotation after a sensitive change (none for a bearer session), its Origin check for requests that carry neither `Origin` nor cookie, and ADR-0017's callback, which gains an ending that opens no web session

**What is decided.** ADR-0018 fixed the model: the same opaque sessions for every client, a cookie for the web, a bearer token for mobile, kept in the Keychain or Keystore. It did not build the issuance. This record decides how a mobile application obtains its token, how long it lives, where it is kept, and how sign-in through an external provider (OIDC) works without a browser cookie. Because backends are interchangeable, everything under "Contract" is implemented identically by each of them.

## How a token is issued

| Option | Pros | Cons |
| --- | --- | --- |
| **A sibling route for the bearer transport, for each way the application opens a session (chosen).** It returns the token in its answer instead of a cookie; every other route is shared | Each route has one answer type, so the generated client is exact on both sides; the sibling is turned on by configuration, off by default: an application without a mobile client hands no token to a script; the cookie routes do not change at all | Two routes per way in, kept equal by sharing one service function |
| The same routes, with a field or header asking for a token | Fewer routes | One route with two answer shapes, which OpenAPI and the generated types express poorly; a page's script can ask the cookie route for a token, which ADR-0018 set out to keep out of JavaScript's reach |
| The cookie on mobile too, kept by the platform's HTTP stack | Nothing to build on the server | Cookie storage on native is not the secure storage ADR-0018 requires; its behavior differs between platforms and libraries; CSRF rules written for browsers would apply to a client that has no origin |
| The backend as an OAuth 2 authorization server for its own application (authorization code with PKCE, access and refresh tokens) | The standard for third-party clients; libraries on the device (`expo-auth-session`, `react-native-app-auth`) | An authorization server to write or run, in three backends, for a first-party client that can simply post its password to its own API; a second session model beside ADR-0018's |

**Justification.** The risk ADR-0018 named is an untested issuance path. A separate route makes that path explicit, typed, switchable and testable on its own, and leaves the web's path untouched.

- **Which siblings.** Sign in with a password, and the exchange that ends a provider sign-in (below). Completing a sign-up stays a web page (MOB-Q7), so it gets no sibling: a route with no client would be the untested path again.
- **Off means `404`, not absent.** The sibling routes are always in the API's schema and answer `404` while the setting is off, as a route behind a flag does (ADR-0089), so the schema and the generated client do not depend on configuration. The setting is off by default; `mise run dev` turns it on for development, the mobile end-to-end stack and the conformance stack turn it on in their own settings (`contract/conformance.env`), and a project turns it on when it ships a mobile application.

## How long a token lives

| Option | Pros | Cons |
| --- | --- | --- |
| **One opaque token that is the session, long-lived: idle expiry 90 days, absolute lifetime one year (chosen)** | ADR-0018's model unchanged: revocation is immediate, one thing to store, nothing to refresh; a phone opened once a month stays signed in | A stolen token works until it is revoked or expires; no automatic detection of a copy |
| A short access token and a refresh token rotated at each use, with reuse detection | What the OAuth security guidance (RFC 9700) asks of public clients; a copied refresh token is detected when both copies are used; a stolen access token dies in minutes | Two tokens and a rotation that must survive lost answers and parallel requests on a phone with a poor network, a known source of spurious sign-outs; a second model beside the cookie's, in three backends |
| A token bound to a key held in the device's secure hardware (proof of possession on each request) | A copied token is useless elsewhere | Signing on every request; key handling on two platforms; far beyond what the cookie transport offers |

**Justification.** The token lives in hardware-backed storage, travels only over HTTPS, and can be revoked at once from "sign out everywhere" or by an operator; that is the same protection the cookie has, with a better store. RFC 9700's rotation rule is written for OAuth clients whose access tokens cannot be revoked quickly; here every request checks the session in the database, so revocation is immediate. Rotation detects a theft that the storage makes unlikely, at a price paid by every person on a bad network. The lifetimes are settings: a sensitive product shortens them, or adds rotation with its own record (MOB-Q6).

## Where the token is kept

| Option | Pros | Cons |
| --- | --- | --- |
| **`expo-secure-store` (chosen)** | Keychain on iOS, Keystore-encrypted storage on Android, excluded from Android's backup automatically; part of the SDK (58.0.4), so upgraded with it | Values can survive a reinstall on iOS; not for large values (some iOS versions refused more than about 2 kB; the token is 43 characters) |
| `react-native-keychain` | More options (access groups, sharing between applications) | A second native library to follow, for options nothing needs yet |
| Plain or self-encrypted storage (AsyncStorage, MMKV) | Simplest; fast | Readable from a backup or a rooted device unless the key is itself in secure storage: refused by ADR-0018 |

- **Keychain accessibility:** "after first unlock, this device only". The token is not copied to a new device by a backup (the person signs in again there) and stays readable for background work such as a notification handler.
- **Behind an interface** (`mobile/src/lib/session-storage`): three functions (read, write, clear), so tests replace it and the library can change.
- **No biometric requirement on the stored value** (`requireAuthentication`): the value becomes unreadable when fingerprints or the face change, which signs the person out for no clear reason. Biometric unlock, if a project wants it, is a screen in front of the application, not a property of the token (ADR-0136).

## Contract (identical in every backend)

Route addresses below are proposals: the final names follow the cookie routes' names in C02, with the same suffix.

**How it is held equal.** The shared rules of authentication across backends are ADR-0122; this record adds the bearer part to them. The routes are in `contract/openapi.json` (ADR-0120). Every point below that HTTP can see has a `CONF-` case in the conformance suite (`conformance/auth/`, TypeScript, ADR-0124), run against each backend; what HTTP cannot see (the token absent from logs and spans) is a `CASE-` of `contract/behavior-cases.md`, tested inside each backend. The settings' names are in `contract/settings.md`, the stored form of the token and of the single-use code in `contract/stored-formats.md`, and the `client_name` column in `contract/schema.sql` (ADR-0121; each backend adds it with its own migration tool).

**When each backend has it.** The reference backend (FastAPI) is built first. On the Nest.js and Rust backends these routes arrive as that backend's last slices; until then they are gaps declared in `backend-<name>/conformance-gaps.toml`, with an end date (ADR-0125), and a project that needs the mobile application on such a backend waits for those slices.

1. **The token is the session.** The same 256-bit opaque token as ADR-0018, stored hashed, `transport = bearer`. A token is accepted only on the transport it was issued for: a bearer token sent as a cookie is refused, and the reverse.
2. **Issuance by password:** `POST /api/auth/sign-in/bearer`, body `{ email, password, client_name }`. Success: `200` with `{ token, expires_at }` and the same account fields the cookie route returns; no `Set-Cookie`. Failures: the same problem codes, rate limits (ADR-0085) and anti-enumeration behavior as the cookie route. `404` while the setting is off.
3. **Lifetimes per transport**: bearer as above; the cookie keeps ADR-0018's 90 days and 14 days idle. Four settings, with a start-up refusal if idle exceeds absolute.
4. **No rotation in place.** The cookie is rotated after a sensitive change (ADR-0018); a shared route cannot hand a new bearer token back. For a bearer session, a sensitive change (password, email) ends every other session of the account and keeps the current token. This difference is accepted and tested.
5. **Sending.** `Authorization: Bearer <token>` on every request, set in one place (`mobile/src/lib/`), over HTTPS only. A request carrying both a cookie and a bearer token is refused with `400` (ADR-0018). A missing, unknown, expired or revoked token gives `401` with `WWW-Authenticate: Bearer` and a problem body. The server never writes the header's value to a log or a span (ADR-0050).
6. **Requests without a session.** The CSRF contract of ADR-0018 concerns requests a browser makes. A request that carries an `Origin` header must pass the Origin check, as today. A request with no `Origin` header and no cookie cannot come from a page in a browser, which always sends `Origin` on an unsafe cross-origin request: it is how the mobile application reaches the routes used signed out (sign in, start a sign-up). The mobile application sends the mandatory custom header of ADR-0018 on every request, like the web application, so that rule has no exception. The rule covers every route, those called with a bearer token included, whether bearer issuance is on or off; a request with a cookie, of any name, and no `Origin` is refused. The mobile application therefore sends no cookie. No CORS header is needed for the mobile application: it is not a browser.
7. **Storing.** Only in secure storage, never in logs, crash reports, route parameters or plain storage. On the first launch after an installation, the application clears any value left by a previous installation (a flag in plain storage tells a first launch).
8. **Losing it.** A `401` clears the stored token and the cached data, and shows the sign-in screen. "Sign out" (`POST` on the existing sign-out route, with the bearer header) clears the device in every case, and deletes the session on the server when the network allows; offline, the session stays until its idle expiry or "sign out everywhere".
9. **Naming the device.** The issuance request carries `client_name` (platform and model, for example "Pixel 9, Android 16"), validated and limited to 100 characters, stored with the session: one nullable column on `sessions`, one migration. It lets a list of open sessions, on the account's pages later and in the backoffice, say which device a session belongs to. No device identifier is collected.
10. **The application identifies itself**: `App-Platform` and `App-Version` headers on every request (ADR-0111).
11. **Never on the operator API.** The bearer transport exists on the public API only. Operators are a separate identity with their own sessions, in a cookie (ADR-0116); a request to `/api/operator` carrying a bearer token is refused, whatever the token. No bearer session can ever act as an operator.

## Sign-in through an external provider

| Option | Pros | Cons |
| --- | --- | --- |
| **The backend stays the only OIDC client (chosen).** The application opens the system browser on the backend's start address; the provider returns to the backend, which validates as ADR-0017 says, then redirects to the application with a single-use code; the application exchanges it for its bearer session, proving it started the flow | One OIDC implementation per backend and one set of negative tests; the provider's secret stays on the server; one redirect address per environment at the provider; the application needs no OIDC library, only the system browser session | One more exchange to build and test, and a second ending for the callback |
| The application is itself an OIDC client (`expo-auth-session`, which Expo's guide recommends, or `react-native-app-auth`), and sends the provider's ID token to the backend | A library does the provider exchange; the usual shape when the backend is a third party's | A second implementation of the validation rules of ADR-0017 in each backend (an ID token issued to another client: audience, nonce), with the same negative cases to prove again; a public client to register at each provider, per platform |
| The providers' native SDKs (Google Sign-In, Sign in with Apple) | The smoothest experience: an account picker, no browser | One native SDK per provider, each with its own configuration and privacy declarations; not generic OIDC, so an enterprise provider still needs the browser flow |

**Justification.** The validation of a provider's answer is the part of ADR-0017 with the most negative cases; doing it once per backend, on the server, is worth one more exchange. A project that wants the native Google or Apple button adds it later beside this flow.

- **System browser, never an embedded web view** (RFC 8252): the person sees the provider's real address and their existing sign-in there. On the device: `openAuthSessionAsync` of `expo-web-browser`, which uses `ASWebAuthenticationSession` on iOS and Custom Tabs on Android.
- **Start:** `GET /api/auth/providers/{provider}/start?transport=bearer&code_challenge=…&code_challenge_method=S256`. The application generates a random verifier and sends its SHA-256 (the PKCE scheme of RFC 7636, here between the application and the backend). The backend keeps the challenge in its short-lived server-side record with `state` and `nonce`.
- **The callback's second ending.** For a flow started with `transport=bearer`, the callback sets no cookie and opens no web session. It stores a single-use code (hashed, with the package's other tokens, valid 60 seconds) and redirects to the return address from configuration, never to one taken from the request, with `?code=…` or `?error=<problem code>`. The branches that end on a page for a web flow (first arrival of an unknown sign-in method, an address that matches an existing account, ADR-0070) end on a page that says what happened and to return to the application.
- **Exchange:** `POST /api/auth/providers/exchange/bearer`, body `{ code, code_verifier, client_name }`; answer as in contract point 2. A wrong verifier, a used or expired code: one problem code, and the code is consumed.
- **The return address.** On Android, a verified HTTPS link (ADR-0135) in every build that reaches people: a private scheme (`myapp://`) can be registered by any other application on the device, which could imitate the application and receive a code for a flow it started itself; the verifier does not prevent that. On iOS, the authentication session itself receives the redirect, so another application cannot take it; the address is the same HTTPS link on iOS 17.4 or later, the private scheme before. A private scheme is accepted on Android in the `development` and `e2e` builds only (ADR-0110), which are never distributed: the foundation's own test of this flow uses it, against the mock provider.
- Built with the provider adapter, not before.
- **Tested with the mock provider.** The mock OIDC provider of the end-to-end stack is also reachable by the conformance stack, which shares its helpers (ADR-0124): the exchange and its refusals are `CONF-` cases, not only a Maestro flow.

## Discussion

- **Which flows are native, which stay web pages at first.** Native: sign in, start a sign-up, sign out, sign out everywhere, the profile. Web pages opened in the system browser: complete a sign-up, reset a password, change email or password, delete the account. The re-authentication rules of ADR-0070 therefore need no mobile variant yet.
- **Store rules that follow from offering sign-in** (to re-read in the stores' current terms when a project publishes): an application that lets people create an account must let them start its deletion from inside the application (Apple guideline 5.1.1(v); Google Play also asks for a web address), which the profile screen does by opening the deletion page; an application offering a third-party sign-in may have to offer an equivalent privacy-preserving option on iOS (guideline 4.8).
- **Other bearer clients.** A command-line tool or a desktop shell (ADR-0137) uses the same routes with its own `App-Platform` value. A desktop shell always takes this transport: no CORS and no cross-site cookie are ever enabled for it.
- **Operators and account sessions.** "Revoked by an operator" above means an operation of the operator API that ends an account's sessions. The operator acts with their own operator session; an account's session, cookie or bearer, never carries operator rights, and sessions have no "audience" field.

**Depends on:** ADR-0017, ADR-0018, ADR-0046, ADR-0050, ADR-0070, ADR-0072, ADR-0085, ADR-0089, ADR-0110, ADR-0111, ADR-0120, ADR-0122, ADR-0124, ADR-0125, ADR-0135, ADR-0136, ADR-0138; C02.

## Sources

- [RFC 8252, OAuth 2.0 for Native Apps](https://www.rfc-editor.org/rfc/rfc8252)
- [RFC 7636, Proof Key for Code Exchange](https://www.rfc-editor.org/rfc/rfc7636)
- [RFC 9700, Best Current Practice for OAuth 2.0 Security](https://www.rfc-editor.org/rfc/rfc9700)
- [Expo SecureStore](https://docs.expo.dev/versions/latest/sdk/securestore/)
- [Expo WebBrowser (`openAuthSessionAsync`, `preferUniversalLinks`)](https://docs.expo.dev/versions/latest/sdk/webbrowser/)
- [Expo, authentication guide](https://docs.expo.dev/guides/authentication/) and [AuthSession](https://docs.expo.dev/versions/latest/sdk/auth-session/)
- [react-native-app-auth](https://github.com/FormidableLabs/react-native-app-auth)
- [OWASP Mobile Application Security](https://mas.owasp.org/)
- [Apple, App Review Guidelines (4.8, 5.1.1)](https://developer.apple.com/app-store/review/guidelines/) and [Google Play, account deletion requirement](https://support.google.com/googleplay/android-developer/answer/13327111)

## Changes from the previous draft

- A "Contract" that every backend implements, with proposed route addresses, bodies, status codes and settings; the draft named no route.
- Two options added and argued: the backend as an OAuth authorization server, and a token bound to a device key; the providers' native SDKs for provider sign-in. RFC 9700 is cited, with the reason its rotation rule is not followed.
- Secure storage: the Keychain accessibility level, the interface, and why no biometric requirement is put on the token.
- The return address differs by platform: verified link on Android; on iOS the authentication session protects the redirect (the draft required a claimed link everywhere).
- The device component is named (`expo-web-browser`); no OIDC library is needed on the device.
- The list of flows that are native and those that stay web pages.

## Consolidation notes

- **R17:** the contract of this record is accepted as written; route names stay proposals until C02 is read.
- **R3, R4, R20:** a paragraph says how the contract is held equal: `CONF-` cases in `conformance/auth/` (ADR-0124), `CASE-` for what HTTP cannot see, ADR-0122 for the shared authentication rules, and the `contract/` files that carry the settings, stored formats and schema (R1).
- **R5, R13:** a paragraph says the routes are the last slices of the Nest.js and Rust backends and declared gaps until then (ADR-0125).
- **R14, R17:** contract point 11 is new (the operator API never accepts the bearer transport), and a discussion point says sessions have no audience and no operator grant.
- **R25:** a desktop shell always uses the bearer transport.
- **R19:** "ADR-0101" (the mobile framework) became ADR-0138.
