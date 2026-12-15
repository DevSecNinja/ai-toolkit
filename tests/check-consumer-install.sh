#!/usr/bin/env bash
# Install this package into a throwaway consumer project, pinned to one commit,
# exactly as a consumer pinning a release tag would. Fails when the package's
# dependency graph cannot resolve (e.g. the self-dependency from #207).
#
# Usage: tests/check-consumer-install.sh <owner/repo> <commit-sha-or-ref>
# Needs the pinned `apm` CLI on PATH and GITHUB_TOKEN for the GitHub API.
set -euo pipefail

if [[ $# -ne 2 ]]; then
    echo "usage: $0 <owner/repo> <commit-sha-or-ref>" >&2
    exit 2
fi

repo="$1"
ref="$2"
toolkit="$(cd "$(dirname "$0")/.." && pwd)"
consumer="$(mktemp -d)"
trap 'rm -rf "${consumer}"' EXIT

cat >"${consumer}/apm.yml" <<EOF
name: consumer-install-check
version: 0.0.0
dependencies:
  apm:
    - ${repo}#${ref}
targets:
  - copilot
EOF

cd "${consumer}"
git init --quiet
apm --version
apm install --only apm

# A root plugin can deploy a second, hash-named folder with the same skill name.
for skill in grill-me grilling humanizer; do
    expected=".agents/skills/${skill}"
    if ! deployments=$(grep -Flx "name: ${skill}" .agents/skills/*/SKILL.md) ||
        [[ "${deployments}" != "${expected}/SKILL.md" ]]; then
        echo "Expected one ${skill} deployment at ${expected}; found: ${deployments:-none}" >&2
        exit 1
    fi
    if [[ ! -s "${expected}/LICENSE" ]]; then
        echo "Missing ${skill} license" >&2
        exit 1
    fi
done
for skill in grill-me grilling; do
    if [[ ! -s ".agents/skills/${skill}/agents/openai.yaml" ]]; then
        echo "Missing ${skill} OpenAI metadata" >&2
        exit 1
    fi
done

# Humanizer is unmodified upstream text. Consumers need our higher-priority
# prose-editing safeguards, not just the producer's review snapshot.
policy=.github/instructions/writing-style.instructions.md
if ! cmp "${toolkit}/.apm/instructions/writing-style.instructions.md" "${policy}"; then
    echo "Humanizer requires the toolkit's complete writing-style instruction" >&2
    exit 1
fi
echo "Consumer install of ${repo}#${ref} resolved."
