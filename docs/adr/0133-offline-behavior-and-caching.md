# ADR-0133: Offline behavior and caching: online first, cache in memory, nothing written offline

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P2 (a real choice with a clear recommendation; a persisted cache can be added later in one place, while true offline-first is a different product whatever is chosen now)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D16; requirement MOB-R16

**What is decided.** A phone loses its network often: in a lift, on a train, in airplane mode. This decides what the application does then, where fetched data lives, and what the foundation ships. Server data is handled by TanStack Query, as on the web (ADR-0024).

| Option | Pros | Cons |
| --- | --- | --- |
| **Online first: TanStack Query with its cache in memory; clear offline and error states with a retry; no write while offline (chosen)** | The simplest model that is correct: what is shown was fetched in this run of the application; nothing personal is written to plain storage on the device; sign-out has only memory and the token to clear; the same mental model as the web application | A cold start without network shows the offline state, not the last data; a write attempted offline fails and is retried by the person |
| The same, plus the cache persisted to device storage (`persistQueryClient` with a storage persister) | A cold start shows the last data at once; a small, official addition (both packages at 5.108, no experimental notice) | Account data at rest in storage that is not the secure storage: it must be cleared at sign-out and on `401`, expired, versioned so an upgrade does not read an old shape, and limited to an allow-list of queries; each of these is a rule someone can forget |
| Offline first: a local database on the device, writes queued and synchronized, conflicts resolved | The application works fully without network | A different architecture: a synchronization protocol and conflict rules in the API (three backends), a local schema with migrations, and tests for every interleaving; only justified by a product whose users work offline |

**Justification.** The foundation's default screens (sign in, profile) have nothing worth reading offline, and the foundation cannot know what a derived project will need. Online first is the honest default: it is correct, it stores nothing sensitive, and it does not block either richer option. A persisted cache is a well-supported addition that a project makes in one file (the query client's set-up) with the rules below. Offline-first is never a retrofit of anything: a project that needs it decides so at its start, with its own record.

**Rules.**

1. **One query client**, created in `mobile/src/lib/`, with the web application's defaults where they make sense. The generated option factories of `packages/api-client` are used as on the web (ADR-0104).
2. **The platform is wired in, as TanStack Query's React Native guide says:** the online state comes from `expo-network` (through `onlineManager`), so queries pause offline and resume when the network returns; the focus state comes from the application returning to the foreground (`focusManager` with `AppState`), so stale data is refetched then.
3. **Three visible states on every screen that loads data:** loading, failed with a retry action, and offline with a retry action. Offline is detected, not guessed from a timeout. A pull-to-refresh on lists.
4. **Retries.** Reads retry with backoff (the library's default), never on `401`, `403`, `404` or a validation error. Writes are not retried automatically, except when they carry an `Idempotency-Key` (ADR-0068): the application generates one per submission and reuses it if the person or the code sends again, so a lost answer cannot create twice.
5. **No write while offline.** A submission offline shows the offline state and keeps the form's input; nothing is queued for later.
6. **Sign-out and `401` clear the whole cache** (`queryClient.clear()`), with the token (ADR-0107).
7. **Timeouts.** Every request has one (30 seconds by default, set in the client's set-up); React Native's `fetch` has none by itself.
8. **Concurrent edits** use `ETag` and `If-Match` as on the web (ADR-0067); a `412` shows "this was changed elsewhere" with a reload action.

**For the project that adds a persisted cache** (not built):

- an allow-list of query keys that may be persisted; never an authentication answer or a secret;
- a maximum age (for example 24 hours) and a "buster" equal to the application version, so an update discards the old cache;
- cleared with rule 6;
- the storage: `react-native-mmkv` (4.3, a native module) with its encryption key in secure storage, or AsyncStorage (3.1) for non-sensitive data.

**For the backends.** Nothing new: this decision relies on what the contract already has (`Idempotency-Key`, `ETag`, cursor pagination). An offline write queue would be the first thing to need more (a longer idempotency window, ADR-0079).

**Depends on:** ADR-0024, ADR-0060, ADR-0067, ADR-0068, ADR-0079, ADR-0104, ADR-0107.

## Sources

- [TanStack Query, React Native (`onlineManager`, `focusManager`)](https://tanstack.com/query/latest/docs/framework/react/react-native)
- [TanStack Query, `persistQueryClient`](https://tanstack.com/query/latest/docs/framework/react/plugins/persistQueryClient)
- [npm registry: `@tanstack/react-query` 5.108.7 of 8 December 2026](https://registry.npmjs.org/@tanstack/react-query)
- [Expo Network](https://docs.expo.dev/versions/latest/sdk/network/)
- [react-native-mmkv (version 4, a Nitro module, needs prebuild)](https://github.com/mrousavy/react-native-mmkv)
- [OWASP MASVS, storage (sensitive data at rest)](https://mas.owasp.org/MASVS/05-MASVS-STORAGE/)
