# Data protection for operators

What the Hub's software gives the operator of an instance for an information
security management system such as ISO/IEC 27001, and what the operator adds.

## In the software

| Subject | How | Where |
|---|---|---|
| Sign-in | Google through allauth, or password and a second factor for staff | `config/settings/settings_auth.py`, `docs/security/staff-two-factor.md` |
| Programs | API keys and short-lived tokens in the `Authorization` header | `apps/infra/accounts_app/` |
| No shipped credentials | Production refuses to start with a missing or placeholder password | `config/settings/settings_prod.py` |
| Files of one user | Every path is checked to stay inside the user's own project; a refused path looks like a missing one | `apps/infra/project_app/services/filesystem/permissions.py` |
| Projects | Opened only for the owner, members and invited guests, or when public | `apps/infra/project_app/` |
| Users' programs | Run in Apptainer containers under SLURM, not in the web server | `docs/TERMINAL_SLURM_SECURITY.md` |
| Health | A health check per service, and a restart when it fails | Compose files |
| Dependencies | An image is refused when a package is older than declared | `docs/deployment/production-image-dependency-gate.md` |
| Logs | Rotated files for the web server, workers and errors | `config/settings/settings_logging.py` |

All data stay on the host's own volumes and folders. `docs/deployment/self-host.md`
lists them, with a checklist for confidential projects.

## What the operator adds

| Subject | Start here |
|---|---|
| A schedule for backups, a copy on another host, and a rehearsed restore | `docs/runbooks/backup-restore.md` |
| Encrypted disks for confidential projects | `docs/deployment/self-host.md` |
| A decision on AI providers: chat and writing help send content to the one you configure | `docs/deployment/self-host.md` |
| A second host, when one machine is not enough | not part of this repository |
| A record of changes, restores and incidents | your own management system |

Do not call a backup "automatic" before your schedule runs and one restore has
been rehearsed and written down.
