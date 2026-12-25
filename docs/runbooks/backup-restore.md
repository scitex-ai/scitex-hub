# Backup and restore

For the operator of a Hub instance. The repository has the commands. When they
run, how long copies are kept and where the second copy lies are your decisions:
schedule them on your host (cron or a systemd timer) and rehearse a restore.

Two scripts help. Neither schedules itself:

- `scripts/deployment/backup_database.sh`: a dump of the database.
- `scripts/deployment/backup_workspaces.sh`: snapshots of the users' files with
  `rsync`. `deployment/docker/common/cron/workspace-backups` is a template for
  cron.

## 1. What must be kept

| # | What | Where |
|---|---|---|
| 1 | Database of the Hub: accounts, projects, schedules | volume `postgres_data` |
| 2 | Git repositories | volume `gitea_data`; Gitea keeps its own data in the same database |
| 3 | Files of the users | the host folder `SCITEX_SLURM_USER_DATA_ROOT` (default `/opt/scitex/data/users`), `/app/data/users` in the containers |
| 4 | Uploads | volume `media_volume` |
| 5 | Settings file and secrets | `deployment/docker/envs/`, kept apart from the data |

Can be rebuilt: `static_volume`, `scitex_config_volume`, `apps_volume`. Redis
holds sessions and caches; its log protects against a crash and is no backup.

## 2. Backup

On the host, in `deployment/docker/docker_prod/`, with a folder `/backup` that
only the operator can read:

```bash
COMPOSE="docker compose --env-file $(realpath ../envs/.env.prod)"

# 2a. Database. Names and user come from the settings file.
$COMPOSE exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' \
  | gzip > "/backup/hub-db-$(date +%F).sql.gz"

# 2b. Volumes. Stop what writes first. Never copy the files of a running database.
$COMPOSE stop django gitea
docker run --rm \
  -v <project>_gitea_data:/src/gitea:ro \
  -v <project>_media_volume:/src/media:ro \
  -v /backup:/dst alpine \
  tar -czf "/dst/hub-volumes-$(date +%F).tar.gz" -C /src .
$COMPOSE start django gitea

# 2c. Files of the users.
rsync -a "${SCITEX_SLURM_USER_DATA_ROOT:-/opt/scitex/data/users}/" \
  "/backup/hub-users-$(date +%F)/"
```

`docker volume ls` shows the name to write for `<project>`.

Check every copy: `gzip -t` for the dump, `tar -tzf` for the archive, and note
size and SHA-256. Bring one copy to another host. A copy that was never checked
is no backup.

## 3. Restore

Keep a copy of the present state first: this replaces it.

```bash
# 3a. Database, into an EMPTY one and before Django starts.
$COMPOSE stop django celery_worker celery_beat gitea
gunzip -c /backup/hub-db-YYYY-MM-DD.sql.gz \
  | $COMPOSE exec -T postgres sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB"'

# 3b. Volumes.
docker run --rm \
  -v <project>_gitea_data:/dst/gitea \
  -v <project>_media_volume:/dst/media \
  -v /backup:/src:ro alpine \
  sh -c 'tar -xzf /src/hub-volumes-YYYY-MM-DD.tar.gz -C /dst'

# 3c. Files of the users, then start again.
rsync -a /backup/hub-users-YYYY-MM-DD/ \
  "${SCITEX_SLURM_USER_DATA_ROOT:-/opt/scitex/data/users}/"
$COMPOSE start django celery_worker celery_beat gitea
```

Rehearse this on a staging instance
(`docs/runbooks/local-staging-orochi-cloud.md`), never on production.

## 4. When a restore is done

1. Which copy was restored (date and SHA-256), and why that one.
2. The health check answers, somebody can sign in, and a project page opens.
3. Gitea answers and one repository can be cloned.
4. One file of a user can be opened in the Hub.

Write these down with the date. For less than a day of possible loss, archive
the database's write-ahead log as well (PostgreSQL's `archive_command`).
