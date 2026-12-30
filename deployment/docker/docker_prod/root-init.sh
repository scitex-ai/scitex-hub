#!/bin/bash
# ============================================
# Root-level initialization for production deployment
# MUST run as root before dropping to scitex user
# ============================================
set -e

echo "🔒 Running root-level initialization..."

# ============================================
# Fix SLURM UID/GID to match host
# ============================================
if [ -f "/host/etc/passwd" ]; then
    HOST_SLURM_UID=$(grep "^slurm:" /host/etc/passwd 2>/dev/null | cut -d: -f3 || echo "")
    HOST_SLURM_GID=$(grep "^slurm:" /host/etc/passwd 2>/dev/null | cut -d: -f4 || echo "")

    if [ -n "$HOST_SLURM_UID" ] && [ -n "$HOST_SLURM_GID" ]; then
        CONTAINER_SLURM_UID=$(id -u slurm 2>/dev/null || echo "999")

        if [ "$CONTAINER_SLURM_UID" != "$HOST_SLURM_UID" ]; then
            echo "🔧 Syncing SLURM UID: $CONTAINER_SLURM_UID -> $HOST_SLURM_UID"

            # Kill any slurm processes
            pkill -9 -u slurm 2>/dev/null || true

            # Modify group first, then user
            groupmod -g "$HOST_SLURM_GID" slurm 2>/dev/null || true
            usermod -u "$HOST_SLURM_UID" -g "$HOST_SLURM_GID" slurm 2>/dev/null || true

            # Verify
            NEW_UID=$(id -u slurm 2>/dev/null)
            if [ "$NEW_UID" = "$HOST_SLURM_UID" ]; then
                echo "✅ SLURM UID synced: $NEW_UID:$HOST_SLURM_GID"
            else
                echo "⚠️  WARNING: Failed to sync SLURM UID (got $NEW_UID, expected $HOST_SLURM_UID)"
            fi
        else
            echo "✅ SLURM UID already synced: $HOST_SLURM_UID:$HOST_SLURM_GID"
        fi
    else
        echo "⚠️  WARNING: Could not determine host SLURM UID/GID from /host/etc/passwd"
    fi
else
    echo "⚠️  WARNING: /host/etc/passwd not mounted - cannot sync SLURM UID"
fi

# ============================================
# Add scitex user to munge group for authentication
# ============================================
if [ -f "/host/etc/passwd" ]; then
    HOST_MUNGE_GID=$(grep "^munge:" /host/etc/passwd 2>/dev/null | cut -d: -f4 || echo "")

    if [ -n "$HOST_MUNGE_GID" ]; then
        # Create or modify munge group to match host GID
        if ! getent group "$HOST_MUNGE_GID" >/dev/null 2>&1; then
            groupadd -g "$HOST_MUNGE_GID" munge 2>/dev/null || true
        fi

        # Add scitex user to munge group
        if ! id -nG scitex 2>/dev/null | grep -qw "$HOST_MUNGE_GID"; then
            usermod -a -G "$HOST_MUNGE_GID" scitex 2>/dev/null || true
            echo "✅ Added scitex to munge group (GID: $HOST_MUNGE_GID)"
        else
            echo "✅ scitex already in munge group"
        fi
    fi
fi

# ============================================
# Verify critical directories exist
# ============================================
mkdir -p /app/data/slurm /app/logs /app/run
chown -R scitex:scitex /app/data /app/logs /app/run 2>/dev/null || true
chmod -R 755 /app/data/slurm 2>/dev/null || true

# ============================================
# Fix scitex config directory permissions (for logging)
# ============================================
# Always create .scitex/logs directory (required by scitex package)
mkdir -p /app/.scitex/logs
chown -R scitex:scitex /app/.scitex 2>/dev/null || true
chmod -R 755 /app/.scitex 2>/dev/null || true
echo "✅ .scitex directory permissions fixed"

# ============================================
# Fix user data directory permissions
# ============================================
# Production bind mounts can lose permissions (show as d--------- inside container)
# This fixes permissions on startup to ensure user directories are accessible
if [ -d "/app/data/users" ]; then
    # Check if any user directory has broken permissions
    BROKEN_PERMS=$(find /app/data/users -maxdepth 2 -type d ! -perm -755 2>/dev/null | head -1)
    if [ -n "$BROKEN_PERMS" ]; then
        echo "🔧 Fixing user data directory permissions (bind mount issue)..."
        chmod -R 755 /app/data/users 2>/dev/null || true
        chown -R scitex:scitex /app/data/users 2>/dev/null || true
        echo "✅ User data permissions fixed"
    else
        echo "✅ User data permissions OK"
    fi
fi

# ============================================
# Fix node_modules permissions (built as root in Docker image)
# ============================================
if [ -d "/app/node_modules" ] && [ "$(stat -c '%U' /app/node_modules 2>/dev/null)" = "root" ]; then
    echo "🔧 Fixing node_modules ownership (root -> scitex)..."
    chown -R scitex:scitex /app/node_modules
    # Clean stale npm temp dirs from previous failed installs
    find /app/node_modules -maxdepth 1 -name '.*' -type d ! -name '.bin' ! -name '.' -exec rm -rf {} + 2>/dev/null || true
    echo "✅ node_modules permissions fixed"
fi

# ============================================
# Fix Vite staticfiles permissions
# ============================================
# Clean stale vite output so the scitex user can rebuild fresh.
# The build step in entrypoint will recreate this directory.
if [ -d "/app/staticfiles/vite" ]; then
    rm -rf /app/staticfiles/vite
    echo "✅ Vite staticfiles cleaned (will rebuild)"
else
    echo "✅ Vite staticfiles permissions fixed"
fi

echo "✅ Root initialization complete"
echo ""

# ============================================
# Sync Unix accounts for all Django users
# ============================================
# Creates Linux user accounts (UID=100000+user.pk) and sets data dir ownership.
# Non-fatal: warnings only if DB is not yet available or sync fails.
if command -v python >/dev/null 2>&1 && [ -f "/app/manage.py" ]; then
    echo "🔒 Syncing Unix user accounts..."
    cd /app && python manage.py sync_unix_users 2>&1 || echo "⚠️  WARNING: sync_unix_users failed (non-fatal)"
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

# Now run the regular entrypoint as scitex user
exec gosu scitex "$@"
