#!/usr/bin/env bash
# Decide whether a pull request touches CHANGE_PATHS; writes relevant=true|false.
# Required checks must report on every PR, so their workflows have no `paths`
# filter on pull_request: the job starts, runs this first and skips its work
# when nothing relevant changed. CHANGE_PATHS holds one git glob per line, with
# the same syntax as a workflow `paths` filter; a change to this script counts too.
# Pull requests are checked out at their merge commit with fetch-depth: 2, so
# HEAD^1..HEAD is the PR diff. Anything else runs the job in full (fail closed).
set -euo pipefail

pathspecs=(":(glob)scripts/ci-changes.sh")
while IFS= read -r glob; do
    if [[ -n ${glob} ]]; then
        pathspecs+=(":(glob)${glob}")
    fi
done <<<"${CHANGE_PATHS:-}"
if [[ ${#pathspecs[@]} -eq 1 ]]; then
    echo "::error::CHANGE_PATHS is empty; list the paths this job depends on." >&2
    exit 2
fi

relevant=true
if [[ ${GITHUB_EVENT_NAME:-} == "pull_request" ]] && git rev-parse --verify --quiet HEAD^2 >/dev/null; then
    # Exit status 1 means a listed path changed; an error (>1) keeps relevant=true.
    status=0
    git diff --quiet --no-renames HEAD^1 HEAD -- "${pathspecs[@]}" || status=$?
    if [[ ${status} -eq 0 ]]; then
        relevant=false
    fi
fi
echo "relevant=${relevant}"
if [[ -n ${GITHUB_OUTPUT:-} ]]; then
    echo "relevant=${relevant}" >>"${GITHUB_OUTPUT}"
fi
