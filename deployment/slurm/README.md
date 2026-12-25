<!-- ---
!-- Timestamp: 2025-11-27 05:19:51
!-- Author: ywatanabe
!-- File: deployment/slurm/README.md
!-- --- -->

# SLURM

Host runs SLURM. Docker connects to it.

A cluster of several machines with accounting is described in
[`cluster/`](cluster/README.md). This page covers one host that does everything.

## Install (once)

```bash
sudo ./install-host.sh
make env=dev rebuild
```

## Fix Problems

```bash
sudo ./fix.sh
```

## Check Status

```bash
make env=dev status
```

# Fix host config

``` bash
sed -i 's/SlurmctldHost=<your host>/SlurmctldHost=host.docker.internal/' slurm-docker-prod.conf
```



# Restart SLURM
``` bash
sudo systemctl restart slurmctld slurmd
sleep 2
sudo scontrol update nodename=<your host> state=idle
```

<!-- EOF -->
