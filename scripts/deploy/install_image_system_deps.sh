#!/bin/sh
# Check the Hub's mapped APT package floor, then optionally install via Dev.
set -efu

mode=$1
baseline=$2
case "$mode" in
    check|install) ;;
    *)
        printf 'Invalid Hub system dependency mode "%s". Use check or install.\n' "$mode" >&2
        exit 2
        ;;
esac

scitex-dev ecosystem system-deps validate-superset --baseline "$baseline" || {
    printf 'Hub image system dependency validation failed. See the missing packages above.\n' >&2
    exit 1
}

if [ "$mode" = install ]; then
    DEBIAN_FRONTEND=noninteractive scitex-dev ecosystem system-deps install --yes
    packages=$(scitex-dev ecosystem system-deps list)
    missing=0
    for package in $packages; do
        if status=$(dpkg-query --show --showformat='${db:Status-Status}' "$package" 2>/dev/null) && \
            [ "$status" = installed ]; then
            continue
        fi
        printf 'Missing installed APT package: %s\n' "$package" >&2
        missing=1
    done
    exit "$missing"
fi
