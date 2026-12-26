# docs(readme): make the quick start work from a fresh clone

- **Task ID:** 2026-12-24-1555Z_none_readme-quick-start
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 8 of 9 on feat/organization-members-api, base feat/profile-name-change
- **Feature flag:** none

## Context
The quick start of the README did not work when followed word for word. mise refuses the configuration of a new clone until `mise trust` is run, and `docker compose down` finds no Compose file outside mise. The README also described an application with no business feature.

It now opens with the Windows warning and its reasons (ADR-0088), and says which container engine to install on Linux, WSL 2 and macOS, the license condition of Docker Desktop, and that access to Docker equals root rights (ADR-0086). The commands then lead from the clone to the demo account signed in.

It also explains the accented text that development shows until a language is chosen (ADR-0076), which otherwise looks like a fault.

## Decisions made during the work
- To confirm: the README explains the accented text and gives the line that switches to English. What development shows is unchanged.
  - Alternative: show English by default in development. It would go against the purpose of the pseudo-locale in ADR-0076, and it is a change of code.
- To confirm: the clone command holds `REPOSITORY_URL`, to be replaced by the reader, since no file of the repository gives its public address.
  - Alternative: write the address, which each project started from this foundation would then have to change.
- To confirm: the installation of WSL 2, Docker Engine and mise is a link to their official guides with the few points that matter here, not a copy of their commands, which would go out of date.

## Findings
- The `clean-start` job of CI does not see a missing `mise trust`: the action that installs mise trusts the configuration itself. A change to documents alone does not start that job either.
- With `COMPOSE_PROJECT_NAME` set, `docker compose down` outside mise ends with success and stops nothing.

## Open points
- The Windows and macOS instructions were checked against the decision records and, for WSL, Microsoft's guide. They were not run on those systems.
- The quick start was run on a machine where Docker, mise and the pinned tools were already installed: the first download of the tools was not part of the proof.

## How to check
- On Linux, follow "Quick start" of the README from a new clone, with ports 5432, 1025, 8025, 8000 and 5173 free. It ends signed in as the demo account.
- When the project already runs on the machine, follow the last paragraph of "Stop it, or change a port" first, so the new copy has its own database.

## Verification
- Red tests: none, as the change holds no code. The arbiter agreed.
- The quick start, run from a new clone with an empty database: the README's command block as written (the address replaced), `mise run dev`, then in Chromium the language line and the sign-in as the demo account. On the text before the review's corrections, the same walk also showed the demo items and a sign-up email in Mailpit. `mise exec -- docker compose down` stopped the services and kept the database's volume. A second copy with its own `.env` ran beside the first one's database.
- Review: behavior, code quality, security, and a general review by another model. Two blocking findings, fixed: the clone command's angle brackets, which a shell reads as redirections, and the missing advice on opening the project from an editor under WSL. Four minor ones, fixed: the emails lost by `docker compose down`, a language cookie that ended with the browser session, and the names of Mailpit and of the audit log. None was rejected.
- General review: done, findings in .agent-review/round-1/general-review.md (a working file, not kept: its findings are among those above)
- Checks: "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)".
