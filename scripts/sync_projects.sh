#!/usr/bin/env bash
# Run from a trusted copy of scripts/, with a separate non-interactive checkout.
set -euo pipefail
export GIT_LFS_SKIP_SMUDGE=1 GIT_TERMINAL_PROMPT=0
scripts=$(cd "$(dirname "$0")" && pwd)
state=${1:?supply a dedicated state directory}
mkdir -p "$state"
cd "$state"
state=$PWD
exec 9>sync.lock
flock -n 9 || exit 0
repo=https://github.com/lean-cn-law/cn-law-files.git
head=$(git ls-remote --exit-code "$repo" refs/heads/main | cut -f1)
if [[ -f synced && $(cat synced) == "$head" ]]; then
    python3 -I -c 'import sys; sys.path.insert(0,sys.argv.pop(1)); import board; board.main()' "$scripts" sync --pulls --if-changed "$state/prs.sha256"
    exit 0
fi
if [[ ! -d data/.git ]]; then git init -q data; fi
git -C data fetch -q --depth=1 --no-tags "$repo" refs/heads/main
test "$(git -C data rev-parse FETCH_HEAD)" = "$head"
git -C data checkout --quiet --detach "$head"
(
    cd data
    test -z "$(git status --porcelain)"
    # Only import trusted installed scripts, never code from the downloaded tree.
    python3 -I -c 'import sys; sys.path.insert(0,sys.argv.pop(1)); import board; board.main()' "$scripts" sync --all --pulls-state "$state/prs.sha256"
)
echo "$head" >synced.tmp
mv synced.tmp synced
