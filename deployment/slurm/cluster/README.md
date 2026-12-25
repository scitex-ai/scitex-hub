# SLURM cluster: runbook

For Slurm 23.11 on Ubuntu 24.04. **Names and addresses here are examples**
(`node01` to `node04`, `192.0.2.x`). Keep your own `slurm.conf` and `gres.conf`
outside this repository; `etc/*.example` show what the Hub needs in them.
`etc/slurmdbd.conf.template` holds no password.

    # on the controller, from the folder with YOUR files
    sudo install -m 0644 slurm.conf cgroup.conf gres.conf /etc/slurm/
    sudo scontrol reconfigure                    # pushes to every configless worker
    # every node (controller: all five units; worker: munge + slurmd)
    sudo deployment/host-setup/systemd/install-slurm-resilience.sh
    # accounting host only: the loud health check + 10-minute timer
    sudo deployment/host-setup/systemd/install-slurm-accounting-check.sh

Never install the example files on a running cluster.

| node | role | NodeAddr |
|---|---|---|
| node01 | slurmctld + login + slurmd (last choice for jobs, part of it reserved for logins) | 192.0.2.11 |
| node02 | slurmd | 192.0.2.12 |
| node03 | slurmd, GPU | 192.0.2.13 |
| node04 | slurmd, GPU | 192.0.2.14 |

## What the resilience drop-ins are for

The stock units have no `Restart=`. When a machine starts before its network or
name resolution is ready, slurmctld and slurmdbd fail once and stay down, and no
job is accounted. The `*-resilience.conf` drop-ins restart them, order them after
the network, and create missing folders. `scitex-slurm-accounting-check.timer`
fails loudly when jobs would not be recorded.

## Files
- `/etc/slurm/{slurm,gres,cgroup}.conf` on the controller ONLY. Workers are configless: `/etc/default/slurmd` has
  `SLURMD_OPTIONS="--conf-server 192.0.2.11:6817"`; their cached copy is `/run/slurm/conf/`.
- The munge key is the same on every node, readable by munge only.
- Logs: `/var/log/slurm/`; finished jobs in `jobcomp.log` on the controller.
- Accounting: slurmdbd (port 6819) and MariaDB on the controller, the database on 127.0.0.1 only.
  `/etc/slurm/slurmdbd.conf` holds the database password: 0600 slurm:slurm, never print it.
  Each user is added once: `sudo sacctmgr -i add user <u> DefaultAccount=<account>`.
- The users `slurm` and `munge` need the same ids on every node. Create them before installing the packages.

## Health
    sinfo -N -o '%N %t %c %m %w %G %E'
    scontrol show node node02
    srun -N4 hostname
    munge -n | ssh node02 unmunge                # key check
    scitex-check-slurm-accounting                # exit 1 + daemon.crit log when jobs would not be metered
    systemctl status scitex-slurm-accounting-check.timer

## Billing / metering
    # per-user CPU / GPU / mem allocation (billable) for jobs on every node
    sacct -a -X -S 2026-09-01 -o JobID,User,NodeList,AllocTRES%50,Elapsed,State --parsable2
    # measured usage per step
    sacct -a -S 2026-09-01 -o JobID,User,TRESUsageInTot%60 --parsable2
    # per-project attribution: the Hub tags jobs --comment=project:<id> --wckey=p<id>
    sacct -a -X -P -S 2026-11-01 -o JobID,User,Account,WCKey,Comment,Elapsed,TotalCPU,AllocTRES
    sreport -t hours cluster UserUtilizationByAccount start=2026-09-01
Billable = sum over jobs of AllocTRES x Elapsed (cpu-seconds, gpu-seconds, GB-seconds).

## Restart
    # controller; running jobs survive
    sudo systemctl restart slurmctld
    # after editing slurm.conf / gres.conf / cgroup.conf: push to all slurmds (configless)
    sudo scontrol reconfigure
    # a worker
    ssh node02 sudo systemctl restart slurmd
    # node-list or port changes need slurmctld restart AND every slurmd restarted

## Drain / resume
    sudo scontrol update NodeName=node03 State=DRAIN Reason='maintenance <who> <why>'
    squeue -w node03                       # wait until empty (DRAINED)
    sudo scontrol update NodeName=node03 State=RESUME

## Add a node
1. Create the users `munge` and `slurm` with the ids they have on the other nodes.
2. `sudo apt-get install -y munge slurmd slurm-client` (same series as the controller).
3. Copy the munge key from the controller through a private channel without printing it, owner munge, mode 0400.
   Then `sudo systemctl restart munge`.
4. `echo 'SLURMD_OPTIONS="--conf-server 192.0.2.11:6817"' | sudo tee /etc/default/slurmd`
5. Run `slurmd -C` on the new node; add a `NodeName=... NodeAddr=<address> ...` line (RealMemory ~2% below the
   reported value; `Gres=gpu:<type>:N` + a gres.conf line if it has GPUs) and add it to the partition `Nodes=`.
6. On the controller: `sudo systemctl restart slurmctld`; then restart slurmd on EVERY node; then
   `sudo systemctl enable --now slurmd` on the new one.
7. User accounts (same uid/gid as on the login node) must exist on the new node before user jobs can run there.
   Before that, make sure that an ordinary account there cannot read shared storage that is not its own.

## Notes / gotchas
- Without slurmdbd, the main scheduler held new batch jobs as PENDING(InvalidAccount) until backfill ran (~30 s). With slurmdbd, jobs start within 2-4 s.
- A worker that hosts Hub containers MUST have `/etc/slurm/slurm.conf` as a regular FILE: the Hub
  compose files bind-mount it, and when the host path is missing Docker creates an EMPTY DIRECTORY there
  that breaks every host SLURM client, or a recreate of the container fails outright. Before touching any
  host path, list every container that binds it: `docker ps -aq | xargs docker inspect -f '{{.Name}} {{.Mounts}}'`.
  The file must never go stale either (host clients read it before the configless cache), so it is kept equal to
  `/run/slurm/conf/` by the mirror, which rewrites the files in place on every cache refresh:

      sudo install -m 0644 deployment/host-setup/systemd/scitex-slurm-conf-mirror.{path,service} /etc/systemd/system/
      sudo systemctl daemon-reload && sudo systemctl enable --now scitex-slurm-conf-mirror.path
      sudo systemctl start scitex-slurm-conf-mirror.service

  and then RECREATE the container (`docker compose up -d --force-recreate <service>`): a container created over
  the directory cannot restart onto a file.
- Jobs shorter than `JobAcctGatherFrequency` (30 s) can under-report MaxRSS (sampled at the end only);
  AllocTRES x Elapsed (the billable quantity) is exact.
- Ubuntu's 23.11 build ships no gpu_nvml plugin, so GPUs are static in gres.conf (File=/dev/nvidia0).
- `LaunchParameters=disable_send_gids`: the NODE that runs a job resolves its user and groups, not the controller.
  The Hub's isolation helper creates the per-user compute accounts and project groups only on the node it pins jobs
  to. With the 23.11 default, slurmctld looks them up itself, fails (`slurm_cred_create: fetch_identity() failed`)
  and requeues every isolated job forever. So a user can only run on nodes where their account exists.
