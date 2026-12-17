# test(e2e): run the end-to-end suite at each step of the stack of features

- **Task ID:** 2026-12-17-1811Z_none_e2e-backfill
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 71 of 83 on build/services-and-roles, base build/image-cleanup
- **Feature flag:** none

## Context
The end-to-end suite (`mise run e2e`) was run at each step of the stack of features, from the account pages to object storage, and passed at every one of the twenty. Each run used a throwaway worktree of the branch, after `mise run web:install`, one stack at a time. The branches were not changed. This branch adds only this document.

## Decisions made during the work
- To confirm: the runs were done by a script kept outside the repository, which retries a failing branch once and stops at the first failure that repeats. No branch failed or needed a retry, so the retry never applied.

## How to check
For a branch of the list below: `git worktree add --detach /tmp/e2e-check <branch>`, then in that folder `mise run web:install` and `mise run e2e`; it ends with `3 passed` (`feat/object-storage`: 3 passed too, among 768 collected).

## Verification
Result at each branch (commit, then the suite's last line; every run passed at its first attempt, in 96 to 109 seconds):

feat/account-pages d8bb468; feat/rate-limiting 43d2d65; feat/oidc-adapter 728a6be; test/security-suite 6cefb44; test/consumer-project 24beaf1; feat/permission-function 0514c0f; feat/organization-context 8336014; feat/organization-creation 79c1d9e; feat/organization-roles b543702; feat/invitations bcff10a; feat/leave-and-remove b5de0b8; feat/organization-deletion 756dd6b; feat/audit-log 7a17938; feat/activity-page 6117767; feat/items-entity 8f0c895; feat/items-listing c011c56; feat/idempotency-keys edd8744; feat/seed-command 65b3227; feat/storage-interface 2edb421; feat/object-storage 2e93385.

Total: 20 of 20 passed, 3 tests each. No code changed, so no other check applies.
