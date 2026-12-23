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

Every command of `python -m app.operations` has the same exit codes: `0` when it did what was asked, or showed what it would do (`--dry-run`); `1` when it refused or could not (an unknown target, a state that forbids it, no confirmation, no database); `2` on a wrong argument. `--json`, placed before the area (`python -m app.operations --json jobs list`), prints one object with `"ok"`, and on a refusal `"error"`, instead of lines for a person. Instants are RFC 3339 UTC with six fractional digits. Secrets are never printed; an address is masked (`a***@example.org`).

## The catalog

| Area | Command | What it does |
| --- | --- | --- |
| Diagnostics | `python -m app.diagnostics [--json]` | One health report: database, migrations, queue, email outbox, orphan stored objects, latest failed jobs. Partial when a part does not answer |
| Configuration | `python -m app.check_configuration [--json]` | What a production deployment still needs: secrets present, no development value of the kinds it knows (the development sender, an address that is not `https`, plain-HTTP cookies), release flags still on (a warning). It does not recognize the development secrets committed in the repository. Prints names, never values |
| Files | `python -m app.storage_check [--json]` | The configured storage works as the application needs it (ADR-0057) |
| Files | `python -m app.operations files reconcile` | Counts the stored objects no row names; deletes nothing |
| Jobs | `jobs list [--failed] [--stalled] [--limit N]` | The failed and the stalled jobs, newest first |
| Jobs | `jobs show ID` | One job: status, `stalled`, `created_at`, task, attempts, and the *names* of its arguments, never their values |
| Jobs | `jobs retry ID` | Runs a failed job again, or a running job whose worker is gone |
| Jobs | `jobs cancel ID` | Cancels a job that has not started |
| Accounts | `accounts find (--id ID \| --email ADDRESS)` | One account's identifier, status and masked address |
| Accounts | `accounts block ID` | Makes an active account unusable at once: status `blocked`, its sessions deleted |
| Accounts | `accounts unblock ID` | Gives a blocked account its sign-in back (never an account being deleted) |
| Accounts | `accounts revoke-sessions ID` | Deletes every session of the account; it can sign in again |
| Accounts | `accounts start-deletion ID [--language L]` | Does what the account's own request does (C08): blocks the account, queues the task that completes the deletion |
| Organizations | `organizations members ID` | Members and owners with their roles and statuses, owners first: useful when nobody can reach an organization any more |

The commands that change something (`jobs retry`, `jobs cancel` and the four account actions after `find`) take the options of the previous section. The first three rows of the table run as modules of their own (`python -m app.…`); the others are `python -m app.operations <area> <command>`.

### Jobs

Retrying and canceling go through the queue engine's own functions, never its tables.

| Command | Guarantee |
| --- | --- |
| `jobs retry` | Only from `failed`, or from `running` when the worker is gone (`stalled`: no heartbeat for 30 seconds), and never a job that was asked to abort. The job is read again just before the engine is called; the engine itself does not check whether a worker is alive, so a worker that takes a stalled job within that one round trip is not seen. A job that was canceled is not retried: defer the task again from its cause |
| `jobs cancel` | Only a job that has not started (`pending`). A running job is not stopped by this command, and nothing is rolled back |

A retry runs the task again. Every task is idempotent (ADR-0052), but a provider remembers an idempotency key for a limited time (ADR-0053): a retry after that time may repeat an external effect, such as a second email. The command says so in the plan it prints before it acts, and again in its answer.

The queue's tables belong to the engine, so the audit event cannot be in their transaction. It is written first, as `ops.job_retry_requested` or `ops.job_cancel_requested`, and says the operator *asked*; then the job is read again, and the engine is called only if the job is still in a state the command allows. The command's answer says what the engine did (or that it refused, for example when a newer job holds the queueing key) with the same `operation_id`; the engine's refusal is not written to the log. A trace with no effect is possible (the job changed in between); an effect with no trace is not.

### Accounts

A blocked account is refused by every service that reads an account (sign-in, session reading, password reset, email change, a provider's return), so blocking needs nothing else. Blocking deletes the account's sessions and its pending links (a reset or email-change link asked for before), and does not delete its data or its organizations. `accounts start-deletion` is refused, before anything is written, when the account is not active (a blocked account is unblocked first, a deliberate step; deleting it without giving its sign-in back needs a change of the authentication package, not built), when it is the only owner of an organization that has other members (C11: make another member an owner first), or when `APP_PUBLIC_URL` is not set (the confirmation email needs it). Its audit event carries the operation identifier that the task's completion event carries too.

## What to run when

**An account receives no emails.** `python -m app.diagnostics`: the `email_outbox` check shows how many emails wait and since when, and `queue` shows failed jobs. `jobs list --failed` shows the failed sends (`platform.email.send`); `jobs show ID` shows the attempts. If the sender or host is wrong, `python -m app.check_configuration` names the missing setting. After fixing the cause, `jobs retry ID`.

**A job fails in a loop.** `jobs list --failed`, then `jobs show ID` for the task and its attempts. A job is retried automatically a bounded number of times and then ends as `failed` (ADR-0052): it is not looping when it is in this list, it has stopped. Find the cause in the logs, using the trace identifier of the failing request or task, then fix and `jobs retry ID --dry-run`, then `jobs retry ID`. If the job should never run, `jobs cancel ID` works only before it starts: a failed job stays in the list until the queue's retention removes it.

**An account is compromised.** `accounts find --email ADDRESS` to get its identifier; `accounts block ID --operator … --reason "ticket 123"` ends its sessions and refuses its sign-in; the person recovers through the support procedure of the project, which changes the password before `accounts unblock ID` gives the sign-in back (the command does not change a password: whoever knows it can sign in again). To end sessions without refusing the sign-in (a lost device), `accounts revoke-sessions ID`; the person's own "sign out everywhere" does the same.

**Nobody can reach an organization.** `organizations members ID` shows its owners and their account statuses. Making a member an owner needs a role change by an owner: when there is none left, this is a repair procedure for the project's maintainers, not a command yet (see below).

**Before the first deployment.** `python -m app.check_configuration` with the production settings and `python -m app.storage_check`; then `python -m app.diagnostics` after the first migration. Then turn on the nightly security scan (next section).

## The nightly security scan

`.github/workflows/nightly-scan.yml` scans the dependencies and the production image of `main` each night, with the commands and the exception files of the pull requests' checks (their expiry dates included), so an advisory published after the last merge is seen (ADR-0078). It is switched off until the first deployment: before it, the alerts would reach nobody.

- **Turn it on:** in the repository's settings, under Secrets and variables, Actions, Variables, create the variable `NIGHTLY_SCAN` with the value `on` (or `gh variable set NIGHTLY_SCAN --body on`). Then start it once by hand (`gh workflow run nightly-scan.yml`) and read the run. Deleting the variable turns it off. To scan again, start a new run: starting only the job `report` of an old run again would write that run's old findings.
- **What it does:** when a scan fails, it opens the issue "Nightly security scan: current findings", or rewrites it when it is open. The issue shows the end of what the scan printed, a finding or the error of a scanner that broke. Rewriting an open issue notifies nobody: while it is open, read it again. When every scan passes, it closes the issue.
- **What to do with a finding:** the same as on a pull request, which the finding blocks too: update or replace the dependency, or add a dated exception (`osv-scanner.toml`, `.trivyignore`). The issue is as public as the repository. For a secret found in the image, Trivy masks the value but prints the lines around it: revoke the secret, and look at those lines too.
- **What it does not see:** it builds the image from `main`, and does not read the image that runs in production, which can be older (ADR-0078, point 5). On a public repository, GitHub stops scheduled workflows after 60 days without activity; the Actions page starts them again.

## Not built yet

The commands use `argparse`, like `seed` and `storage_check`, where ADR-0074 names Typer (ADR-0215 amends it); the audit log holds what an operator asked of the queue, not what the engine answered. Commands the catalog of ADR-0074 lists and this repository does not have: cancel of a *running* job (an abort request), listing and replaying received webhooks (webhook reception is not built), applying again after a restore the account deletions completed since the backup, deleting orphan objects, finding an organization by name, and the operators' own commands of the backoffice (`operators create`, `operators reset`, set maintenance, run a periodic task now). The legal placeholders check of the configuration (C09) waits for the legal pages. The diagnostics' recent errors are failed jobs by identifier and task: errors of requests are in the logs, with their trace identifiers.

Manual SQL on production is the exceptional repair procedure, only for an outage that prevents using the services: two maintainers, the statements written and reviewed first, run in a transaction, and the reason and the statements kept in the incident report. It is never the way to do what a command above does.
