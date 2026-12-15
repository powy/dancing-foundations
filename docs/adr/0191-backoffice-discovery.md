# ADR-0191: How the backoffice knows what the backend supports: the contract at build time, a manifest and the operator's capabilities at run time

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** API contract
- **Priority:** P1 (it is what lets one built backoffice serve three backends and every derived project)
- **Related:** spec decision BKO-D10

**What is decided.** The same built backoffice must work with any backend (FastAPI, Nest.js, Rust) and with projects that removed a component or added their own. A backend may also be behind the reference backend for a while: the parity policy (ADR-0125) lets it declare dated gaps, and the reference never waits. The backoffice therefore needs to know four different things, and this record says where each comes from: what the API looks like, which parts this backend has, what this operator may do, and what can be done to this record now.

| Option | Pros | Cons |
| --- | --- | --- |
| **Four sources, each for one question (chosen):** the OpenAPI document at build time (shapes and types); `GET /api/operator/manifest` at run time (which modules and operations this backend has); the operator's capabilities in the session answer; `available_operations` on each detail response | Each question is answered by the party that knows; types stay complete at build time; the interface never guesses and never copies a server rule; a module missing from a backend is hidden, not broken | Four things to keep coherent: the conformance suite checks the manifest against the document |
| The document only: every backend implements everything, nothing is discovered | The simplest | A project that removes file storage, or a backend that does not have a module yet, shows screens that fail; ADR-0074 already says a project that removes a component removes its commands |
| The interface downloads the OpenAPI document at run time and builds itself from it | One source; a backend adds a route and the screen appears | No types at build time, so no checked columns or forms; a generated screen does not know what an operation means; the document is large and written for tools |
| Hypermedia: every response carries links to what can be done next (HAL, Siren, JSON:API links) | The purest form of discovery | A media type and link relations to define and implement in three backends; the generated client and TanStack Query work from operation names, not from links; `available_operations` keeps the useful part at a fraction of the cost |
| Build-time only: one build of the backoffice per backend and per project, with what it lacks removed | No run-time request | One build per variant, so the build that was tested is not the one that runs (the reason ADR-0082 chose `GET /api/config`) |

**Justification.** Discovery endpoints are an established pattern where one client meets many servers: JMAP's session object lists "the capabilities of this server", GitHub's `GET /meta` returns server facts and flags, and Kubernetes has a request whose purpose is "for UIs to hide/show actions". The chosen design takes that pattern for what must be known at run time and keeps the OpenAPI document for what can be known at build time, which is where types are worth the most.

## Rules

**1. The contract, at build time.** The backoffice is compiled against `packages/operator-api-client`, generated from the committed document, `contract/openapi-operator.json` (ADR-0190, ADR-0120). It may know more than a given backend has; it never calls what the manifest does not announce.

**2. The manifest, at run time.** `GET /api/operator/manifest`, for a signed-in operator, cached for the session:

```json
{
  "contract_version": "1.4",
  "backend": { "name": "fastapi", "version": "2026.12.0", "commit": "3f9c2ab" },
  "environment": "production",
  "modules": {
    "accounts": { "personal_data": true },
    "items": { "personal_data": false },
    "files": { "personal_data": false }
  },
  "operations": [
    { "name": "accounts.block", "capability": "accounts.manage", "sensitive": true, "preview": false, "bulk": false },
    { "name": "jobs.retry", "capability": "jobs.manage", "sensitive": false, "preview": false, "bulk": true }
  ],
  "roles": { "support": ["accounts.read", "..."], "operations": ["..."], "lead": ["..."] }
}
```

- `contract_version` is the version of the operator API's document this backend implements: a number raised with every additive change. The backoffice shows a clear screen when the backend is older than what it needs for a module, and hides that module, instead of failing on a missing route.
- `modules` lists what this backend has. A module absent from the list has no navigation entry, no search result and no route in the interface. A project's own module appears here like any other. For a backend other than the reference, a module of the committed document that is missing here is also a declared gap: an entry of `backend-<name>/conformance-gaps.toml` with a reason and an end date (ADR-0125). The conformance suite checks that the two agree: the modules the manifest lacks are exactly those of the gap file. Such a backend generates a smaller operator document, so its generated client cannot be identical to the committed one: the comparison leaves out the operations listed in the backend's gap file, on both sides, before generating the two clients (ADR-0120, rule 6). Four modules are never missing from a backend that offers the backoffice: sign-in, operators, accounts, health.
- `operations` repeats, for the interface, the metadata the document carries as extensions (ADR-0190, rule 2). The conformance suite checks that the two say the same.
- `roles` is the permission matrix, shown read-only (ADR-0117).
- The manifest holds no secret and nothing about data; it is still served to signed-in operators only, since it describes the administration surface.

**3. Before sign-in: `GET /api/operator/config`.** The few values the sign-in page needs (ADR-0082's pattern): product name, environment name and color, enabled languages, which factors are accepted, external link templates (below). Built from an explicit list, never from the settings.

**4. The operator's capabilities.** `GET /api/operator/auth/session` returns the operator, their role, their capabilities, the session's expiry and the age of the last fresh proof. The interface hides what the operator cannot do and shows a plain "not allowed" page for a direct link. This is comfort: the API checks every request (ADR-0117).

**5. What can be done to this record now.** Each detail response carries `available_operations`: the names of the operations that this operator may run on this record in its current state (`unblock` only for a blocked account, `retry` only for a failed job). The server computes it with the same pure rule the operation itself checks, so the interface holds no copy of a state rule. An operation can still be refused at the call (`409 operation_not_available`): the state may have changed.

**6. State switches.** Runtime settings (ADR-0119) are read as a resource of the operator API. Release flags (ADR-0089) hide routes on the backend side: a flagged module is simply absent from the manifest while its flag is off. The interface has no flag logic of its own. A release flag is for unfinished work on a backend; it is not how a backend that is behind is handled: that is the gap file (rule 2).

**7. External links.** `GET /api/operator/config` carries link templates set in configuration, such as the trace viewer (`https://traces.example.com/trace/{trace_id}`) or the payment provider's page for a customer. The interface shows them on the records that have the value. It is how a project connects the backoffice to its other tools without code.

**8. Unknown is tolerated.** The interface ignores a module or an operation name it was not built with (a newer backend), and shows unknown enumeration values as plain text. A response from "the future" never breaks a screen (the rule that ADR-0111, versions of the installed mobile application, proposed separately, gives the mobile application).

## Discussion

- **Why the operations are in the manifest and in the document.** The document is the build-time truth and feeds the black-box tests. The manifest is what a running interface can read without parsing an OpenAPI file. One is generated from the same registry as the other in each backend; the conformance suite fails when they differ.
- **Versions deployed.** The manifest's `backend` block, shown in the interface's footer and on the health page beside the backoffice's own build version, answers "what is running here" without a terminal.
- **Two reasons for a missing module.** A derived project removed a component (it also removes the module from its own contract document), or a backend of the scaffold does not have it yet (a dated gap, shown in the parity table of `docs/backends.md`). The interface treats both the same way: the module is hidden.
- **Jobs.** The interface shows the five statuses of ADR-0190 and the `stalled` flag; it never needs to know which queue engine the backend uses.
- **Not a plugin system.** A project's module is code in the backend and code in `backoffice/src/features/`, compiled in. The manifest hides and shows; it does not load anything.

**Depends on:** ADR-0029, ADR-0074, ADR-0082, ADR-0089, ADR-0111, ADR-0113, ADR-0115, ADR-0117, ADR-0119, ADR-0120, ADR-0124, ADR-0125, ADR-0190.

## Sources

Checked on 2026-12-14.

- [RFC 8620, JMAP](https://www.rfc-editor.org/rfc/rfc8620.html), section 2: the session resource's `capabilities`, "an object specifying the capabilities of this server"
- [Kubernetes, authorization](https://kubernetes.io/docs/reference/access-authn-authz/authorization/): SelfSubjectRulesReview "returns the set of actions a user can perform within a namespace", useful "for UIs to hide/show actions"
- [GitHub REST API, `GET /meta`](https://docs.github.com/en/rest/meta/meta)
- [OpenAPI Specification](https://spec.openapis.org/oas/latest.html) (specification extensions)
- [Thoughtworks Technology Radar, server-driven UI](https://www.thoughtworks.com/radar/techniques/server-driven-ui) (the risk of a protocol that grows too large)
- Not checked: OpenID Connect discovery and HAL, named above only as known patterns.
