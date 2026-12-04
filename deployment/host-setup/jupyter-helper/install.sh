#!/bin/bash
# Install or upgrade scitex-jupyter-helper on a SLURM host (run as root).
# Only after design review; record each install as an ISMS change-log row
# (helper commit, config sha256, SIF sha256).
#
#   sudo ./install.sh <config.toml> <jupyter-X.Y.Z.sif>
#
# Idempotent. It does not create accounts, groups or project labels: the
# helper does that itself, per request, with its own checks.
set -euo pipefail

LIBEXEC=/usr/local/libexec/scitex-jupyter-helper
ETC=/etc/scitex-jupyter-helper
VARLIB=/var/lib/scitex-jupyter

usage() { echo "usage: sudo $0 <config.toml> <jupyter-X.Y.Z.sif>" >&2; exit 2; }

main() {
    [ $# -eq 2 ] || usage
    [ "$(id -u)" = 0 ] || { echo "must run as root" >&2; exit 1; }
    local config=$1 sif=$2 here
    here=$(cd "$(dirname "$0")" && pwd)
    [ -f "$config" ] && [ -f "$sif" ] || usage

    install -d -o root -g root -m 0755 "$LIBEXEC" "$LIBEXEC/scitex_jupyter_helper"
    install -o root -g root -m 0644 "$here"/scitex_jupyter_helper/*.py "$LIBEXEC/scitex_jupyter_helper/"
    install -o root -g root -m 0755 "$here/scitex-jupyter-helper" "$LIBEXEC/scitex-jupyter-helper"
    install -d -o root -g root -m 0755 "$ETC" "$VARLIB" "$VARLIB/sif"
    install -d -o root -g root -m 0711 "$VARLIB/sessions"
    install -o root -g root -m 0644 "$config" "$ETC/config.toml"
    install -o root -g root -m 0644 "$sif" "$VARLIB/sif/$(basename "$sif")"
    install -o root -g root -m 0644 "$here"/systemd/*.service "$here"/systemd/*.timer /etc/systemd/system/

    /usr/bin/python3 -I "$LIBEXEC/scitex-jupyter-helper" check-config
    systemctl daemon-reload
    systemctl enable scitex-jupyter-helper.service scitex-jupyter-helper-sweep.timer
    systemctl restart scitex-jupyter-helper.service
    systemctl start scitex-jupyter-helper-sweep.timer
    systemctl --no-pager --lines=5 status scitex-jupyter-helper.service

    echo "config sha256: $(sha256sum "$ETC/config.toml" | cut -d' ' -f1)"
    echo "sif sha256:    $(sha256sum "$VARLIB/sif/$(basename "$sif")" | cut -d' ' -f1)"
}

main "$@"
