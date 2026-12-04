#!/bin/bash
# Build the JupyterLab SIF and print its sha256 (goes into the helper config's
# sif_sha256 and into the ISMS row of the install).
#
#   ./build.sh <version> [outdir]
#
# requirements.lock is generated with hashes from requirements.in:
#   uv pip compile requirements.in --python-version 3.12 \
#     --python-platform x86_64-manylinux_2_28 --generate-hashes -o requirements.lock
set -euo pipefail

usage() { echo "usage: $0 <version> [outdir]" >&2; exit 2; }

main() {
    [ $# -ge 1 ] || usage
    local version=$1 outdir=${2:-.}
    [[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || usage
    local here
    here=$(cd "$(dirname "$0")" && pwd)
    local out
    out="$(cd "$outdir" && pwd)/jupyter-$version.sif"
    (cd "$here" && apptainer build --force "$out" jupyter.def)
    apptainer test "$out"
    sha256sum "$out"
}

main "$@"
