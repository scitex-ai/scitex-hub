#!/bin/bash
# ==============================================================================
# check_pgbouncer_config_live.sh - warn when pgbouncer runs an older ini
# ==============================================================================
# Usage: check_pgbouncer_config_live.sh <compose command...>
#   e.g. check_pgbouncer_config_live.sh docker compose --env-file ... -f ...
#
# pgbouncer reads pgbouncer.ini only when it starts, and rebuild.sh's
# 'up -d' leaves the pgbouncer container running, so an ini change is not live
# after a deploy. This prints that, with the only safe way to apply it:
# recreate the container. A reload (SIGHUP / `pgbouncer -R` / admin RELOAD)
# applies part of the file and has broken the pooler before; see the
# RESTART-ONLY notes in deployment/docker/common/pgbouncer/pgbouncer.ini.
#
# It only warns (exit 0). Recreating drops every client connection for a few
# seconds, so when to do it is the operator's call.
# ==============================================================================

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PGB_INI="$SCRIPT_DIR/../../deployment/docker/common/pgbouncer/pgbouncer.ini"

PGB_ID="$("$@" ps -q pgbouncer 2>/dev/null || true)"
[ -n "$PGB_ID" ] && [ -f "$PGB_INI" ] || exit 0

STARTED_AT="$(docker inspect -f '{{.State.StartedAt}}' "$PGB_ID" 2>/dev/null || true)"
STARTED="$(date -d "$STARTED_AT" +%s 2>/dev/null || echo 0)"
if [ "$(stat -c %Y "$PGB_INI")" -gt "$STARTED" ]; then
    echo -e "\033[0;33m   pgbouncer.ini changed after the running pgbouncer started; the change is NOT live.\033[0m"
    echo -e "\033[0;33m   Apply it by recreating (never reload): $* up -d --force-recreate pgbouncer\033[0m"
fi
exit 0
