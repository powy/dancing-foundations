# Operations

How to look at a running application and act on it without typing SQL by hand. The decision is ADR-0074; this guide gives the commands, their guarantees and what to run in the common situations. The commands that other backends must also have are in [`contract/commands.md`](../contract/commands.md); the rest of this catalog belongs to the FastAPI backend.

## Where the commands run, and who may run them

The commands run from a controlled environment using the deployed version of the application: a one-off container or an operations job, never attached to the process that serves the application. They read the same settings as the application (`APP_*`), so they need `APP_DATABASE_URL`, the application role's address.

**How to launch them on production is left to fill in when the host is chosen (ADR-0040).** Until a project writes it here, nothing is run on production and nobody sets up another way. When it does, it states in this section: the exact command of the host's facility (a one-off container or job), who may launch it (named maintainers), where the production credentials are readable (nowhere else), and where the host records who launched each run. A GitHub workflow is another way, and needs its own decision record first (ADR-0074).

In development, run the commands from the repository: `uv run --directory backend python -m app.operations …`.

The rule, whatever the tool: only named maintainers act on production; what runs is reviewed code of the deployed version; every run is recorded with who triggered or approved it.

## What every command that changes something does

- **Operator.** `--operator` is the handle the person declares (lowercase letters, digits, dots, dashes, underscores: `ana.martin`). It is a declaration, not a proof: a container's user is not the person acting, and the host's own record is the proof of who launched the run. The audit event says the identity was `declared`.
- **Reason.** `--reason` is mandatory, 3 to 500 characters, and written in the audit log as is. Write no address, name or other personal data in it; refer to a ticket or an identifier.
- **Plan and confirmation.** Before acting, the command prints the environment, the action, the target and the reason on the standard error. On a terminal it asks you to type `yes`; with no terminal it refuses unless `--yes` is given, which is for scripts.
- **Preview.** `--dry-run` runs the service with every rule it applies for real, shows what it would do and writes nothing: the audit event and any queued job are rolled back with it. A preview shows the state at one moment; the real run checks again.
- **Audit.** The action and its audit event (`audit_events`, codes `ops.*`, never visible to customers) are written in the same transaction, so an action never succeeds without its trace. The event holds the operator, `identity: declared`, the environment and the reason; the actor type is `operator`. Jobs are the exception, below.

## Exit codes and output

Every command of `python -m app.operations` has the same exit codes: `0` when it did what was asked, or showed what it would do (`--dry-run`); `1` when it refused or could not (an unknown target, a state that forbids it, no confirmation, no database); `2` on a wrong argument. `--json`, placed before the area (`python -m app.operations --json jobs list`), prints one object with `"ok"`, and on a refusal `"error"`, instead of lines for a person. Instants are RFC 3339 UTC with six fractional digits. An address is masked (`a***@example.org`) and secrets are never printed, with one exception: `operators create` and `operators reset` print the enrollment code of the invitation, once. (`operators totp-code` prints the code of a secret that is published, and never in production.)

## The catalog

| Area | Command | What it does |
| --- | --- | --- |
| Diagnostics | `python -m app.diagnostics [--json]` | One health report: database, migrations, queue, email outbox, orphan stored objects, latest failed jobs. Partial when a part does not answer |
| Configuration | `python -m app.check_configuration [--json]` | What a production deployment still needs: secrets present, no development value of the kinds it knows (the development sender, an address that is not `https`, plain-HTTP cookies), release flags still on (a warning). It does not recognize the development secrets committed in the repository. Prints names, never values |
| Files | `python -m app.storage_check [--json]` | The configured storage works as the application needs it (ADR-0057) |
| Files | `python -m app.operations files reconcile` | Counts the stored objects no row names; deletes nothing |
| Jobs | `jobs list [--failed] [--stalled] [--limit N]` | The failed and the stalled jobs, newest first |
| Jobs | `jobs show ID` | One job: status, `stalled`, `created_at`, task, attempts, and the *names* of its arguments, never their values |
| Jobs | `jobs retry ID` | Queues a failed job again (not an email or a data export, whose failure is final), or a running job whose worker is gone; a worker runs it later |
| Jobs | `jobs cancel ID` | Cancels a job that has not started |
| Accounts | `accounts find (--id ID \| --email ADDRESS)` | One account's identifier, status, masked address and sign-in methods: the password, and each linked provider by its issuer |
| Accounts | `accounts block ID` | Makes an active account unusable at once: status `blocked`, its sessions deleted, the open invitations it sent revoked; answers how many of each |
| Accounts | `accounts unblock ID` | Gives a blocked account its sign-in back (never an account being deleted); an invitation it sent that is still open is revoked, and no revoked one comes back |
| Accounts | `accounts revoke-sessions ID` | Deletes every session of the account; it can sign in again |
| Accounts | `accounts start-deletion ID [--language L]` | Does what the account's own request does (C08): blocks the account, queues the task that completes the deletion |
| Organizations | `organizations members ID` | Members and owners with their roles and statuses, owners first: useful when nobody can reach an organization any more |
| Operators | `operators create --email ADDRESS --name NAME --role ROLE [--language L]` | Invites an operator of the backoffice, the first one included, with the role `support`, `operations` or `lead`: sends the link by email, prints the enrollment code once |
| Operators | `operators reset --email ADDRESS` | Ends everything an operator signs in with (password, authenticators, recovery codes, sessions) and invites them again: sends the link by email, prints the enrollment code once |
| Operators | `operators totp-code` | Development and tests only: the current code of the fixed authenticator secret. Production has none and refuses the setting |

The commands that change something (`jobs retry`, `jobs cancel`, the four account actions after `find`, `operators create` and `operators reset`) take the options of the previous section. The first three rows of the table run as modules of their own (`python -m app.…`); the others are `python -m app.operations <area> <command>`.

### Jobs

Retrying and canceling go through the queue engine's own functions, never its tables.

| Command | Guarantee |
| --- | --- |
| `jobs retry` | Only from `failed`, or from `running` when the worker is gone (`stalled`: no heartbeat for 30 seconds), and never a job that was asked to abort. A failed job is refused when its task says that its failure is final, and the answer says what to do instead: the content of a failed email (`platform.email.send`) is erased when the failure is recorded, a failed data export (`platform.accounts.generate_data_export`) has given its file up. The job is read again just before the engine is called; the engine itself does not check whether a worker is alive, so a worker that takes a stalled job within that one round trip is not seen. Nor is the periodic task that ends a stalled job as failed: an email or an export ended in that moment runs again, does nothing and shows as succeeded. A job that was canceled is not retried, the engine does not allow it: defer the task again from its cause |
| `jobs cancel` | Only a job that has not started (`pending`). A running job is not stopped by this command, and nothing is rolled back |

A retry queues the job again: the command answers `queued again`, not that the task succeeded, and `jobs show ID` says how it ends. Every task is idempotent (ADR-0052), but a provider remembers an idempotency key for a limited time (ADR-0053): a retry after that time may repeat an external effect, such as a second email. The command says so in the plan it prints before it acts, and again in its answer.

The queue's tables belong to the engine, so the audit event cannot be in their transaction. It is written first, as `ops.job_retry_requested` or `ops.job_cancel_requested`, and says the operator *asked*; then the job is read again, and the engine is called only if the job is still in a state the command allows. The command's answer says what the engine did (or that it refused, for example when a newer job holds the queueing key) with the same `operation_id`; the engine's refusal is not written to the log. A trace with no effect is possible (the job changed in between); an effect with no trace is not.

### Accounts

`accounts find` lists the sign-in methods that can be used, as `sign_in_methods` with `--json`: `kind` (`password` or `provider`) and the provider's `issuer`. It never shows the account's identifier at the provider (the subject), so it does not say whose account it is there; the same issuer twice means two accounts of that provider are linked.

A blocked account is refused by every service that reads an account (sign-in, session reading, password reset, email change, a provider's return). Blocking deletes the account's sessions and its pending links (a reset or email-change link asked for before), revokes the open invitations it sent in every organization, and does not delete its data or its organizations. An invitation is refused, when read and when accepted, while the account that sent it is not active. Unblocking restores none of this: an invitation still open is revoked at that moment, and someone with the right to invite sends a new one. With `--json`, `accounts block` and `accounts unblock` answer the number in `invitations_revoked`, apart from `sessions_removed`. `accounts start-deletion` is refused, before anything is written, when the account is not active (a blocked account is unblocked first, a deliberate step; deleting it without giving its sign-in back needs a change of the authentication package, not built), when it is the only owner of an organization that has other members (C11: make another member an owner first), or when `APP_PUBLIC_URL` is not set (the confirmation email needs it). Its audit event carries the operation identifier that the task's completion event carries too.

### Operators

An operator of the backoffice is an identity of its own, tied to no account (ADR-0116). `operators create` writes the operator, the invitation, its email and its audit event (`ops.operator_invited`) in one transaction. Accepting the invitation takes two secrets, which must reach the person by two ways: the link, in the email, and the enrollment code, which only the answer of the command shows. Only their hashes are stored, so neither can be shown again, and both expire after 24 hours. The command never prints the link.

The enrollment code is on the standard output, which the host may keep with the run: who can read that record can read the code, which is useless without the link. The plan, on the standard error, holds neither the code nor the whole address.

The person accepts through the operators' API (`contract/openapi-operator.json`), which chooses the password and enrolls the authenticator, within 30 minutes: an enrollment left unfinished needs a new invitation, which `operators reset` starts. `app/backoffice.py` holds that API, and the process that serves it needs `APP_OPERATOR_TOTP_KEY`, the key of the authenticator secrets. Keep that key as carefully as the database's backups and apart from them: without it no operator's authenticator works, and with both anyone computes the codes.

Once enrolled, the operator signs in through the same API: the password, then a code of the authenticator or one of the recovery codes, each of which works once. A session ends after 30 minutes without a request and at most 12 hours after the sign-in; `APP_OPERATOR_SESSION_IDLE_LIFETIME_SECONDS` and `APP_OPERATOR_SESSION_ABSOLUTE_LIFETIME_SECONDS` can shorten both, not lengthen them, and a shorter idle delay also applies to the sessions already open; a shorter total applies to the next sign-ins only. Each sign-in writes `access.operator_signed_in`, with the kind of code used: a recovery code may mean a lost phone.

A sensitive request needs a second factor proved less than five minutes before, at the sign-in or since: without it the API answers `403` with the code `step_up_required`, and the operator gives a new code. The changes an operator makes to their own access are sensitive.

A signed-in operator changes their own password (with the current one), adds and removes authenticators, generates new recovery codes and ends their other sessions; each writes an `access.operator_*` event. The last authenticator cannot be removed, whatever recovery codes are left. For a lost phone the operator signs in with a recovery code, adds the new authenticator, then removes the old one; with no recovery code left, only `operators reset` gives the access back. A new password ends the operator's other sessions; the other changes do not. An attempt at the current password counts with those of the sign-in, below.

Five attempts at the password, five at the codes of the sign-in, or five at a fresh proof, in a window of 15 minutes refuse the operator's next ones with `429` until the window ends; right ones count too, and the open sessions stay. Whoever knows an operator's address can use up the attempts at the password on purpose. Nothing unlocks an operator sooner, `operators reset` included. `APP_RATE_LIMIT_OPERATOR_WINDOW_SECONDS` and `APP_RATE_LIMIT_OPERATOR_ATTEMPT_MAX` can make the limit stricter, never looser; `APP_RATE_LIMIT_OPERATOR_ADDRESS_MAX` is the limit of one client address. The process needs `APP_RATE_LIMIT_SECRET`, without which every sign-in and fresh proof answers `503`, and `APP_TRUSTED_PROXY_ADDRESSES` when it is behind a proxy. Refused attempts are not in the audit log yet, so do not open this API to the internet.

`operators create` refuses an address that is already an operator's and writes nothing, whatever the operator's status. It needs `APP_BACKOFFICE_URL`, the base of the link, and so does `operators reset`.

`operators reset` deletes, in one transaction, the operator's password, authenticators, recovery codes, sessions, unfinished sign-ins and invitations, and starts a new invitation as `operators create` does, with the audit event `ops.operator_access_reset`. The operator is `invited` until they enroll again; their role, name and language stay. Run again, it replaces the invitation: only the last link and the last code work. An email of an earlier invitation that was delayed may arrive after the last one: its link is refused, and the other email has the right one. It refuses a suspended operator, whom it would let back in. It accepts the last `lead`: until they enroll, nobody can manage the operators but the command line. The email is that of an invitation and does not say that an access was reset: tell the person.

`operators totp-code` prints the code an authenticator application would show for `APP_OPERATOR_FIXED_TOTP_SECRET`, so that a test or a developer needs no phone. Production refuses to start with that secret. On a process that has the secret, an operator who enrolls receives it as their authenticator. Give the secret to the one command, never in `.env`, which the migration reads too, as production:

```
APP_ENVIRONMENT=development APP_OPERATOR_FIXED_TOTP_SECRET=TESTTESTTESTTESTTESTTESTTESTTEST \
  mise exec -- uv run --directory backend python -m app.operations operators totp-code
```

## What to run when

**The backoffice has no operator yet.** `operators create --email ADDRESS --name NAME --role lead --operator … --reason "first operator" --dry-run`, then the same without `--dry-run`. Give the enrollment code to the person by voice or by a private message, never by email. Do not run it on production yet: no email leaves there until the adapter of an email provider exists, so the command would reserve the address and the link would never arrive.

**An operator lost their password, or their phone and their recovery codes.** Check by another way than email that the request comes from the person: whoever holds both secrets of the new invitation takes the access over, with its role. Then `operators reset --email ADDRESS --operator … --reason "ticket 123" --dry-run`, then the same without `--dry-run`, and give them the enrollment code by voice or by a private message. The same command invites again an operator whose invitation expired or whose code was lost, and ends every session of an operator whose access is in the wrong hands. As for the first operator, it needs an email provider: until one exists, the link does not leave production.

**An account receives no emails.** `python -m app.diagnostics`: the `email_outbox` check shows how many emails wait and since when, and `queue` shows failed jobs. `jobs list --failed` shows the failed sends (`platform.email.send`); `jobs show ID` shows the attempts. If the sender or host is wrong, `python -m app.check_configuration` names the missing setting. A failed email cannot be sent again: its content is erased when the failure is recorded, and `jobs retry ID` is refused. A job can also fail without recording its result, because the database did not answer: its email then still counts as waiting in `email_outbox`, its retry is refused too, and no command sends or ends that email. A job whose worker died is not one of these: once a worker runs, it is retried, or its email ends as failed, within about a minute and a half. After fixing the cause, the person asks again (a new sign-up or reset link), or whoever invited them sends the invitation again.

**A job fails in a loop.** `jobs list --failed`, then `jobs show ID` for the task and its attempts. A job is retried automatically a bounded number of times and then ends as `failed` (ADR-0052): it is not looping when it is in this list, it has stopped. Find the cause in the logs, using the trace identifier of the failing request or task, then fix and `jobs retry ID --dry-run`, then `jobs retry ID`; for an email or a data export, whose failure is final, the refusal says what to do instead. If the job should never run, `jobs cancel ID` works only before it starts: a failed job stays in the list until the queue's retention removes it.

**An account is compromised.** `accounts find --email ADDRESS` to get its identifier; `accounts block ID --operator … --reason "ticket 123"` ends its sessions, revokes the invitations it sent and refuses its sign-in; the person recovers through the support procedure of the project, which changes the password before `accounts unblock ID` gives the sign-in back (the command does not change a password: whoever knows it can sign in again).

Blocking is not enough on its own: it keeps the sign-in methods, so a provider an attacker linked signs them in again after the unblock. Before unblocking, run `accounts find --id ID` and check each sign-in method with the person. If they do not recognize a provider, or one is listed more often than they linked it, keep the account blocked and escalate to the project's maintainers: no command removes a provider yet. Unblocking does not restore the invitations the block revoked: someone with the right to invite sends new ones.

To end sessions without refusing the sign-in (a lost device), `accounts revoke-sessions ID`; the person's own "sign out everywhere" does the same.

**Nobody can reach an organization.** `organizations members ID` shows its owners and their account statuses. Making a member an owner needs a role change by an owner: when there is none left, this is a repair procedure for the project's maintainers, not a command yet (see below).

**Before the first deployment.** `python -m app.check_configuration` with the production settings and `python -m app.storage_check`; then `python -m app.diagnostics` after the first migration. Then turn on the nightly security scan (next section).

## The nightly security scan

`.github/workflows/nightly-scan.yml` scans the dependencies and the production image of `main` each night, with the commands and the exception files of the pull requests' checks (their expiry dates included), so an advisory published after the last merge is seen (ADR-0078). It is switched off until the first deployment: before it, the alerts would reach nobody.

- **Turn it on:** in the repository's settings, under Secrets and variables, Actions, Variables, create the variable `NIGHTLY_SCAN` with the value `on` (or `gh variable set NIGHTLY_SCAN --body on`). Then start it once by hand (`gh workflow run nightly-scan.yml`) and read the run. Deleting the variable turns it off. To scan again, start a new run: starting only the job `report` of an old run again would write that run's old findings.
- **What it does:** when a scan fails, it opens the issue "Nightly security scan: current findings", or rewrites it when it is open. The issue shows the end of what the scan printed, a finding or the error of a scanner that broke. Rewriting an open issue notifies nobody: while it is open, read it again. When every scan passes, it closes the issue.
- **What to do with a finding:** the same as on a pull request, which the finding blocks too: update or replace the dependency, or add a dated exception (`osv-scanner.toml`, `.trivyignore`). The issue is as public as the repository. For a secret found in the image, Trivy masks the value but prints the lines around it: revoke the secret, and look at those lines too.
- **What it does not see:** it builds the image from `main`, and does not read the image that runs in production, which can be older (ADR-0078, point 5). On a public repository, GitHub stops scheduled workflows after 60 days without activity; the Actions page starts them again.

## Not built yet

The commands use `argparse`, like `seed` and `storage_check`, where ADR-0074 names Typer (ADR-0215 amends it); the audit log holds what an operator asked of the queue, not what the engine answered. Commands the catalog of ADR-0074 lists and this repository does not have: cancel of a *running* job (an abort request), listing and replaying received webhooks (their reception is built, `platform/webhooks/`), applying again after a restore the account deletions completed since the backup, deleting orphan objects, finding an organization by name, and the operators' other commands of the backoffice (set maintenance, run a periodic task now). Removing a sign-in method (ADR-0070) has no command either. The page that accepts an invitation is not built either, nor the command that starts the backoffice's process. The legal placeholders check of the configuration (C09) waits for the legal pages. The diagnostics' recent errors are failed jobs by identifier and task: errors of requests are in the logs, with their trace identifiers.

Manual SQL on production is the exceptional repair procedure, only for an outage that prevents using the services: two maintainers, the statements written and reviewed first, run in a transaction, and the reason and the statements kept in the incident report. It is never the way to do what a command above does.
