# ADR-0132: Push notifications: designed, not built; device registrations tied to sessions, sending behind an interface

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P1 (it reserves a table and routes in the API contract of every backend; retrofitting them after an application is in the stores is slow)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D15, question MOB-Q13

**What is decided.** A push notification is a message the server sends to a phone through Apple's service (APNs) or Google's (FCM, Firebase Cloud Messaging), shown even when the application is closed. Most mobile products end up needing them. This record decides what the foundation does now, and fixes the shape (data model, API contract, sending) so that the three backends and the application agree when a project builds it.

## What the foundation does now

| Option | Pros | Cons |
| --- | --- | --- |
| **Design the contract, build nothing (chosen)** | Nothing in the foundation needs an external account: sending a notification requires a Firebase project and, for iOS, an Apple developer account and key, which the foundation cannot have (same rule as hosting and stores); no permission prompt and no notification entitlement in an application that sends nothing; the expensive choices (what is stored, how a registration dies with its session, what a payload may contain) are already made, once, for three backends | Untested until a project builds it |
| Build it in the foundation, off by default | Tested registration routes and table | The sending half still cannot be tested end to end without the two accounts; three backends carry a feature no default screen uses; the notification capability must be declared in the iOS build |
| Decide nothing | No effort | Each project and each backend invents its own table and routes; the application cannot be backend-neutral |

**Justification.** The foundation builds what it can prove. A push path cannot be proven without Google's and Apple's accounts, so it is designed, like ads (ADR-0112) and unlike bearer sessions, which have a client and a full test.

## How notifications are sent, when a project builds it

| Option | Pros | Cons |
| --- | --- | --- |
| **Expo's push service (default)** | One plain HTTPS request for both platforms, with no SDK: the same few lines in Python, TypeScript or Rust; free (600 notifications a second per project); delivery receipts say when a token is dead; the client library is `expo-notifications` either way | One more service between the server and the phone; its tokens (`ExpoPushToken`) work only through it; the project still supplies its own FCM and APNs credentials to Expo |
| FCM's HTTP v1 API for both platforms (Firebase relays to APNs) | One provider, Google's; native tokens, no Expo service at run time | A service-account credential and OAuth token signing in each backend; Firebase configuration in the iOS build |
| FCM for Android and APNs directly for iOS | No intermediary at all | Two protocols and two credential types per backend |
| A notification product (OneSignal and the like) | Segments, scheduling, a dashboard | A third party holding the audience; a price; its SDK in the application |

**Justification.** With three interchangeable backends, the sending code is written three times: the option with the least code and no SDK wins by default. Leaving it later is cheap because of rules 2 and 6 below: the registration stores which provider a token belongs to, and sending sits behind an interface.

## The contract (reserved; implemented by a backend only when a project turns it on)

Reserved means written here and nowhere else yet: the routes are not in `contract/openapi.json`, the table is not in `contract/schema.sql`, and no backend has a gap to declare for them. The project that builds push adds the routes and the `push` field to `contract/openapi.json`, the table to the schema, and a `CONF-` case per point below to the conformance suite (ADR-0124), so the shape stays the same whichever backend it kept.

1. **Table `push_devices`:** `id`, `account_id`, `session_id` (foreign key with cascade delete), `provider` (`expo`, `fcm` or `apns`), `token` (unique), `platform` (`android` or `ios`), `created_at`, `last_registered_at`. Declared in the retention registry (ADR-0079): a registration not refreshed for 270 days is purged.
2. **Registration:** `PUT /api/account/push-device`, body `{ provider, token, platform }`, with the bearer session, on the public API only (the operator API never accepts the bearer transport, ADR-0107). It registers the calling session's device: one registration per session, replaced on a new call (a token changes over time). `204`. A token already registered for another account is moved to the caller (a phone changed hands).
3. **Removal:** `DELETE /api/account/push-device`. Also implicit: **a registration dies with its session.** Sign-out, "sign out everywhere", an operator's revocation and session expiry all remove it through the foreign key, so a signed-out phone receives nothing. This is the reason for the `session_id` column, and the main thing a late design gets wrong.
4. **`GET /api/config`** gains `push: { enabled }`; the application asks for nothing when it is off.
5. **Payloads carry no personal data beyond what the notification must show**, and never a token or a secret: they pass through Apple's and Google's servers and appear on a locked screen. A notification that concerns private content says "You have a new message" and the application fetches the content after it opens. A payload carries a `path` (a screen address, ADR-0135) and nothing the application would trust without asking the API.
6. **Sending is a background task behind a `PushSender` interface** (ADR-0052, ADR-0065), as email is behind `EmailSender`: enqueued in the business transaction, sent by the worker, retried, with a fake sender in development and tests that records what would be sent. A provider's answer "this token is not registered" deletes the row.
7. **The text is translated on the server**, in the account's language, with the same catalogs as emails (ADR-0076; with several backends, the shared `.po` catalogs of `contract/emails/`, so the texts exist once): the application may not be running when it arrives.

## On the device, when built

- **`expo-notifications`** (58.1.11) for permission, token and handlers, behind `mobile/src/lib/push/` (ADR-0103 rule 5). A development build is required; Expo Go cannot receive remote notifications.
- **Permission is asked in context, never at first launch**: after a screen that says what the notifications are for, and only once the person is signed in. Android 13 and later need the runtime permission too. A refusal is respected: no repeated prompt, a line in the profile says how to turn notifications on in the system settings.
- **Registration after each sign-in and at each start** (the token may have changed), and removal before sign-out.
- **Tapping a notification** opens the screen at its `path` through the router, behind the same session guard as any link.
- **Notification preferences** (which kinds an account wants) are account settings (ADR-0016), not device state.

## Discussion

- **Web push** is out of scope: the web application has no service worker today.
- **Rich features** (images, action buttons, live activities, silent background fetches) are a project's. Silent notifications are throttled by both systems and must not carry anything the product depends on.
- **Both stores** want the purpose of notifications to be clear, and forbid using them for advertising without consent.

**Depends on:** ADR-0016, ADR-0018, ADR-0052, ADR-0065, ADR-0076, ADR-0079, ADR-0082, ADR-0103, ADR-0107, ADR-0124, ADR-0135.

## Sources

- [Expo, push notifications overview](https://docs.expo.dev/push-notifications/overview/), [sending with Expo's service](https://docs.expo.dev/push-notifications/sending-notifications/), [sending with FCM and APNs directly (native tokens)](https://docs.expo.dev/push-notifications/sending-notifications-custom/), [FAQ (limits, free)](https://docs.expo.dev/push-notifications/faq/)
- [npm registry: `expo-notifications` 58.1.11](https://registry.npmjs.org/expo-notifications/latest)
- [Firebase Cloud Messaging on Apple platforms (through APNs)](https://firebase.google.com/docs/cloud-messaging/ios/get-started)
- [Android, notification runtime permission](https://developer.android.com/develop/ui/views/notifications/notification-permission)
- [Apple, Human Interface Guidelines: notifications](https://developer.apple.com/design/human-interface-guidelines/notifications)

## Consolidation notes

- **R17:** push stays "reserved, not built". A paragraph says what reserved means for the contract files (nothing in `contract/` yet, no gap to declare) and what the project that builds it adds (R1, R3, R4).
- **R9:** the notification texts use the shared `.po` catalogs of `contract/emails/`.
- **R14, R17:** registration is on the public API only; the operator API never accepts the bearer transport. "An operator's revocation" means an operation of the operator API on an account's session, by an operator signed in with their own separate identity.
