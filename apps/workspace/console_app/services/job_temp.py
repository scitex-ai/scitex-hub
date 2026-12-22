"""A Workspace job's temporary space and compiled-Python cache, on disk.

Apptainer gives an instance one session tmpfs for ``/`` (its writable layer),
``/tmp`` and ``/var/tmp`` together: 64 MB (the host's ``sessiondir max
size``). The image has few compiled ``.pyc`` files, so on dev (2026-12-22)
ONE tool call filled it with them and later ones failed with ``[Errno 28] No
space left on device``. Both now go to disk:

**One private directory per job** (:func:`compute_user.job_scratch_dir`,
node-local, under ``SCITEX_HUB_COMPUTE_SCRATCH_ROOT``) holds ``scratch``,
``tmp`` and ``var_tmp``, bound at ``/scratch``, ``/tmp`` and ``/var/tmp``. It
is not in the user's home because the home is shared storage: temporary files
would cross the network, and stay in the user's storage if the node died. The
job script makes it as the job's own uid, never the root broker: ``mkdir``
without ``-p`` fails on anything already at that name (a planted symlink
included), mode 0700 keeps every other account out, and removal has only that
uid's rights. The script removes it when it ends or is cancelled; what a
killed job or a crashed node left, the user's next job on that node removes.

**One bytecode cache per image** in the user's home
(``~/.cache/scitex/pycache/<image id>``), so it outlives the job. Python in
the container is given the constant :data:`PYCACHE_PREFIX`, a symlink in
``/scratch`` to that folder as the CONTAINER sees it. It is not a bind: the
user owns every folder of the source path, and a bind through a symlink they
planted would show them the host's files. The image id is read on the node
when the job starts, so a moved ``current-sandbox`` cannot mix two images.

**matplotlib's font list** (``~/.cache/matplotlib/fontlist-*.json``) is dropped
when the image changes: matplotlib never checks it again, so the list of an
image without Japanese fonts kept hiding those of the next one.
"""

from __future__ import annotations

import shlex
from pathlib import Path

SCRATCH_CONTAINER_PATH = "/scratch"
#: ``PYTHONPYCACHEPREFIX`` of every Python in a Workspace. In a job without
#: the symlink Python makes it a plain folder on the job's disk.
PYCACHE_PREFIX = f"{SCRATCH_CONTAINER_PATH}/.pycache"
PYCACHE_ENV = {"PYTHONPYCACHEPREFIX": PYCACHE_PREFIX}
#: The caches, relative to the home.
PYCACHE_HOME_DIR = ".cache/scitex/pycache"
#: Images whose cache is kept: the running one and the last used before it.
PYCACHE_IMAGES_KEPT = 3
#: Names the image whose fonts matplotlib's list in the home was made from.
FONT_LIST_IMAGE_FILE = ".cache/scitex/matplotlib-fonts-image"
#: Folder in the job's directory -> where the container has it.
JOB_DIRS = {
    "scratch": SCRATCH_CONTAINER_PATH,
    "tmp": "/tmp",
    "var_tmp": "/var/tmp",
}


def pycache_exec_flags() -> list[str]:
    """``apptainer exec`` flags that put compiled Python in the cache (an
    instance's own ``--env`` does not reach a later ``exec instance://``)."""
    return [arg for k, v in PYCACHE_ENV.items() for arg in ("--env", f"{k}={v}")]


def job_dir_mounts(job_dir: Path) -> list[dict]:
    """The binds of *job_dir*'s folders, as ``host_mounts`` entries."""
    return [
        {"host_path": str(job_dir / name), "container_path": target, "mode": "rw"}
        for name, target in JOB_DIRS.items()
    ]


# Runs as the job's uid. The two subshells only remove old files; they run in
# the background so they never delay the start.
_SETUP = r"""
# Temporary space and compiled-Python cache on disk (services/job_temp.py)
remove_tree() {
    rm -rf -- "$1" 2>/dev/null && return 0
    chmod -R u+rwX -- "$1" 2>/dev/null || true
    rm -rf -- "$1" 2>/dev/null || true
}
end_job() {
    trap '' TERM INT
    apptainer instance stop --timeout 5 @INSTANCE@ >/dev/null 2>&1 || true
    remove_tree "$job_dir"
}
job_dir=@JOB_DIR@
mkdir -m 700 -- "$job_dir"
trap end_job EXIT
trap 'exit 143' TERM INT
echo "$HOSTNAME $$" > "$job_dir/owner"
mkdir -m 700 -- "$job_dir/scratch"
mkdir -m 1777 -- "$job_dir/tmp" "$job_dir/var_tmp"

# Directories of this user's jobs that were killed on this node
(
    for old in @JOB_DIR_GLOB@; do
        [ -d "$old" ] && [ ! -L "$old" ] && [ -O "$old" ] || continue
        read -r node pid 2>/dev/null < "$old/owner" || continue
        case "$pid" in ''|*[!0-9]*) continue ;; esac
        [ "$node" = "$HOSTNAME" ] || continue
        kill -0 "$pid" 2>/dev/null || remove_tree "$old"
    done
) >/dev/null 2>&1 &

image=$(readlink -f -- @IMAGE@) || image=@IMAGE@
image=${image##*/}
image=${image%.sif}
image=${image//[!A-Za-z0-9._-]/_}
pycache=@PYCACHE@
if mkdir -p -m 700 -- "$pycache/$image" && touch -- "$pycache/$image"; then
    ln -s -- @PYCACHE_IN_CONTAINER@/"$image" "$job_dir/scratch/.pycache"
fi
# matplotlib's list of fonts is the image's: another image's list hides the
# fonts this one has (Japanese labels became boxes).
if [ "$(cat -- @FONT_MARK@ 2>/dev/null)" != "$image" ]; then
    rm -f -- @MPL_CACHE@/fontlist-*.json 2>/dev/null || true
    printf '%s' "$image" 2>/dev/null > @FONT_MARK@ || true
fi

# Compiled files whose sources went with an earlier job, and old images' caches
(
    [ ! -L "$pycache" ] && [ ! -L "$pycache/$image" ] || exit 0
    cd -- "$pycache" || exit 0
    for gone in tmp var/tmp scratch; do remove_tree "./$image/$gone"; done
    ls -1t | tail -n +@FIRST_DROPPED@ | while IFS= read -r old; do
        case "$old" in ''|.*|"$image") continue ;; esac
        if [ -d "$old" ] && [ ! -L "$old" ]; then remove_tree "./$old"; fi
    done
) >/dev/null 2>&1 &

"""


def with_job_temp(
    script: str,
    job_dir: Path,
    *,
    home: Path,
    username: str,
    container_path: str,
    instance_name: str,
) -> str:
    """*script* (an instance start script) making *job_dir* and the bytecode
    cache in *home* before its instance starts, and removing *job_dir* when
    it ends, on ``scancel`` too."""
    q = shlex.quote
    prefix, _, tag = str(job_dir).rpartition("-")
    values = {
        "@INSTANCE@": q(instance_name),
        "@JOB_DIR@": q(str(job_dir)),
        "@JOB_DIR_GLOB@": q(f"{prefix}-") + "?" * len(tag),
        "@IMAGE@": q(str(container_path)),
        "@PYCACHE@": q(str(Path(home) / PYCACHE_HOME_DIR)),
        "@PYCACHE_IN_CONTAINER@": q(f"/home/{username}/{PYCACHE_HOME_DIR}"),
        "@FIRST_DROPPED@": str(PYCACHE_IMAGES_KEPT + 1),
        "@MPL_CACHE@": q(str(Path(home) / ".cache/matplotlib")),
        "@FONT_MARK@": q(str(Path(home) / FONT_LIST_IMAGE_FILE)),
    }
    setup = _SETUP
    for name, value in values.items():
        setup = setup.replace(name, value)
    return script.replace("set -e\n", "set -e\n" + setup, 1)


# EOF
