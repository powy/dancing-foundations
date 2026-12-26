# ADR-0136: Mobile security baseline: OWASP MASVS as the reference; no certificate pinning, no root detection, no biometric lock by default

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P2 (a real choice with a clear recommendation; each control left out can be added by a project without touching the rest)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D19

**What is decided.** Which security controls the mobile application has from the start, which it deliberately does not have, and against which reference a project checks itself. The server stays the place where every rule is enforced (ADR-0045): the application is a client an attacker can read and modify.

**The reference.** OWASP's Mobile Application Security Verification Standard (MASVS, version 2.1) lists what a mobile application should satisfy, in eight groups: storage, cryptography, authentication, network, platform, code, resilience, privacy. Its testing guide (MASTG, version 2) gives the tests. OWASP defines profiles: a baseline for every application (L1), defense in depth for sensitive ones (L2), and resistance to reverse engineering (R) for applications that must protect themselves from their own device's owner (banking, games, paid content).

| Option | Pros | Cons |
| --- | --- | --- |
| **The baseline profile (L1) built and checked; pinning, root detection, device attestation and biometric lock left out, each with its reason and the way to add it (chosen)** | Covers what protects every person (secret storage, HTTPS only, nothing sensitive in logs or backups); nothing that can lock out a legitimate person or break at a certificate renewal; honest for a scaffold whose products are unknown | A project in a sensitive field has controls to add |
| Add certificate pinning by default | Resists an attacker who can issue a trusted certificate | Both platform vendors advise against it for most applications; a pin that is not updated before the server's certificate changes makes every installed application unusable until people update |
| Add root and jailbreak detection, obfuscation, tamper detection (the R profile) | Slows down reverse engineering | Detection is a cat-and-mouse game the device's owner wins; false positives lock out legitimate people; only meaningful with a threat model that calls for it |

**Justification.** The baseline is what every application owes its users, and all of it is cheap at the start. The controls left out share one property: each can make the application unusable for honest people, so each needs a product reason. The scaffold gives the place and the instructions, not the control.

## What is built (baseline)

| MASVS group | What the application does | Where |
| --- | --- | --- |
| Storage | The session token only in secure storage; no personal data in plain storage (no persisted cache by default); nothing sensitive in logs; Android's backup excludes the secure store | ADR-0107, ADR-0133 |
| Cryptography | None of its own: the platform's secure storage and TLS; random values (the PKCE verifier, idempotency keys) from the system's secure generator (`expo-crypto`) | ADR-0107 |
| Authentication | Sessions checked by the server on every request; immediate revocation; the system browser for provider sign-in; a `401` clears the device | ADR-0107 |
| Network | HTTPS only in release builds (plain HTTP allowed in the `development` variant only); the system's certificate validation, untouched; the `e2e` variant alone trusts the test proxy's certificate | ADR-0110 |
| Platform | No web view; incoming links treated as untrusted input and behind the session guard; only the permissions a screen needs, asked in context; verified links instead of private schemes | ADR-0135 |
| Code | Dependencies scanned (ADR-0078); SDK at most one version behind (ADR-0138); a minimum supported version the server can raise after a security fix (ADR-0111); no secret compiled into the application | ADR-0110, ADR-0111 |
| Privacy | No device identifier collected; no tracking SDK; crash reporting off by default; the stores' privacy declarations as a checklist | ADR-0112, ADR-0134 |
| Resilience | Not in the baseline | below |

## What is deliberately not built

1. **Certificate pinning.** Android's documentation says pinning "is not recommended for Android apps"; Apple's says "in most cases, pinning is not necessary and should be avoided". Expo has no official module for it. A project that needs it (a regulator asks, or the threat model includes a compromised certificate authority) adds it through a config plugin, pins the public key with a backup pin and an expiry, and plans the rotation with the version gate (ADR-0111).
2. **Root and jailbreak detection, obfuscation, tamper detection.** The R profile. Not for a generic product.
3. **Device attestation** (Google's Play Integrity, Apple's App Attest): a way for the server to check that a request comes from the genuine application on a genuine device. It needs the stores' services and a server-side verification in each backend; useful against automated abuse of sign-up or of a paid API. A project adds it on the routes that need it.
4. **Biometric unlock** (fingerprint or face before the application opens). A product decision, common in finance and health, unwanted elsewhere. When a project adds it: a lock screen in front of the navigation tree, using `expo-local-authentication`, with the device passcode as fallback, after a configurable time in the background. It is a local convenience gate, not authentication: the server cannot tell, and the token stays stored as in ADR-0107, without a biometric requirement on the stored value.
5. **Hiding the screen in the task switcher and blocking screenshots.** For products that show sensitive data.

**Rules.**

1. **The server enforces; the application displays.** No permission, price or limit is decided on the device.
2. **The checklist is a document**, `docs/mobile-security-checklist.md`: the baseline table above with the test for each line, and the five items left out with how to add them. A project reads it before its first store submission.
3. **Release builds contain no development menu, no plain-HTTP exception and no test certificate**; a test on the `production` variant's generated configuration checks it.

**Depends on:** ADR-0045, ADR-0078, ADR-0107, ADR-0110, ADR-0111, ADR-0133, ADR-0134, ADR-0135, ADR-0138.

## Sources

- [OWASP MASVS](https://mas.owasp.org/MASVS/) ([releases: 2.1.0](https://github.com/OWASP/masvs/releases)) and [MASTG](https://mas.owasp.org/MASTG/) ([releases: 2.0.0](https://github.com/OWASP/mastg/releases))
- [Android, security with network protocols ("certificate pinning … is not recommended")](https://developer.android.com/privacy-and-security/security-ssl)
- [Apple, "Identity Pinning: How to configure server certificates for your app"](https://developer.apple.com/news/?id=g9ejcf8y)
- [Play Integrity API, overview](https://developer.android.com/google/play/integrity/overview) and [Apple, establishing your app's integrity (App Attest)](https://developer.apple.com/documentation/devicecheck/establishing-your-app-s-integrity)
- [Expo LocalAuthentication](https://docs.expo.dev/versions/latest/sdk/local-authentication/) and [Expo SecureStore](https://docs.expo.dev/versions/latest/sdk/securestore/)
- [Community pinning options: react-native-ssl-public-key-pinning](https://github.com/frw/react-native-ssl-public-key-pinning)

## Consolidation notes

- **R19:** "ADR-0101" (the mobile framework) became ADR-0138. Nothing else changed.
