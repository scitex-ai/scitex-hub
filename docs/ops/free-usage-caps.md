# Free-usage caps

These are the hard caps that keep the
Free plan from being used as unlimited free compute or storage. Every value is
set in **one** place:

- **Per-user quotas**: `config/settings/quotas.py`, read through
  `get_user_quotas(user)`. An admin can override one account in
  `console_app.UserQuota`.
- **Request-rate limits**: `config/settings/quotas.py` `ABUSE_LIMITS`.
- **Plan facts** (free credit, storage shown on pages): `settings.CLOUD_PLAN`
  via `apps/infra/public_app/plan_facts.py`. Storage there is the enforced
  quota and is never restated.
- **/api/v1 tier buckets**: `config/settings/settings_api_tier.py`, because
  scitex-sdk reads them by name.

Every refusal is a `spend_app.services.gate.Refused`. It reaches the user as
JSON `{"error": "quota_exceeded" | <spend code>, "message", "raise_cap_url"}`,
as a Django message, or as the SDK's `host.<code>` problem.

| Cap | Default (env override) | Enforced at |
|---|---|---|
| Free monthly compute credit | $1, the catalog Free row (`SCITEX_HUB_CREDITS_FREE_MONTHLY_GRANT_USD`) | Granted by `spend_app/credits/grants.py`. Hub compute nets it in `usage.py`; both read the same figure through `pricing._apply_plan_facts` |
| Hard stop at 0 credit (free) | balance > 0 required | /api/v1 paid calls: `credits/gate.require_credit`. Hub compute: Free plan spend cap $0 beyond the credit, `gate.require` |
| No negative balance | ledger never below 0 | `credits/ledger.append` refuses; `debit` clamps and logs the shortfall |
| Storage per account | 16 GB (`SCITEX_HUB_QUOTA_STORAGE_TOTAL_GB`) | `gate.check_storage_quota`, via `@storage_write`, hub API `storage_gate`, and `gate.require_new_project` |
| Platform images not counted | `.singularity/cache`, `.apptainer/cache`; symlinks not followed; hard links once | `spend_app/services/storage_scan.py` |
| Single upload | 100 MB (`SCITEX_HUB_QUOTA_STORAGE_FILE_UPLOAD_MB`) | `gate.check_storage_quota` |
| Request body | 20 MiB (Django); nginx 100M, 512M on repo upload | `settings_uploads.py`, nginx |
| Projects per account | 50 (`SCITEX_HUB_QUOTA_MAX_PROJECTS`) | `gate.require_new_project` (web, /api/v1, CLI route) |
| Collaborators per project | 20 (`SCITEX_HUB_QUOTA_MAX_COLLABORATORS_PER_PROJECT`) | `gate.check_collaborator_quota` at invite (members + pending) and at accept |
| API keys per account | 10 live keys (`SCITEX_HUB_QUOTA_MAX_API_KEYS`) | `APIKey.create_key` (all mint sites: web, CLI token, /api/v1 tokens, scholar) |
| Concurrent SLURM jobs | 4 (`SCITEX_HUB_QUOTA_SLURM_MAX_CONCURRENT_JOBS`) | `gate.check_job_quota` |
| Queued + running jobs | 10 (`SCITEX_HUB_QUOTA_SLURM_MAX_QUEUED_JOBS`) | `gate.check_queue_quota` (SLURM batch API and platform JobQueue) |
| CPUs per job | 4 (`SCITEX_HUB_QUOTA_SLURM_MAX_CPUS_PER_JOB`) | `gate.check_job_quota` |
| Memory per job | 8 GB (`SCITEX_HUB_QUOTA_SLURM_MAX_MEMORY_GB_PER_JOB`) | `gate.check_job_quota` |
| Job runtime | 24 h (`SCITEX_HUB_QUOTA_SLURM_MAX_RUNTIME_HOURS`) | `gate.check_job_quota` |
| Partitions | `compute` (`SCITEX_HUB_QUOTA_SLURM_ALLOWED_PARTITIONS`) | `gate.check_job_quota` |
| CPU-hours per month | 500 (`SCITEX_HUB_QUOTA_SLURM_MAX_CPU_HOURS_MONTHLY`) | `gate.check_cpu_hours`: jobs, and every new terminal allocation, Jupyter and compile via `gate.require_compute` |
| CPU-hours per day (UTC) | 24 (`SCITEX_HUB_QUOTA_SLURM_MAX_CPU_HOURS_DAILY`) | `gate.check_cpu_hours` (same paths) |
| Interactive terminal | 2 CPUs, 4 GB, 4 h, one allocation per user (`SCITEX_HUB_SLURM_INTERACTIVE_*`) | sbatch flags from `SLURM_QUOTAS` (`terminal/config.py`) |
| Writer full compile | 900 s, 1 at a time (`SCITEX_HUB_QUOTA_COMPILE_MAX_SECONDS`, `..._MAX_CONCURRENT_COMPILES`) | `compilation._compile_admission` (+ `gate.require_compute`) |
| Jupyter | 1 per project, 2 site-wide, 1 CPU, 2 GB, 60 min (`SCITEX_HUB_JUPYTER_*`) | `jupyter_lab/_isolated.py`; spend + CPU-hours at `ProjectServiceManager.start_service` |
| /api/v1 rate | anonymous 30/min and 1000/day; member 120/min and 10k/day; paid 600/min (`SCITEX_HUB_API_*`) | scitex-sdk `TierRateLimiter` |
| Scholar / me / token-mint rate | anonymous 30, user 100, key 500/2000 per min; search 60, token mint 5 (+5 per username per 15 min), `api_me` 120 (`SCITEX_HUB_RATE_*`) | `scholar_app/middleware/rate_limit.py` `@rate_limit` |
| Failed API keys per IP | 30 per 15 min (`SCITEX_HUB_RATE_FAILED_KEY_*`) | `accounts_app/auth.resolve_api_key` |
| Signup verification resends | 3 per address per hour (`SCITEX_HUB_RATE_SIGNUP_RESENDS`) | `pending_signup.consume_resend_budget` |
| OTP attempts | 5 per code | `auth_app/models.py` |

The monthly limit itself has a switch, `SCITEX_HUB_SPEND_CONTROLS_MODE`: `enforce`
(also when it is not set) refuses and stops; `shadow` computes, alerts and logs
(`spend[shadow]: would refuse ...`) but never refuses. It is read at start, so a
change needs a restart of the web, worker and beat containers, and `shadow` is the
way back. Administrators of the site (`is_staff`, `is_superuser`) and the accounts in
`SCITEX_HUB_SPEND_NEVER_STOPPED_ACCOUNTS` (exact usernames, comma-separated, empty by
default, read at start) are counted and never stopped. The quotas in the table above
are enforced in both modes.
