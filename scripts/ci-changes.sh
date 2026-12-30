#!/usr/bin/env bash
# Decide whether a pull request touches CHANGE_PATHS. Writes two outputs:
# - relevant=true|false: whether a required job must do its work. It fails
#   closed: pushes, shallow or non-merge checkouts, git errors and changes to
#   this script give true.
# - changed=true|false: true only when the PR diff is known and matches a
#   CHANGE_PATHS glob. Use it to gate side effects such as preview deploys.
# Required checks must report on every PR, so their workflows have no `paths`
# filter on pull_request: the job starts, runs this first and skips its work
# when relevant is false. CHANGE_PATHS holds one git glob per line, with the
# same syntax as a workflow `paths` filter. Pull requests are checked out at
# their merge commit with fetch-depth: 2, so HEAD^1..HEAD is the PR diff.
set -euo pipefail

pathspecs=()
while IFS= read -r glob; do
    if [[ -n ${glob} ]]; then
        pathspecs+=(":(glob)${glob}")
    fi
done <<<"${CHANGE_PATHS:-}"
if [[ ${#pathspecs[@]} -eq 0 ]]; then
    echo "::error::CHANGE_PATHS is empty; list the paths this job depends on." >&2
    exit 2
fi

# git diff --quiet: 0 = no change, 1 = changed, anything else = unknown.
diff_status() {
    local status=0
    git diff --quiet --no-renames HEAD^1 HEAD -- "$@" || status=$?
    echo "${status}"
}

relevant=true
changed=false
if [[ ${GITHUB_EVENT_NAME:-} == "pull_request" ]] && git rev-parse --verify --quiet HEAD^2 >/dev/null; then
    paths_status=$(diff_status "${pathspecs[@]}")
    self_status=$(diff_status scripts/ci-changes.sh)
    if [[ ${paths_status} -eq 1 ]]; then
        changed=true
    fi
    if [[ ${paths_status} -eq 0 && ${self_status} -eq 0 ]]; then
        relevant=false
    fi
fi
echo "relevant=${relevant}"
echo "changed=${changed}"
if [[ -n ${GITHUB_OUTPUT:-} ]]; then
    printf 'relevant=%s\nchanged=%s\n' "${relevant}" "${changed}" >>"${GITHUB_OUTPUT}"
fi
