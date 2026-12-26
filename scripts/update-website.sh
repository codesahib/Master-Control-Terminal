#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Skip overlapping scheduled runs.
exec 9>"$(git rev-parse --git-path website-sync.lock)"
flock -n 9 || exit 0

if [[ ! -e personal-website/.git ]]; then
    git submodule update --init personal-website
fi
if [[ -n $(git -C personal-website status --porcelain) ]]; then
    echo 'Website submodule has local changes. Save them before updating.' >&2
    exit 1
fi

git -C personal-website fetch origin master
WEBSITE_REVISION=$(git -C personal-website rev-parse origin/master)
export WEBSITE_REVISION
git -C personal-website checkout --detach "$WEBSITE_REVISION"

compose=(docker compose -f docker-compose.hosted.yml)
container=$("${compose[@]}" ps --status running -q gateway)
if [[ -n "$container" ]]; then
    deployed=$(docker inspect --format '{{index .Config.Labels "com.codesahib.website-revision"}}' "$container")
    if [[ "$deployed" == "$WEBSITE_REVISION" ]]; then
        echo "Website already deployed at $WEBSITE_REVISION."
        exit 0
    fi
fi

"${compose[@]}" build gateway
"${compose[@]}" up -d --no-build gateway
