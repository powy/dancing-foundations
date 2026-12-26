# ADR-0131: The mobile application is part of the foundation, removable by a list that CI applies

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P1 (it decides what every derived project inherits and what the foundation's CI pays on every merge)
- **Topic:** Mobile application
- **Related:** spec decision MOB-D14, question MOB-Q1. The previous draft held this decision in the spec only, with no record

**What is decided.** Whether every project started from the foundation receives a mobile application, or whether mobile is something a project adds when it needs it. The foundation's index describes it as "a foundation for web applications"; the project now names web, Android and iOS as targets.

| Option | Pros | Cons |
| --- | --- | --- |
| **In the foundation, kept green by its CI, removable by a list of deletions that a scheduled CI job applies and checks (chosen)** | The mobile application never rots: every change to the API contract or to the shared packages is tested against it; a project that wants mobile has it working on day one; the bearer session path of ADR-0018 gets a real client, so it is tested; the owner can show a working multi-platform scaffold | Every project inherits its costs until it removes it: an Expo SDK upgrade about three times a year (ADR-0138), a lockfile dominated by React Native, an emulator job in the merge queue, the web's React version tied to Expo's (ADR-0102) |
| An add-on: a documented set of slices a project applies when it needs mobile; the foundation ships only the workspace and the bearer issuance | A web-only project carries nothing | Nothing tests the add-on between two uses, so it breaks silently at the first SDK or API change; the first project pays the integration; "designed, not built" was exactly the weakness ADR-0018 named for bearer tokens |
| A template generator (`create-…` command with a "mobile: yes/no" question) | The project gets exactly what it asked for | Project generation was already dropped (retired ADR-0002): a generator is a second product to test in every combination (3 backends × mobile × backoffice) |
| A second foundation, forked, with the mobile application | Each foundation stays simple | Two foundations to keep in step on every other decision |

**Justification.** The foundation already ships things many projects will remove (file storage, organizations, the example entity), on one principle: ship it tested, and make removal a supported path. The same principle applies here. The alternative that looks cheaper, an add-on, is the one that fails in practice: mobile tooling moves fast (three SDKs in 2026), and code that no pipeline builds is broken within months.

The same reasoning will apply to the other optional parts (backoffice, the alternative backends): the removal list is the foundation's answer to "one fits all".

**Rules.**

1. **A removal list per optional part**, in `docs/starting-a-project.md`: the folders to delete, the workspace members and CI rules to remove, the settings to turn off. For mobile: `mobile/`, its workspace entry, its CI jobs and `ci_plan.py` rules, its mise tasks, its Renovate group; the bearer setting stays off (its default).
2. **CI applies the list.** A scheduled job (weekly) applies the list to a fresh checkout by script, then runs every remaining check. A list that drifts fails that job, not a project six months later.
3. **What stays after removal.** The workspace (ADR-0102), `packages/api-client` and the bearer issuance in the authentication package (off by default, ADR-0107): they are useful without mobile (a command-line client, a second web application) and removing them would touch the core.
4. **The cost is contained by path-based CI.** The mobile jobs run only for a change that can break the application (ADR-0109, ADR-0110): `mobile/`, a shared package, the API schema (`contract/openapi.json`) or the authentication package. A change to web styles pays nothing.
5. **`mise run setup` never installs the mobile toolchain** (ADR-0102 rule 6): a contributor who does not touch mobile downloads no Android SDK.

**Discussion.**

- **With three backends, which one does the mobile CI run against?** The end-to-end flows run against the reference backend (FastAPI) in the merge queue (ADR-0123). The other backends are covered by the conformance suite (`conformance/`, ADR-0124), where every addition the mobile application makes to the contract has a `CONF-` case: bearer issuance and transport, lifetimes, the client name, the version gate, the provider exchange, the two `/.well-known/` routes. Running the emulator against each backend would triple the slowest job for little extra proof.
- **When the other backends have the mobile routes.** On Nest.js and Rust they arrive as those backends' last slices, and are gaps declared with an end date until then (ADR-0125). The reference backend never waits for them, and neither does the mobile application: it is built and tested on FastAPI first.
- **What "removable" does not promise.** A project that removes mobile and wants it back a year later re-applies the folder from the foundation's history and pays the upgrades it skipped.

**Depends on:** ADR-0001, ADR-0018, ADR-0037, ADR-0102, ADR-0107, ADR-0109, ADR-0110, ADR-0123, ADR-0124, ADR-0125, ADR-0138.

## Sources

- [Expo, SDK release cadence ("three times each year")](https://docs.expo.dev/versions/latest/)
- [Expo changelog (SDK 56 on 21 May, SDK 57 on 30 June, SDK 58 on 15 October 2026)](https://expo.dev/changelog)

## Consolidation notes

- **R12:** the discussion states the ruling: mobile flows in the merge queue on the reference backend only.
- **R3, R4, R17:** the other backends are held by `CONF-` cases of the conformance suite (ADR-0124), listed.
- **R5, R13:** a discussion point says the mobile routes are the last slices of Nest.js and Rust, declared gaps until then.
- **R19:** "ADR-0101" (the mobile framework) became ADR-0138.
- **R1:** "the API schema" is `contract/openapi.json`.
