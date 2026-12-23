#!/usr/bin/env bash
# Starts Gitea, with the check of pushes for keys on or off.
#
# The compose files run this as the container's command. The switch is
# SCITEX_HUB_PUSH_CHECK_ENABLED (off unless "true"); what is checked, and how:
# hooks/pre-receive.
#
# Not a GITEA__... variable: Gitea copies those into its app.ini, where they
# stay after the variable is gone, so the check could not be switched off. And
# the Git server that SSH starts has no container environment, so the hook reads
# its values from a file that only Gitea's user may open.

set -eu

hooks=/etc/scitex-git-hooks
home=/data/gitea/home # HOME of every git that Gitea runs
conf=/data/gitea/push-check.conf

git_config() { su-exec git env HOME="$home" git config --global "$@"; }

mkdir -p "$home"
chown git:git "$home"

enabled="${SCITEX_HUB_PUSH_CHECK_ENABLED:-false}"
case "${enabled,,}" in
1 | true | yes | on)
    if [ -z "${SCITEX_HUB_GITEA_WEBHOOK_SECRET:-}" ]; then
        echo "Gitea not started: SCITEX_HUB_PUSH_CHECK_ENABLED is on, but" \
            "SCITEX_HUB_GITEA_WEBHOOK_SECRET is empty, so no push could be checked." >&2
        exit 1
    fi
    (
        umask 077
        printf 'hub_url=%q\ngitea_url=%q\nsecret=%q\n' \
            "${SCITEX_HUB_PUSH_CHECK_URL:-http://django:8000}" \
            "http://127.0.0.1:${GITEA__server__HTTP_PORT:-3000}" \
            "$SCITEX_HUB_GITEA_WEBHOOK_SECRET" >"$conf.new"
    )
    chown git:git "$conf.new"
    mv "$conf.new" "$conf"
    git_config core.hooksPath "$hooks"
    echo "Pushes are checked for keys."
    ;;
*)
    if [ "$(git_config --get core.hooksPath || true)" = "$hooks" ]; then
        git_config --unset core.hooksPath
    fi
    rm -f "$conf"
    echo "Pushes are not checked for keys (SCITEX_HUB_PUSH_CHECK_ENABLED)."
    ;;
esac

exec /usr/bin/s6-svscan /etc/s6
