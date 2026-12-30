#!/bin/sh
# -*- coding: utf-8 -*-
# File: ./deployment/docker/common/postgres/umami-digest-ssh-gate.sh
#
# Forced command for the umami-digest SSH key on the prod database host.
# Install (root, on the host that runs scitex-hub-prod-postgres-1):
#   install -o root -g root -m 0755 umami-digest-ssh-gate.sh /usr/local/bin/umami-digest-gate
# authorized_keys line (one line):
#   restrict,from="<digest host IP>",command="/usr/local/bin/umami-digest-gate" ssh-ed25519 AAAA... umami-digest@<digest host>
#
# What the key can do: send at most 64 KiB of SQL on stdin, which runs as ONE
# server query (psql -c) as role umami_digest in DB umami, read-only, with a
# statement timeout. The role itself has SELECT on website_event and session
# only and no password (local-socket login inside the container only).
# The client's requested command ($SSH_ORIGINAL_COMMAND) is ignored.

set -eu

CONTAINER="${UMAMI_DIGEST_CONTAINER:-scitex-hub-prod-postgres-1}"
MAX_BYTES=65536

sql=$(head -c $((MAX_BYTES + 1)))
if [ "$(printf '%s' "$sql" | wc -c)" -gt "$MAX_BYTES" ]; then
    echo "umami-digest-gate: input over $MAX_BYTES bytes refused" >&2
    exit 2
fi
if [ -z "$(printf '%s' "$sql" | tr -d '[:space:]')" ]; then
    echo "umami-digest-gate: empty input refused" >&2
    exit 2
fi
# psql -c treats a string starting with a backslash as a meta-command (\! runs a
# shell). Refuse any leading backslash, even after whitespace.
case "$(printf '%s' "$sql" | tr -d '[:space:]' | cut -c1)" in
    \\)
        echo "umami-digest-gate: psql meta-commands refused" >&2
        exit 2
        ;;
esac

exec docker exec \
    -e PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=60s" \
    "$CONTAINER" \
    psql -X -q -At -v ON_ERROR_STOP=1 -U umami_digest -d umami -c "$sql"
