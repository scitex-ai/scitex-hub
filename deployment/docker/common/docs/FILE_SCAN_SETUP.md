# Virus scan of project files (off until you turn it on)

A task looks for new and changed project files every ten minutes and sends them
to our own ClamAV server, the `clamav` service of the compose files. A file with
a finding opens only for the project's members on the pages of SciTeX, and the
owner gets one mail. No file leaves the machine.

## Turn it on

1. Set in the env file (`.env.dev`, `.env.prod`):

   ```bash
   COMPOSE_PROFILES=clamav            # with others: clew-store,clamav
   SCITEX_HUB_FILE_SCAN_ENABLED=true
   SCITEX_SECURITY_CLAMD=clamav:3310
   ```

2. Start ClamAV, and wait until it is `healthy` (it loads its signatures first;
   about half a minute, longer on a slow disk):

   ```bash
   # development, in deployment/docker/docker_dev
   docker compose up -d clamav && docker compose ps clamav
   # production
   scripts/deploy/compose.sh prod up -d clamav
   scripts/deploy/compose.sh prod ps clamav
   ```

3. Start the Hub's own containers again, so that they read the env file:
   `up -d --no-deps django celery_worker celery_beat`.

## Check that it works

Make the harmless EICAR test file in a private project of your own. This puts it
together, so that no scanner stops at the command:

```bash
printf '%s%s' 'X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR' '-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*' > eicar.txt
```

After the next run (ten minutes; the first runs after turning it on may take
longer to reach your project) the project page names `eicar.txt`, and you get a
mail. Delete the file; the run after that forgets it.

To see what a run does, start one by hand in the `celery_worker` container:

```bash
python manage.py shell -c "from apps.infra.project_app.services.file_scan import sweep; print(sweep())"
```

`'state': 'ok'` with `scanned` above 0 is right. `no server`: step 1 did not
reach the container. `scanner down`: ClamAV is not healthy yet. `already
running`: the task is at it.

## Turn it off

1. Set `SCITEX_HUB_FILE_SCAN_ENABLED=false` and take `clamav` out of
   `COMPOSE_PROFILES`.
2. Start the Hub's own containers again (step 3 above).
3. Stop ClamAV. Compose leaves it running otherwise:
   `docker compose --profile clamav rm -sf clamav`, on production
   `scripts/deploy/compose.sh prod --profile clamav rm -sf clamav`.

Findings stay: files that are held back open again for others only when a scan
finds them clean, or when the finding is deleted in the Hub's admin.

## What is covered

- Every regular file in the folder of a project on the Hub, however it came
  there (upload, terminal, Git, compute job): when it is new, when it changed, and
  once in 30 days with the newest signatures. Each project has its own day for
  that (`SCITEX_HUB_FILE_SCAN_AGAIN_DAYS`; 0 = only new and changed files).

What is not:

- Files over `SCITEX_HUB_FILE_SCAN_MAX_MB` (100). The project page tells the
  members how many there are. ClamAV takes the same limit from the same variable;
  keep it at 400 or below, ClamAV's limit for all that it unpacks from one file.
  What an archive holds beyond that, or beyond two minutes of work, is not read.
- The Git server. A file that was pushed to a public project can still be opened
  there, also in older commits. The mail tells the owner so, and what to do. The
  Git history (`.git`) and files that are only on the Git server are not scanned.
- Uploads in the chat, account pictures and other storage outside project folders.
- Projects whose files are on another machine.

## What it costs

- Memory: about 1 GB, at most 2 GB (the container's limit). One processor at most.
- One run every ten minutes: at most `SCITEX_HUB_FILE_SCAN_RUN_SECONDS` (60) and
  `SCITEX_HUB_FILE_SCAN_RUN_MB` (1024). The first pass over all projects takes as
  many runs as it needs.
- Network: freshclam, in the same container, looks for new signatures once a day.
  It asks the name service for `current.cvd.clamav.net` and fetches from
  `https://database.clamav.net`. Without them ClamAV goes on with the signatures
  it has. While new ones are loaded, scans wait.

ClamAV asks nobody who they are. It has no published port, and must not get one.
