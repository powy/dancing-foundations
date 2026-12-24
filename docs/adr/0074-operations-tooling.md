# ADR-0074: Operations tooling: an audited command line

- **Status:** Accepted
- **Date:** 2026-12-05 (converted from the earlier register; its history is in the [changelog](changelog.md))
- **Topic:** Operations

*Reviewed by a second opinion, whose corrections are included: explicit operator authorization, real operator identity, retry semantics, risky rather than destructive actions, resilient diagnostics.*

**Why it matters.** Production needs to inspect and retry failed jobs, block an account and revoke its sessions, and diagnose an outage. Without planned tools, people end up typing SQL by hand in production, which bypasses every rule.

| Option | Pros | Cons |
| --- | --- | --- |
| **Command line inside the application (chosen for the foundation)** | Little code; runs with the deployed version; uses the same services and business invariants as the API; scriptable, usable by an agent | Needs controlled access; less comfortable for non-developers |
| Web administration interface | Comfortable; usable by a support team | Much more code; a platform administrator role to secure; one more surface to protect |
| Manual SQL | Nothing to write | Bypasses every rule; easy to make serious mistakes. Kept only as a documented exceptional repair procedure, since some outages prevent using the services |

Commands are written with **Typer** (type annotations, automatic help, subcommands); click, on which it is built, is the alternative.

**Where commands run.** From a controlled execution environment using the deployed version of the application (a one-off container or an operations job), never attached to the process serving the application.

**1. Authorization: an explicit operator context.** Commands use the application services and their business invariants, but permissions checked by API dependencies (membership through `OrganizationContext`, ADR-0054) do not apply to a direct service call. Services therefore receive an explicit **actor**: either an account context (API) or an **operator context** (operations). Operator capabilities are an explicit list (block an account, retry a job, replay a webhook…). Blocking an account is an operations capability, not an action of the public API.

**2. Operator identity, and who may act on production.** A container user (`app`, `root`) is not the person acting, and an `--operator` option is only a declaration. Direct server access remains the incident fallback; its operator identity is recorded as *declared*. Automations have their own identity (the name of the scheduled task).

"Production" means the running servers and their database, with real people's data. It is not a branch: the deployed version may be behind `main`, and the foundation does not assume continuous deployment (`main` is always ready to deploy; deploying is a deliberate act of each project).

**The rule, whatever the tool.**

- Only named maintainers can trigger an action on production.
- What runs is defined by reviewed code, and the command is executed by the version of the application that is deployed.
- The production credentials are readable nowhere else, and the database role they give can do only what the operations commands need (ADR-0081).
- Every run is recorded with who triggered or approved it.

**Where commands are launched from: the host's own facility by default.** Each project writes the exact way, once, in `docs/operations.md`, when it chooses its host (ADR-0040). Until then, nothing is run on production, and nobody sets up another way. A project that wants another one, such as a GitHub workflow, decides it in a record first: giving an external service access to production is not a given.

| Option | Pros | Cons |
| --- | --- | --- |
| **The host's own facility (default):** a one-off container or job, launched by a maintainer with the host's access control | No production credential outside the host | The operator's identity and the record depend on what the host offers |
| A manually triggered workflow on the code platform (GitHub Actions `workflow_dispatch`) | The operator is an authenticated GitHub account; the run is recorded; no shell access to production | Production credentials are stored in an external service, which must then be configured as below |

**If production work is automated from GitHub, or from any external service, its credentials must be protected there.** GitHub's defaults do not apply the rule above. Write access, which contributors and coding agents need in order to push branches, includes launching a manual workflow and choosing the branch whose copy of the workflow file runs; and a repository secret is available to any workflow. Unconfigured, anyone with write access can edit the workflow on a branch and run it with the production credentials. A project that takes this path therefore sets all of the following:

- The production credentials are stored in a GitHub Environment, not as repository secrets.
- That Environment accepts only runs from the protected branch that holds reviewed code (`main`, or the project's production branch).
- That Environment requires the approval of a named maintainer for each run. Required reviewers on a private repository depend on the GitHub plan: to check when the project is set up. Without them, this path does not satisfy the rule and is not used.
- The workflow file changes only through a review by a code owner, and uses no third-party action beyond the pinned tooling (ADR-0078).
- Proof: a run from another branch cannot read the production credentials.

That the protected branch accepts only reviewed changes is a rule of the repository, set with the pull-request rules (ADR-0048).

**3. Audit.** Every action that changes something records: operator and how the identity was established, action, target, environment, reason (mandatory), result, and an operation identifier. Asynchronous actions distinguish *requested* from *completed* (for example account deletion, ADR-0072). For a database change, the action and its audit record are written in the same transaction, so an action never succeeds without its trace. These records are stored in the business audit log, `audit_events`, under `ops.*` codes that customers never see (ADR-0077).

**4. Retry, replay and cancel have defined semantics.** Commands rely on Procrastinate's own mechanisms (retry, cancellation, abort request), never on its tables.

| Command | Guarantee |
| --- | --- |
| Retry a job | Allowed only from the failed state, and refused, with its reason, when the task declares that its failure is final: its last attempt ended the work (a failed email's content is erased), so the job would run again, do nothing and be shown as succeeded. A canceled job cannot be retried, the engine does not allow it: the task is queued again from its cause. The task's lock (ADR-0052) prevents concurrent execution; effects already produced are handled by the task's idempotency. A provider remembers an idempotency key for a limited time (ADR-0053): for a task with an external effect, the command states before retrying that a retry after that time may produce the effect twice, such as a second email |
| Retry a "stuck" job | Only after checking no live worker still runs it (stalled-job detection), so a slow job is not run twice |
| Replay a webhook | Reprocesses the stored event, keeping its identity and duplicate protections (ADR-0066) |
| Cancel a job | Distinguishes preventing a start from requesting a running job to stop; no implicit rollback |

An administration command never silently disables idempotency: retries are safe precisely because tasks are idempotent (ADR-0052).

**5. Risky actions, not only destructive ones.** Blocking an account, revoking sessions or replaying a thousand emails are not destructive but are sensitive. For them: explicit display of environment and target; interactive confirmation, or an explicit option for automated runs; a bounded scope for bulk actions; a preview without changes where it makes sense. A preview (`--dry-run`) shows a plan at a given moment and does not guarantee the state at execution: preconditions are checked again when acting (ADR-0047).

**6. Diagnostics work when the application does not.** Each check is independent and time-limited, and the result can be partial ("database unavailable; storage reachable; queues not checkable"). Exit codes are documented, a `--json` output is available, secrets and sensitive data are masked, and recent errors are reported as trace identifiers rather than payloads (ADR-0050).

**Command catalog.**

| Area | Commands |
| --- | --- |
| Jobs (ADR-0052, ADR-0053) | List failed or stuck jobs; show a job and its error; retry; cancel |
| Accounts (ADR-0070–ADR-0072) | Find an account; block and unblock; revoke all sessions; start deletion |
| Organizations | Show members and owners (useful when nobody can access an organization any more) |
| Webhooks (ADR-0066) | List received events; replay an event's processing |
| Restore (ADR-0079) | Apply again, after a database restore, the account deletions completed since the backup |
| Files (ADR-0059) | Run reconciliation (a count); delete orphan objects, after showing their number and dates and asking for confirmation; `storage check` (ADR-0057) |
| Diagnostics | One health report: database, migrations, pending jobs and age of the oldest, outbox backlog, number of orphan stored objects (ADR-0059), recent errors |
| Configuration | Check production configuration: legal placeholders (C09), secrets present, no demo values |

The catalog is required only for components present in a project: a derived project that removes a component removes its commands.

**Operations guide.** `docs/operations.md` gives, for each common situation ("an account receives no emails", "a job fails in a loop", "an account is compromised"), the command to run.

**Not in the foundation.** A web administration interface, decided per project when a support team needs one; it requires a platform administrator role distinct from organization roles (ADR-0044), with audited access. Acting as an account to troubleshoot (impersonation) is not provided; if a project needs it, it is audited and visible to the account concerned (ADR-0054).

**Depends on:** ADR-0009, ADR-0040, ADR-0044, ADR-0045, ADR-0047, ADR-0048, ADR-0050, ADR-0052, ADR-0053, ADR-0054, ADR-0059, ADR-0066, ADR-0070, ADR-0072, ADR-0077, ADR-0078, ADR-0079, ADR-0081.

## Sources

- [Typer](https://typer.tiangolo.com/)
- [Procrastinate, command line](https://procrastinate.readthedocs.io/en/stable/howto/basics/command_line.html)
- [GitHub Actions, workflow\_dispatch](https://docs.github.com/en/actions/using-workflows/events-that-trigger-workflows#workflow_dispatch)
