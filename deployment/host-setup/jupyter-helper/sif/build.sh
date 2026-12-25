#!/bin/bash
# Build the JupyterLab SIF and print its sha256 (goes into the helper config's
# sif_sha256 and into the ISMS row of the install).
#
#   ./build.sh <version> [outdir]
#
# The build never uses the host's /tmp: APPTAINER_TMPDIR and APPTAINER_CACHEDIR
# point at a fresh private scratch dir (mode 0700) under the output dir, and
# the definition must pass deflint.py first (no %setup, no rm of paths outside
# the image). Incident 2026-12-04 (ISMS 0.3.16): a `rm -rf /tmp/*` in %post
# deleted the builder's host /tmp files.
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
    local here out scratch
    here=$(cd "$(dirname "$0")" && pwd)
    outdir=$(cd "$outdir" && pwd)
    out="$outdir/jupyter-$version.sif"

    python3 -I "$here/deflint.py" "$here/jupyter.def"

    scratch=$(mktemp -d "$outdir/.sif-build-scratch.XXXXXX")
    chmod 0700 "$scratch"
    mkdir -m 0700 "$scratch/tmp" "$scratch/cache"
    export APPTAINER_TMPDIR="$scratch/tmp" APPTAINER_CACHEDIR="$scratch/cache"
    export SINGULARITY_TMPDIR="$APPTAINER_TMPDIR" SINGULARITY_CACHEDIR="$APPTAINER_CACHEDIR"
    # Builds also export TMPDIR into %post; keep that private too.
    export TMPDIR="$APPTAINER_TMPDIR"

    (cd "$here" && apptainer build --force "$out" jupyter.def)
    apptainer test "$out"
    sha256sum "$out"
    echo "scratch kept for inspection: $scratch (delete it yourself when done)"
}

main "$@"
