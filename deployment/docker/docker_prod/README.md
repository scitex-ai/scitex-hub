# Production deployment

Follow the [canonical image deployment runbook](../../../src/scitex_hub/_skills/scitex-hub/12_deployment-production.md).
It covers private candidate builds, real resource bounds, immutable image
qualification, staging, backups, targeted app-role deployment and rollback.

## Build prerequisites

The production Dockerfile expects a verified host-provided `yq` binary in its
build context. A fresh worktree does not contain that ignored file. Use the
runbook's **Prepare the production build context** instructions before building.
Building an image and qualifying a running service are separate steps.

## Leaf system dependencies

The production and development application images run Dev's
`system-deps validate-superset` after installing the Python packages. The
[baseline](../leaf-system-deps.apt) covers existing APT packages declared by
the supported Writer release. A missing declaration fails the build and names
the package. Writer's compile toolchain (texlive, texcount, csv2latex,
latexdiff, parallel) is installed by both images from one list,
[writer-compile-tools.apt](../writer-compile-tools.apt), which both
Dockerfiles feed to their main `apt-get install`;
`tests/config/test_image_writer_tools.py` keeps it, the baseline and both
smoke tests in step. Image bootstrap, browser libraries, and other image-owned
packages are installed by their existing Dockerfile layers.

To qualify the aggregate installer in an isolated candidate image, add
`--build-arg SCITEX_HUB_SYSTEM_DEPS_MODE=install` to its build command. This
runs `scitex-dev ecosystem system-deps install --yes` after the coverage
check and verifies that every declared APT package is installed. The default
`check` mode preserves the current APT install set.
Compare the candidate's installed packages and run the image smoke tests
before replacing any explicit package installation.

## Inspect the current stack

From the selected repository root:

```bash
scripts/deploy/compose.sh prod ps
scripts/deploy/compose.sh prod logs --tail=100 django
```

The wrapper selects the canonical Compose files and private environment file.
Keep environment values and service logs private. Use the runbook's checked
procedure for changes to running services.

## Configuration authorities

- [Production Compose](docker-compose.yml) declares the stack.
- [Compose environment resolver](../../../scripts/deploy/compose_env.sh) selects environment files, overlays and image modes.
- [Canonical Compose wrapper](../../../scripts/deploy/compose.sh) applies that resolved configuration and the deployment preflight.

Preserve existing data, configuration, unrelated services and active jobs.
Beta launch remains subject to the operator's explicit approval.
