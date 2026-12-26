# ADR-0112: Ads in the mobile application: designed, not built; one module behind an interface, switched by the API, consent first

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P3 (the choice is almost made: nothing is built; listed for confirmation)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D12, question MOB-Q11

**What is decided.** The Android application is expected to show ads at some point, with no requirement yet (which formats, where, which network). This decides what the foundation does about it now, and the shape a project gives it later, so that adding ads is an addition and not a redesign.

## What the foundation does now

| Option | Pros | Cons |
| --- | --- | --- |
| **Design the place, build nothing (chosen).** The foundation ships no ad SDK. This record fixes where the code goes, what switches it, and what must be true before the first ad request | An application started from the foundation has nothing to declare to the stores and collects nothing for advertising; no native SDK to upgrade for projects that never show ads; the decisions that are expensive to retrofit (consent before any request, a server-side switch, platform exclusion) are already taken | The path is untested until a project builds it |
| Build ads into the foundation, off by default | Tested from the start | The native SDK is linked into every application even when off: the stores' privacy declarations must then list what it collects, on a product that shows no ad; every derived project carries its upgrades |
| Decide nothing until needed | No effort | Consent, the kill switch and the iOS exclusion are discovered under deadline, after screens were laid out with no room for a banner |

**Justification.** Plan the place, do not ship an untested path nobody uses. For ads it is stronger than elsewhere, because merely linking the SDK has consequences outside the code: Google's SDK collects device identifiers, advertising data and coarse location by itself, and both stores require that to be declared.

## The shape, for the project that adds them

| Option for the network | Pros | Cons |
| --- | --- | --- |
| **Google AdMob through `react-native-google-mobile-ads` (default when the time comes)** | Actively maintained (17.6.0 on 12 December 2026, two releases that month), ships an Expo config plugin, requires the New Architecture the foundation already uses, and wraps Google's consent platform; one network is the simplest thing that earns | One buyer of the inventory; Google named a new Android SDK the preferred one in July 2026, and whether the library has moved to it is to check then |
| A mediation platform (AppLovin MAX, and others) | Several networks compete for each impression | More SDKs, each with its own data collection to declare; worth it only at volume |

**Rules.**

1. **One module.** All ad code lives in `mobile/src/features/ads/`, behind a small interface of the application's own (initialize, banner component, show interstitial). Screens place the module's components; they never import the network's library. Changing network, or adding mediation, touches that folder only.
2. **Consent before any request.** The SDK is not initialized, and no ad request leaves, until the consent flow has run for people in regions that require it. Google requires a certified consent platform integrated with the IAB framework for personalized ads in the European Economic Area, the United Kingdom and Switzerland; its own (UMP, wrapped by the library) is certified. The application's own screens offer a way back to that choice. No tracking permission prompt is shown before it is needed.
3. **Switched by the API.** `GET /api/config` gains an `ads` object per platform (enabled or not, and the ad unit identifiers by placement). Off means the module renders nothing. This gives a kill switch without a release. That address is public and the same for everyone (ADR-0082): a rule per account, such as no ads on a paid plan, would come later from the account's own data, read signed in. Test identifiers in development and test builds, always: real ones in a development build get an account suspended.
4. **Android only means absent on iOS.** When a project shows ads on Android only, the native library is excluded from the iOS build by Expo's autolinking configuration, so the iOS application neither links the SDK nor has to declare its data collection. The module's iOS implementation is an empty one. Whether the library's config plugin accepts a build with no iOS identifier is to check when it is built.
5. **Placements leave room.** A placement is a named slot (`home_banner`); a screen that may hold one is laid out so that an empty slot leaves no gap.
6. **Documents change with it.** The privacy policy (C06) names the network and what it collects; the consent page (C07) covers the application; the Play listing declares that the application contains ads and uses the advertising identifier, and its data safety form is updated; the developer's site serves `app-ads.txt`.
7. **Its own record.** The project that builds the module writes the record that chooses the network and the formats, superseding this one where it differs.

**For the backends.** Nothing now. When built, the `ads` object of `GET /api/config` is one more field of the contract, the same in every backend: the project adds it to `contract/openapi.json` with its `CONF-` case in the conformance suite (ADR-0124).

**Discussion.**

- **Children.** An application that may be used by children falls under stricter store programs and ad rules; a project in that case decides it before choosing a network.
- **Why not hide ads behind a feature flag.** Release flags (ADR-0089) are for unfinished code and live weeks. Ads are a permanent product switch, changed without a deployment: it belongs with the runtime settings (ADR-0119), announced through `GET /api/config`.

**Depends on:** ADR-0082, ADR-0089, ADR-0103, ADR-0119, ADR-0138, C06, C07.

## Sources

- [react-native-google-mobile-ads, releases](https://github.com/invertase/react-native-google-mobile-ads/releases) and [European consent](https://docs.page/invertase/react-native-google-mobile-ads/european-user-consent)
- [AdMob, consent management platform requirement](https://support.google.com/admob/answer/13554116)
- [Google Mobile Ads SDK for iOS, data disclosure](https://developers.google.com/admob/ios/privacy/data-disclosure)
- [Google Mobile Ads, next-generation Android SDK](https://developers.google.com/ads/blog/posts/2026/07/announcing-google-mobile-ads-next-gen) (from the previous draft, not re-checked)
- [Expo, autolinking (excluding a module per platform)](https://docs.expo.dev/modules/autolinking)
- [Google Play, "contains ads" declaration](https://support.google.com/googleplay/android-developer/answer/9859455) and [advertising ID](https://support.google.com/googleplay/android-developer/answer/6048248)
- [AdMob, app-ads.txt](https://support.google.com/admob/answer/9363762)

## Changes from the previous draft

- Decision unchanged. The library's status was re-checked (17.6.0, config plugin, New Architecture required); the consent rule now states Google's requirement and regions.
- A line says what the backends owe (nothing now). Priority stated: P3.

## Consolidation notes

- **R19:** "ADR-0101" (the mobile framework) became ADR-0138.
- **R3, R4:** "For the backends" says where the `ads` field goes when a project builds it (`contract/openapi.json`, a `CONF-` case).
