# ADR-0219: Failures an operator cannot retry

- **Status:** Proposed
- **Date:** 2026-12-24
- **Topic:** Operations
- **Related:** amends ADR-0074 (point 4); ADR-0052, ADR-0079, ADR-0218

## Context

ADR-0074 lets an operator retry any failed job. Some tasks end their work when their last attempt fails: an email's content is erased, a data export gives its file up. Such a job, run again, finds nothing to do and is shown as succeeded, so the operator believes the email left.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **The task declares that its failure is final, with the reason (chosen)** | One sentence beside the task's other declarations; the refusal says what to do instead; no read of the task's tables | The same answer for every failed job of the task, even one that failed before it could record its result |
| Each task checks the job's own row | Exact for each job | A query and a contract more per task, for a rare case |
| Accept the retry and warn | Nothing to declare | The job still ends as succeeded with nothing done |

## Decision

- A task whose failed job would do nothing if it ran again declares the reason (`no_retry_reason` of `register_task`). `jobs retry` refuses its failed jobs with that sentence, in a preview too, and writes no audit event.
- The email and the data export declare one. Every other task keeps the retry: an account deletion or a removal of objects resumes.
- A stalled job has not failed, so it can be retried whatever its task declares.
- The worker and the operations command line import the same list of modules with tasks (`known_tasks.py`), so the command knows what each task declares.

## Consequences

An email job that failed because the database did not answer leaves its row `queued`, with its address and content, and its retry is refused too. No command sends or ends that email, and the purge never removes a queued one.
