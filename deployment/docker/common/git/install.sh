#!/bin/sh
# Install the server's git in front of the real one (see ./git).
#   install.sh [bin dir] [exec dir]
# The exec dir is what GIT_EXEC_PATH names: git's own helpers, with `git`
# replaced by the wrapper. Remove both `git` files' directory entries to undo.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
bin=${1:-/usr/local/bin}
exec_dir=${2:-/usr/local/libexec/scitex-git}
core=/usr/lib/git-core

[ -x /usr/bin/git ] && [ -d "$core" ] && [ -x /usr/bin/python3 ] || {
    echo "install.sh: needs /usr/bin/git, $core and /usr/bin/python3" >&2
    exit 1
}
mkdir -p "$bin" "$exec_dir"
for path in "$core"/*; do
    ln -sfn "$path" "$exec_dir/${path##*/}"
done
rm -f "$exec_dir/git"
install -m 755 "$here/git" "$exec_dir/git"
# Last, and in one step: until here every caller still finds the real git.
install -m 755 "$here/git" "$bin/.git.new"
mv -f "$bin/.git.new" "$bin/git"
