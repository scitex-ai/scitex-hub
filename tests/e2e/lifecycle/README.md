# Beta lifecycle walk

One automated, repeatable check that a deployed hub runs the three beta lifecycles end to end:

| Group | Steps |
|---|---|
| User | U01 sign up → U02 verify e-mail → U03 sign in → U04 staff TOTP → U05 first project → U06 upgrade (Stripe TEST Checkout) → U07 cancel → U08 delete account (data gone, credit forfeited per the Terms) |
| Billing | B01 free monthly grant = pricing SSOT → B02 API key + first call → B03 debit per key → B04 402 when credit is used up → B05 429 when the global free budget is reached → B06 credit pack via Stripe TEST Checkout → B07 webhook delivery → B08 renewal (test clock) → B09 cancellation → B10 receipt → B11 unused paid balance report |
| Execution environment (after U05, before billing spends the credit) | E01 start (Workspace page) → E02 run a command in the project terminal → E03 idle pause (waits for the hub's idle stop; budget `LIFECYCLE_IDLE_WAIT`, default 2100 s) → E04 resume → E05 stop → E06 delete: no SLURM job and no record left. E02b (after B02): run a command from a program, `compute.jobs.create` with the API key |

Each step asserts what the user sees and saves a screenshot. A step whose prerequisite failed is recorded
BLOCKED. Results: `RESULTS.md` and `results.json` in the evidence directory. The run uses one throwaway account
`golden-<date>-<n>` and deletes it (the session fixture is the safety net). Stripe: TEST mode only; card details
are typed only on a `cs_test_` Checkout page, with Stripe's public test card.

The suite skips itself unless `SCITEX_E2E_LIFECYCLE_BASE_URL` is set, so CI collection is unaffected.
Environment variables are documented in `conftest.py`; the dev-hub command is in the `lifecycle-e2e` Makefile target.

The optional operator hook (`SCITEX_E2E_LIFECYCLE_MANAGE`) runs short Python inside the hub's Django for what no
outsider can see: the e-mailed sign-up code, the deletion audit, the unused-balance report and cleanup.
