#!/bin/bash
# ==============================================================================
# check-deploy-lag.sh - say how far a running Hub is behind a branch
# ==============================================================================
# Usage: check-deploy-lag.sh <base_url> [branch=develop]
#   e.g. check-deploy-lag.sh https://dev.scitex.ai
#
# A server can keep running an old build while the branch moves on; features
# then look missing when they are only not deployed (dev ran a Dec 17 build
# for four days, 2026-12). This asks the server which commit it runs
# (<base_url>/healthz/ -> "commit"), fetches origin/<branch> and prints one
# line: how many commits and merged PRs are not live, and how long the oldest
# of them has waited.
#
# Exit: 0 the server runs the branch head or is ahead of it
#       1 the server is behind the branch
#       2 cannot tell (server down, no commit reported, commit unknown to
#         git, or git fetch failed)
# ==============================================================================

set -u

BASE_URL="${1:-}"
BRANCH="${2:-develop}"
if [ -z "$BASE_URL" ]; then
    echo "Usage: $(basename "$0") <base_url> [branch=develop]" >&2
    exit 2
fi
BASE_URL="${BASE_URL%/}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SCRIPT_DIR/../.." && pwd)"

unknown() {
    echo "$BASE_URL: cannot tell: $*" >&2
    exit 2
}

BODY="$(curl -sS --max-time 10 "$BASE_URL/healthz/" 2>&1)" ||
    unknown "healthz unreachable ($BODY)"
SERVED="$(printf '%s' "$BODY" | sed -n 's/.*"commit": *"\([0-9a-f]*\)".*/\1/p')"
[ -n "$SERVED" ] || unknown "healthz reports no commit: $(printf '%s' "$BODY" | head -c 200)"

git -C "$REPO" fetch -q origin "$BRANCH" || unknown "git fetch origin $BRANCH failed"
HEAD="$(git -C "$REPO" rev-parse --verify -q "origin/$BRANCH^{commit}")" ||
    unknown "origin/$BRANCH not found"
git -C "$REPO" cat-file -e "$SERVED^{commit}" 2>/dev/null ||
    unknown "served commit $SERVED is unknown to git"

short() { git -C "$REPO" rev-parse --short "$1"; }
SERVED_DATE="$(git -C "$REPO" show -s --format=%cI "$SERVED")"
PREFIX="$BASE_URL runs $(short "$SERVED") ($SERVED_DATE); origin/$BRANCH is $(short "$HEAD")"

BEHIND="$(git -C "$REPO" rev-list --count "$SERVED..$HEAD")"
if [ "$BEHIND" -eq 0 ]; then
    AHEAD="$(git -C "$REPO" rev-list --count "$HEAD..$SERVED")"
    if [ "$AHEAD" -eq 0 ]; then
        echo "$PREFIX; up to date"
    else
        echo "$PREFIX; ahead by $AHEAD commits"
    fi
    exit 0
fi

# Merges on the branch's first-parent line are the PRs that are not live.
MERGES="$(git -C "$REPO" rev-list --count --first-parent --merges "$SERVED..$HEAD")"
OLDEST="$(git -C "$REPO" log --first-parent --merges --format=%cI "$SERVED..$HEAD" | tail -n 1)"
if [ -n "$OLDEST" ]; then
    HOURS=$((($(date +%s) - $(date -d "$OLDEST" +%s)) / 3600))
    OLDEST_TEXT="$OLDEST ($HOURS h)"
else
    OLDEST_TEXT="none"
fi
echo "$PREFIX; behind by $BEHIND commits / $MERGES merged PRs; oldest unshipped merge: $OLDEST_TEXT"
exit 1
