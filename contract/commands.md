# Commands

What every backend's image runs, and the commands the conformance suite and the stacks call in the backend's container (ADR-0123 rule 1, spec [CTR](../docs/specs/CTR-backend-neutral-contract.md), CTR-R21). The suite and the stacks call a command by this name, so it never depends on the backend. FastAPI keeps a larger catalog of its own (ADR-0074); this file lists the required set, and grows as the base builds each command (CTR-S11, CTR-S12).

## The executable

Every image exposes one executable name for its commands: **`python`**. It is the name the FastAPI image already runs (`CMD ["python", "-m", "app.serve"]`, ADR-0074, CTR-Q14); the other backends' images expose the same name, whatever they are written in, and give it the same arguments. A command below is the executable followed by its arguments, run in the image's working directory, with the settings of `contract/settings.md` in the environment.

## Process commands

The process interface of ADR-0123 rule 1: what an image starts as a long-running process. They are not part of the required command set below, and they take no `--json`.

| Command | Arguments | What it does | Exit codes |
| --- | --- | --- | --- |
| `serve` | `-m app.serve` | Starts the HTTP process. On a stop signal it answers in the order of ADR-0080: readiness fails first, then connections are refused, and open requests finish. | `0` after an ordered stop; non-zero when it refuses to start (a wrong, late or unreachable database, an invalid setting), with one line saying why. |
| `worker` | `-m app.worker` | Starts the worker: the same start-up checks as `serve`, then takes jobs until a stop signal, lets the running ones finish within `APP_SHUTDOWN_TIMEOUT_SECONDS` and asks the rest to stop. | `0` after an ordered stop; `1` when it refuses to start (the database is wrong, behind the code, or not configured). |

## Required commands

| Command | Arguments | What it does | Exit codes | `--json` |
| --- | --- | --- | --- | --- |
| `migrate` | `-m alembic upgrade heads` | Applies every migration of every series to the database of `APP_MIGRATION_DATABASE_URL`, as the owner role, each revision in its own transaction, then stops. Running it again changes nothing. | `0` when the database is at every head; non-zero when a revision fails or the database is not reachable. | none: the command prints the migrations it applies, for a person |
| `argon2_benchmark` | `-m app.argon2_benchmark` | Hashes passwords with the settings' Argon2id parameters, for each number of concurrent hashes (`--concurrent 1,2,4`, the default) and, when asked, each number of processes (`--processes 1,2`; default `APP_ARGON2_PROCESSES`), `--rounds` times (default 3), and prints the latency of a hash and the peak memory of the workers. Run it on the target machine before going to production. Writes nothing; needs no database. | `0` when it ran; non-zero on a wrong argument or setting. | `{"parameters": {"memory_kib", "time_cost", "parallelism"}, "concurrent_hashes_allowed_per_process", "results": [{"concurrent_hashes", "processes", "hashes", "median_latency_ms", "max_latency_ms", "peak_memory_mib"}]}` |
| `seed` | `-m app.seed` | Creates the demo data of a development or demo database: the account `demo@example.org` with the published password `demo-passphrase-2026`, its profile, its acceptance of the terms in force, its personal organization and four items in it. Running it again changes nothing: it finds the account and writes nothing. Refuses the `production` environment unless `--allow-production` is given (the password is public). Run after `migrate`, as the application role. | `0` when the data is there, created or already; `1` when it refuses (production without the flag, no database configured); `2` on a wrong argument. | `{"result": "created" or "already_there", "email", "password"}` |
| `storage_check` | `-m app.storage_check` | Checks the configured file storage with one small object under the prefix `check/`: writes it, reads it back, copies it, lists it, asks for a signed address for `GET` and `PUT`, deletes both objects and checks they are gone (ADR-0057). Touches no row and no other object, and removes what it wrote even when a step fails. Run it after configuring a bucket and when a key changes. | `0` when every step passed; `1` when a step failed or no storage is configured; `2` on a wrong argument. | `{"ok", "steps": [{"name", "ok", "detail"}]}`, the steps being `write`, `read`, `copy`, `list`, `signed_url`, `delete`; with no storage configured, `steps` is empty and `error` says why |

## Not written yet

The rest of the required set arrives with the commands themselves: the configuration check, diagnostics, `operators create`, `operators reset`, set maintenance, run a periodic task now, and `operators totp-code` (CTR-S12 and the BKO spec). Their names are reserved by CTR-R21.
