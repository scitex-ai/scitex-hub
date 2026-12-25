#!/bin/bash
set -euo pipefail

if [ "${SCITEX_APPS_PYTHON_MODE:-}" != "image-only" ]; then
    echo "ERROR: /image-runtime.sh requires SCITEX_APPS_PYTHON_MODE=image-only" >&2
    exit 2
fi

# JupyterLab helper (docker-compose.jupyter.yml, review N4): the helper socket
# is root:<hub_gid> 0660, so `scitex` joins that group before gosu drops
# privileges (gosu applies the user's groups from /etc/group).
if [ -n "${SCITEX_HUB_JUPYTER_HELPER_GID:-}" ]; then
    case "$SCITEX_HUB_JUPYTER_HELPER_GID" in
        *[!0-9]*) echo "ERROR: SCITEX_HUB_JUPYTER_HELPER_GID must be numeric" >&2; exit 2 ;;
    esac
    getent group "$SCITEX_HUB_JUPYTER_HELPER_GID" >/dev/null \
        || groupadd -g "$SCITEX_HUB_JUPYTER_HELPER_GID" scitex-jupyter-helper
    usermod -aG "$(getent group "$SCITEX_HUB_JUPYTER_HELPER_GID" | cut -d: -f1)" scitex
fi

# The verifier and policy inputs are root-owned under /opt, but dependency
# imports must run with the same privileges as the application process.
gosu scitex python /opt/scitex-image-contract/scripts/deploy/verify_image_dependency_contract.py

# Celery services do not need root-init's web-only UID/volume repairs. Drop
# privileges before the shared application entrypoint and service command.
exec gosu scitex "$@"
