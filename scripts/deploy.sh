#!/usr/bin/env bash
# Deploy GLOW on this server: check out a ref, rebuild the production image, restart, wait for /health, smoke test.
#
#   scripts/deploy.sh <ref> <base url>
#   scripts/deploy.sh main https://glow.grosu-development.com
#
# The GitHub "Deploy" workflow runs it over SSH (scripts/deploy_ssh.sh); it runs by hand on the server too, from any
# folder: it deploys the repo it belongs to. docs/deploy.md has the setup. Needs git, docker compose, flock, curl and
# python3 (the smoke test).
#
#  1. one deploy at a time: a lock in .git/ (flock); a second deploy waits for the first (GLOW_DEPLOY_LOCK_WAIT_S, 900)
#  2. note the commit the server runs now
#  3. refuse changes to tracked files (untracked files such as docker-compose.override.yml are fine)
#  4. git fetch, then check out the ref (a branch on origin, a tag or a commit) as a detached HEAD
#  5. build the production image, every time: the code is baked into it, and Docker's layer cache rebuilds only what
#     changed (a code-only change: the COPY layers; requirements.txt: the libraries too)
#  6. up -d: the container is recreated on the new image
#  7. wait for <base url>/health to answer 200 (GLOW_DEPLOY_HEALTH_TIMEOUT_S, 180)
#  8. scripts/smoke_test.sh <base url>
# Any failure after the checkout ends the log with the previous commit and the exact commands to go back to it.
#
# Exit codes: 0 deployed and the smoke test passed; 1 failed after the checkout (the log ends with how to go back);
# 2 wrong arguments; 3 refused before anything changed (another deploy, changes in the tree, fetch, unknown ref).
set -uo pipefail

REF_PATTERN='^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$'   # also in scripts/deploy_ssh.sh: no option, no range, no spaces
LOCK_WAIT_S=${GLOW_DEPLOY_LOCK_WAIT_S:-900}
HEALTH_TIMEOUT_S=${GLOW_DEPLOY_HEALTH_TIMEOUT_S:-180}
REPO="" URL="" PREV="" TARGET="" COMPOSE=()

log() { printf '%s  %s\n' "$(date -u +%H:%M:%S)" "$*"; }
subject() { git log -1 --format='%h %s' "$1" 2>/dev/null; }

# compose_command COMMIT: the production compose command of that commit, as text to paste
compose_command() {
    local files="-f docker-compose.yml -f docker-compose.prod.yml"
    [ -f "$REPO/docker-compose.override.yml" ] && files="$files -f docker-compose.override.yml"
    if git cat-file -e "$1:docker-compose.prod.yml" 2>/dev/null; then
        echo "docker compose $files"
    else
        echo "docker compose"   # a commit before BE-31: the development setup (it reads the override by itself)
    fi
}

# refuse WHY: nothing was changed yet; the server still runs what it ran
refuse() {
    log "REFUSED: $1"
    log "Nothing was changed: the server still runs ${PREV:-what it ran}."
    exit 3
}

# fail STEP WHY: the deploy changed the checkout and failed; say how to go back
fail() {
    echo
    log "DEPLOY FAILED at step '$1': $2"
    log "Checked out now: $(subject "$TARGET"). Before this deploy the server ran: $(subject "$PREV")"
    git cat-file -e "$PREV:docker-compose.prod.yml" 2>/dev/null \
        || echo "The previous commit is older than the production setup: only by hand, its development setup (docs/deploy.md §5)."
    echo "To go back to the previous commit, run on the server:"
    echo
    echo "    cd $REPO && git checkout --detach $PREV && $(compose_command "$PREV") up -d --build"
    echo
    echo "then check it: $REPO/scripts/smoke_test.sh $URL"
    exit 1
}

# container_state: the container's status and its latest log lines, without access lines (their paths can hold crew
# invite codes), so the GitHub log shows why the API does not answer without showing anyone's data
container_state() {
    "${COMPOSE[@]}" ps --all glow 2>&1 | sed 's/^/      /'
    "${COMPOSE[@]}" logs --no-color --tail 200 glow 2>&1 | grep -v ' HTTP/[0-9.]*" ' | tail -n 30 | sed 's/^/      /'
}

main() {
    if [ $# -ne 2 ]; then
        echo "usage: $0 <ref> <base url>   e.g. $0 main https://glow.grosu-development.com" >&2
        return 2
    fi
    local ref=$1
    URL=${2%/}
    if ! [[ $ref =~ $REF_PATTERN ]] || [[ $ref == *..* ]]; then
        echo "refused: '$ref' is not a branch, tag or commit name" >&2
        return 2
    fi
    if ! [[ $URL =~ ^https?://[A-Za-z0-9.:-]+$ ]]; then
        echo "refused: '$URL' is not a base address such as https://glow.grosu-development.com" >&2
        return 2
    fi
    # The folder to deploy: GLOW_DEPLOY_REPO (the installed copy outside the repo, docs/deploy.md §6), else the repo
    # this script is in (run by hand from a checkout).
    REPO=$(cd "${GLOW_DEPLOY_REPO:-$(dirname "${BASH_SOURCE[0]}")/..}" && pwd) || return 2
    cd "$REPO" || return 2
    local git_dir
    git_dir=$(git rev-parse --absolute-git-dir 2>/dev/null) || refuse "$REPO is not a git checkout"

    # 1. one deploy at a time (the workflow's `concurrency` covers GitHub; this covers the server, by hand too)
    exec 9>>"$git_dir/glow-deploy.lock"
    if ! flock -n 9; then
        log "another deploy is running in $REPO: waiting for it to end (at most $LOCK_WAIT_S s)"
        flock -w "$LOCK_WAIT_S" 9 || refuse "another deploy was still running after $LOCK_WAIT_S s"
    fi
    log "GLOW deploy of '$ref' in $REPO, checked at $URL"

    # 2. the commit the server runs now
    PREV=$(git rev-parse --verify HEAD) || refuse "no current commit in $REPO"
    log "current commit: $(subject "$PREV")"

    # 3. no changes to tracked files: a checkout would carry them along or stop half-way
    local changed
    changed=$(git status --porcelain --untracked-files=no)
    if [ -n "$changed" ]; then
        printf '%s\n' "$changed" | sed 's/^/      /'
        refuse "the files above have changes in $REPO: commit them, or undo them with 'git checkout -- <file>'"
    fi

    # 4. fetch, then check out the ref
    log "git fetch"
    git fetch --prune --quiet origin || refuse "git fetch from origin failed"
    local candidate
    for candidate in "refs/remotes/origin/$ref" "refs/tags/$ref" "$ref"; do
        TARGET=$(git rev-parse --verify --quiet "$candidate^{commit}") && break
    done
    [ -n "$TARGET" ] || refuse "'$ref' is not a branch on origin, a tag or a commit"
    # Only reviewed code: a commit merged into main (given as main, a commit or a tag). A key that deploys any branch
    # would be push access plus root on the server (the deploy user is in the docker group).
    git merge-base --is-ancestor "$TARGET" refs/remotes/origin/main \
        || refuse "'$ref' ($TARGET) is not on main: only commits merged into main can be deployed"
    git cat-file -e "$TARGET:docker-compose.prod.yml" 2>/dev/null \
        || refuse "'$ref' is older than the production setup (no docker-compose.prod.yml): go back to it by hand, docs/deploy.md §5"
    log "deploying: $(subject "$TARGET")"
    git checkout --quiet --detach "$TARGET" || fail checkout "git checkout --detach $TARGET failed"

    COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)
    [ -f docker-compose.override.yml ] && COMPOSE+=(-f docker-compose.override.yml)
    log "compose: ${COMPOSE[*]}"
    mkdir -p runs   # mounted into the container: made here, or Docker would make it owned by root

    # 5. build, every time (see the header)
    local started=$SECONDS
    log "building the image"
    "${COMPOSE[@]}" build glow || fail build "docker compose build failed (its output is above)"
    log "image built in $((SECONDS - started)) s"

    # 6. restart on the new image
    "${COMPOSE[@]}" up -d glow || fail up "docker compose up -d failed (its output is above)"

    # 7. wait for /health
    log "waiting for $URL/health (at most $HEALTH_TIMEOUT_S s)"
    local deadline=$((SECONDS + HEALTH_TIMEOUT_S)) code
    while :; do
        code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$URL/health" 2>/dev/null) || true
        [ "$code" = 200 ] && break
        if [ "$SECONDS" -ge "$deadline" ]; then
            container_state
            fail health "no 200 from $URL/health within $HEALTH_TIMEOUT_S s (last answer: ${code:-none})"
        fi
        sleep 2
    done
    log "/health answers 200, $((SECONDS - started)) s after the build started"

    # 8. the smoke test, from the new checkout
    log "smoke test of $URL"
    bash "$REPO/scripts/smoke_test.sh" "$URL" || fail "smoke test" "a step above says FAIL"

    echo
    log "DEPLOYED $(subject "$TARGET") (before: $(subject "$PREV"))"
    log "to go back later: cd $REPO && git checkout --detach $PREV && $(compose_command "$PREV") up -d --build"
}

# On one line, so bash has read all of it before the checkout replaces this file.
main "$@"; exit $?
