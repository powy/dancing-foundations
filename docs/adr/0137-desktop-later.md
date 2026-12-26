# ADR-0137: Desktop, later: a shell around the web application, not a React Native desktop target

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P3 (nothing is built; the record exists so that today's choices do not close the door)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D20; the owner's criterion "desktop maybe later"

**What is decided.** Nothing is built for desktop now. This record says which road a project would take, and what the current decisions must preserve so that road stays short.

| Option, when a project needs a desktop application | Pros | Cons |
| --- | --- | --- |
| **A desktop shell around the web application's build: Tauri 2 by default, Electron as the alternative (chosen direction)** | The web application is already a desktop-sized interface with keyboard and mouse in mind; one more thin folder (`desktop/`), no third interface; Tauri uses the system's web view, gives small installers and is written in Rust, a language the scaffold already has (2.13 in December 2026); Electron (45) is the most widely used and best known, at the price of shipping a browser | A web view, not native widgets; Tauri depends on each system's web view version |
| The mobile application on desktop (React Native for Windows and macOS) | Shares the mobile screens | Phone screens on a large display; the desktop ports lag (Windows at 0.85 while React Native is at 0.89; Expo SDK 58 does not support macOS); few libraries support them |
| An installable web application (PWA) | No build at all: the browser installs the site | No system integration beyond what the browser offers; depends on the browser |
| A Flutter or Kotlin Multiplatform rewrite | Native-feeling desktop from one code base | Replaces the mobile framework (ADR-0138) and shares nothing with the web |

**Justification.** The desktop equivalent of a web product is its web interface in a window, with system integration where needed (menus, tray, file access, auto-start). That is how most desktop applications made by web teams are built. The mobile interface is the wrong starting point for it. Tauri is the default for a new shell because it is light and current; Electron remains the safe, widely known choice when a project needs Node inside the shell or identical rendering everywhere. The choice between them is made by the project that needs it, with its own record.

**What keeps the door open (already true, to preserve).**

1. **The web application stays a static build** talking to an API address (ADR-0022, ADR-0082): a shell can load it from disk or from the server.
2. **Bearer sessions exist** (ADR-0107), **and a desktop shell always uses them.** A shell is not a browser page on the API's origin, so the cookie of ADR-0018 is not for it: it signs in through the bearer routes, like the mobile application, and keeps its token in the system's credential store. This holds however the shell loads the interface, from disk or from the server. No CORS and no cross-site cookie are ever enabled for a shell: that would undo ADR-0018 for every browser. The project that builds a shell turns the bearer setting on.
3. **`App-Platform` is an open list** (ADR-0111): a shell sends `desktop` and gets its own minimum version.
4. **The API client's set-up is per application** (ADR-0104): base address and credentials are not baked into the shared client.
5. **Nothing in `packages/` depends on a browser or on React Native** (ADR-0104 rule 1).

**What gets no desktop shell: the backoffice.** The operator API accepts only its own first-party cookie, from its own pages, and never the bearer transport (ADR-0107, ADR-0114, ADR-0116). A shell around the backoffice would need the one or the other changed, so none is planned.

**What it would ask of the web application then** (not now): reading its API base address from configuration instead of assuming the same origin, and a bearer mode in its client set-up. Both are small and local to `frontend/src/lib/`.

**Depends on:** ADR-0018, ADR-0022, ADR-0082, ADR-0104, ADR-0107, ADR-0111, ADR-0138.

## Sources

- [Tauri 2, getting started ("virtually any frontend framework is compatible")](https://v2.tauri.app/start/) and [blog (2.13, 7 December 2026)](https://v2.tauri.app/blog/)
- [npm registry: `electron` 45.7.0 of 9 December 2026](https://registry.npmjs.org/electron)
- [npm registry: `react-native-windows` 0.85.4](https://registry.npmjs.org/react-native-windows)
- [Expo FAQ (platforms; macOS not supported in SDK 58)](https://docs.expo.dev/faq/)
- [State of JS 2022, desktop tools (Electron about 35 % used, Tauri 5 %), secondary source; no later figure found](https://devclass.com/2023/01/11/javascript-survey-shows-enthusiasm-for-tauri-over-electron-and-vite-over-webpack/)

## Consolidation notes

- **R25:** point 2 now says a desktop shell always uses the bearer transport, never a cross-site cookie (the draft said so only for a shell that loads its files from disk). A paragraph says the backoffice gets no desktop shell.
- **R19:** "ADR-0101" (the mobile framework) became ADR-0138.
