# Renovate automerge: learnings (Home Lab)

> Full source of the `pr-automerge-check` rules. The helper's rule IDs (F1–F16) match the headings below.

Living notes for the `renovate` skill (DevSecNinja/ai-toolkit) and the Renovate maintenance agent (truenas-apps `renovate-agent`). Each entry: symptom → evidence → cause → fix → how to detect it automatically.

## How to diagnose (method)

1. **Inventory open Renovate PRs** with one GraphQL search per page of 30 (`user:DevSecNinja is:pr is:open author:app/renovate`). Bigger pages return HTTP 502. Per PR: `mergeStateStatus`, `autoMergeRequest`, `statusCheckRollup` contexts, labels (`type/*`, `merge: auto|manual`).
2. **Read Renovate's own decision in the Mend job log.** The hosted Mend app has no public log API, but the developer portal's JSON API works with a signed-in browser session:
   - `GET /api/orgs/github/<org>/repos?page=N&size=100`: repos with `renovateStatus` (`activated`, `onboarded`, `onboarding`, `disabled`) and `hasWarnings`/`hasErrors`.
   - `GET /api/repos/github/<org>/<repo>/jobs?page=0&size=5&sort=completedAt,desc`: recent jobs.
   - `GET /api/repos/github/<org>/<repo>/jobs/<id>`: `logs` is NDJSON (one Renovate log record per line, `level` 20 debug, 30 info, 40 warn, 50 error).
   - `GET /api/repos/github/<org>/<repo>/renovate/data`: the dependency tree and dashboard data.
3. **Log lines that decide automerge** (per `branch`):
   - `PR is not configured for automerge`: the resolved config has `automerge: false` for the branch. For a group, ONE member with `automerge: false` turns it off for the whole group.
   - `GitHub-native automerge: success...PrNo: N`: GitHub auto-merge is armed; it merges when required checks pass.
   - `GitHub-native automerge: not enabled in repo settings`: the repo has "Allow auto-merge" off.
   - `GitHub-native automerge: fail` with `errors[].message`: the mutation was refused (see below).
   - `Skipping automerge until status checks are reported for the new commit or PR`: Renovate's own fallback merge waits a run.
   - `Converting rebaseWhen=auto to rebaseWhen=behind-base-branch because automerge=true`: every push to main rebases the branch.
   - `branches info extended`: the per-branch summary at the end of the run.
4. **Don't trust the PR title or labels.** The `[automerge]` suffix and the `merge: auto` label come from `autoMerge.json5` regardless of the final resolved `automerge` value.
5. **Timeline checks are unreliable** for auto-merge events (a GraphQL `AUTO_MERGE_ENABLED_EVENT` query returned nothing for PRs that were auto-merged). Use the log line or the live `autoMergeRequest` field.

## Findings (30 Dec 2026)

### F1. A review rule without `groupName: null` disables automerge for the whole weekly group

- **Symptom:** truenas-apps #1585 (all-non-major) open 9 days, green most of the time, never merged.
- **Evidence:** `PR is not configured for automerge (branch="renovate/all-non-major")`; the run summary has `"automerge": false` for that branch.
- **Cause:** the truenas-apps rule "Require operator review for Meilisearch version upgrades" sets `automerge: false` without `groupName: null`.
- **Fix:** every rule that sets `automerge: false` must also set `groupName: null` (own PR). truenas-apps fix in progress.
- **Detect:** a config lint: any packageRule with `automerge: false` and no `groupName: null` (or another explicit group) is a group-automerge killer. Also: a group PR with `autoMergeRequest == null` while CI is green.

### F2. GitHub auto-merge needs a required-status-check rule on the base branch

- **Symptom:** green group PRs that sit for days (travel-prep #124, ai-toolkit #319, hadiscover #475, az-vm-start-stop pins).
- **Evidence:** `GitHub-native automerge: fail`, `errors[0].message = "Pull request Branch does not have required protected branch rules"`.
- **Cause:** no ruleset or branch protection with required status checks on `main`. Renovate falls back to merging during its own runs, but with `rebaseWhen` converted to `behind-base-branch`, every main push rebases the branch and restarts the wait.
- **Fix:** a default-branch ruleset with required status checks (repo-steward's `steward-default-branch` pattern, as in truenas-apps).
- **Detect:** `rules/branches/main` has no `required_status_checks`, and the repo has automerge PRs.

### F3. "Allow auto-merge" off in the repo settings

- **Evidence:** `GitHub-native automerge: not enabled in repo settings` (digital-photo-frames).
- **Fix:** `gh repo edit <repo> --enable-auto-merge` (plus F2).

### F4. Central digest lookup for `jdx/mise` misses the `v` tag prefix

- **Evidence:** a warning in 8 repos: `Could not determine new digest for update... did you maybe mean the suggestedValue, with a v prefix?`, `packageName: jdx/mise`, `datasource: github-release-attachments`, `newValue: 2026.12.9`, `suggestedValue: v2026.12.9`.
- **Cause:** a central custom manager captures the version without `v`, but the digest lookup uses `newValue` as the tag.
- **Fix:** in .github `customManagers.json5`, make the lookup use the `v`-prefixed tag (capture it with the `v`, or use a template that adds it). To verify after the fix: the warning disappears from the logs.

### F5. APM lockfile artifact errors block ai-toolkit pin PRs

- **Evidence:** az-vm-start-stop: `artifactErrors` on `apm.lock.yaml`: `devsecninja/ai-toolkit/.apm/skills/renovate-triage-and-merge -- Skipped .agents/skills/renovate-triage-and-merge/SKILL.md: no trustworthy local deployment baseline. Move the conflicting file aside and retry`. The check `renovate/artifacts` fails on every APM pin PR (az-vm-start-stop #158–161, #165; edu-auth #19–23).
- **Cause (confirmed by reproduction):** Renovate's apm manager runs `apm install --no-frozen` with no APM version constraint, so Mend uses the latest APM (1.0.2). The repos' locks were written by APM 0.35.0 (lockfile v1). APM 1.0 also deploys the package LICENSE into the skill folder, which a v1 lock doesn't record, and a fresh runner has no `~/.apm` deployment receipt, so APM refuses every existing skill file. It fails even on unchanged main.
- **Fix per repo:** regenerate the lock with APM 1.0.x (lockfile v4) and commit the deployed LICENSE (az-vm-start-stop PR pending; edu-auth needs the same). Latent in .github, ai-toolkit and repo-steward (v1 locks): they fail the next time Renovate touches `apm.yml`.
- **Fix centrally:** keep the APM version Renovate uses and the version our tooling pins in step: `constraints: { apm: "..." }` in the shared preset, matching the `apm-cli` pin in .github's apm-materialize (0.39.4 today), or bump that pin to 1.0.x.
- **Detect:** `apm.lock.yaml` lockfile version below the current APM's, or a tool version constraint missing for a manager that runs a tool in artifact updates.

### F6. npm `EALLOWREMOTE` in lock-file updates

- **Evidence:** hadiscover all-non-major: `frontend/package-lock.json` artifact error `npm error code EALLOWREMOTE ... Fetching packages of type "remote" have been disabled`, plus `npm warn Unknown env config "store"`.
- **Cause (confirmed):** Renovate uses the latest npm (12.2.3), which raises EALLOWREMOTE on the bundled-deps tarball of `@tailwindcss/oxide-wasm32-wasi` (upstream fix npm/cli#9818, unreleased).
- **Fix:** pin the npm that Renovate uses for lock updates through `engines.npm: "^11.0.0"` in `frontend/package.json` (hadiscover issue #499, PR #500), or `constraints: { npm: "<12" }` (deckio #162). It recurs across npm repos, so the central fix is a temporary `constraints.npm` in the shared preset until the npm fix ships.
- **Detect:** artifact errors with `EALLOWREMOTE`; more generally, any tool that Renovate runs at "latest" in artifact updates (npm, APM) can drift past what the repo expects (see F5).

### F7. Branch automerge pushes are rejected by rulesets

- **Evidence:** dotfiles: `Unknown error when attempting branch automerge ... [remote rejected] (push declined due to repository rule violations)`. Renovate then opened PR #1266, armed GitHub auto-merge, and it merged.
- **Fix:** with a protected default branch, use `automergeType: "pr"` (branch automerge can't pass rulesets unless the app bypasses them). The fallback works but leaves a failure comment and costs a run.

### F8. Private repos without Actions minutes never report checks

- **Evidence:** trips, mortgage-calculator, notes and repo-steward: checks never start ("recent account payments have failed or your spending limit needs to be increased"). Automerge waits for checks forever.
- **Fix:** an owner decision: wait for the monthly reset, merge by hand, or make the repo public. Don't add `ignoreTests`.

### F10. A required check whose name contains a version that Renovate bumps

- **Symptom:** lovelace-ovapi #83 BLOCKED with CI SUCCESS and GitHub auto-merge armed since 18 Nov.
- **Evidence:** the ruleset requires `Frontend / offline verification (24.21.0)`, but the group bumps the Node matrix, so the job now reports as `(24.24.0)`. The required check never arrives.
- **Fix:** give matrix jobs stable names (e.g. `offline verification (minimum)` and `(current)`) and require those; never put a version in a required check's name.
- **Detect:** a required check context that matches a version regex, or a required context that no check run on the PR head reports.

### F11. Config-sync PRs gate the Renovate group, and nothing merges them

- **Symptom:** shellcheck fails on the all-non-major PR in many repos (v60-brew-guide #291, docker #239, ai-toolkit #319, hadiscover #475, deckio #134).
- **Evidence:** `.shellcheckrc` line 5 `severity=style` → `SC1107 This directive is unknown` with ShellCheck 0.12.0. The group bumps the central lint to .github v6.3.0 (ShellCheck 0.11 → 0.12). .github already fixed the synced `.shellcheckrc` in v6.3.0, but each repo only receives it through its config-sync PR, open since 23 Nov–7 Dec and green, with no automerge.
- **Cause:** an ordering dependency between two bot PRs: config-sync must land before (or with) the Renovate bump of the central workflows.
- **Fix:** merge the config-sync PRs; then make config-sync arm GitHub auto-merge on its PRs (needs F2 required checks so it's safe).
- **Detect:** an open config-sync PR older than N days, or a Renovate PR that bumps `DevSecNinja/.github` while a config-sync PR is open in the same repo.

### F12. Status of the PR doesn't explain "BLOCKED" by itself

- Check, in order: required checks missing or renamed (F10), `strict` (behind base), the `pull_request` rule (thread resolution, Copilot review rule), then failing checks.

### F13. A cancelled check on the PR head counts as a failure

- **Symptom:** worldtime #57 showed CI FAILURE for weeks.
- **Evidence:** the only non-green check was `Build and validate site` = CANCELLED (run 52582939368). The Pages workflow uses `concurrency: { group: pages-<workflow>-<event>-<ref>, cancel-in-progress: true }`, so a later run on the same ref cancelled it, and the head commit kept the cancelled check.
- **Fix:** re-run the cancelled run (`gh run rerun <id>`); the agent can do this safely. Longer term: don't let `cancel-in-progress` leave the latest head without a completed run (group pull_request runs by PR number so a new push cancels the old commit's run, and don't cancel on events that re-run the same head, or re-trigger on cancel). Putting `github.sha` in the group stops a new commit from cancelling the old one, so it isn't a fix.
- **Detect:** a check with conclusion CANCELLED on the current head while no newer run of the same check exists for that head.

### F14. Required checks decide what GitHub auto-merge waits for

- Once a repo has ANY required check, Renovate arms GitHub auto-merge, and GitHub merges when the required checks pass, regardless of other red checks. Requiring only a security scan (e.g. `lint / gitleaks`) would merge Renovate PRs with failing tests. Renovate's own fallback merge (no required checks) waits for all checks.
- A required check that is SKIPPED counts as passed (e.g. `lint / all linters` in parallel mode), so aggregate jobs must run with `if: always()` and fail on any non-success dependency.
- **Rule:** require a real gate per repo: the test jobs that always run, or one central always-running "all checks passed" job. Never require only a scanner.
- **Path filters:** a workflow with `paths:`/`paths-ignore:` doesn't start on PRs that miss those paths, so its check never reports and a required check blocks the PR forever. To require a path-specific test, start the job on every PR and do the change check inside it (exit early with success).
- **Rollout order:** where tests are path-filtered, don't require lint alone in the meantime: a Renovate PR that triggers the tests would auto-merge before or despite them. Convert the tests first, then require lint + tests together. Repos with no PR tests at all: lint core is the full gate. "Lint core" (repo-steward #589) = `lint / gitleaks, actionlint, checkov, dprint, shellcheck, shfmt, trivy, yamlfmt, yamllint, zizmor`; no path filters, and findings fail the run even with lint-fail-on-error off.

### F15. A tool-cache hit hides a broken cold install; the fix may live in a pending major

- **Symptom:** ai-toolkit #319 and #334 fail `Pre-commit Hooks (Windows)`; config-sync and other PRs pass the same job.
- **Evidence:** the mise-action step fails with `Unable to locate executable file: unzip`. mise-action v4.3.0 extracts the Windows zip with `unzip`, which the `windows-2025-vs2026` image no longer has on PATH. Fixed upstream in v5.1.0 (PowerShell `Expand-Archive`); there's no v4 backport. Renovate PRs that touch `.mise.toml` or the mise version change the cache key, so they always take the cold path and fail; cached runs pass.
- **Fix:** merge the pending major (ai-toolkit #271, mise-action v5) first; it's the prerequisite for the non-major PRs.
- **Detect:** a non-major PR failing in a setup step while other PRs pass the same job with a cache hit; look for the fix in an open major PR.

### F9. `releaseTimestamp` warnings are by design

- `Some release(s) did not have a releaseTimestamp, but as we're running with minimumReleaseAgeBehaviour=timestamp-optional` comes from the docker-gated rule (ADR 0005). Not a fault; the agent should ignore it.

## F16: a green rollup can mean "no CI ran at all"

- **Symptom:** scratchpad #127/#139 showed `statusCheckRollup.state = SUCCESS`, which I first reported as "CI green". The only context was `renovate/stability-days`; the repo is private and has no Actions minutes, so no workflow ever started.
- **Rule:** a rollup is only evidence of CI when it contains at least one real check run from a workflow (or every required check from the base branch rules). A rollup made only of Renovate's own statuses (`renovate/stability-days`, `renovate/merge-confidence`, `renovate/artifacts`) means NO CI. Verdict: NEEDS HUMAN / no CI evidence.
- **Private-repo substitute review (owner, 30 Dec: "run our PR review locally but indeed hold off merging those yourself"):** read the diff; read upstream release notes for breaking entries in the whole version range; run the repo's linters on the PR head; for tool-manager bumps (mise, aqua), do a COLD install with the exact new binary in an empty data dir (`MISE_DATA_DIR`/`MISE_CACHE_DIR`/`MISE_STATE_DIR`, see F15), then run every tool. The agent never merges private-repo PRs; the owner does.
- **Environment gotcha:** WSL `/tmp` is a shared 5.9G tmpfs; a cold go+node install hit ENOSPC there. Use a throwaway dir under `$HOME/.cache` and set `TMPDIR` into it.
- **Causes in public repos (30 Dec scan):** ai-toolkit, truenas-apps and dotfiles created no Actions runs at all, for any event, from 24 Nov 10:34 to about 13:00 UTC on 23 Dec. Every public no-CI head was pushed in that window (truenas-apps #1035/#1406/#1633 at 06:54 on 23 Dec; its lint and test workflows have no path filters, and the files are `compose.yaml` only). subgrid #24/#27/#28 have July heads that predate its only `pull_request` workflow (lint, added 8 Dec). It was neither path filters nor workflow-file edits. **Fix:** re-trigger CI with Renovate's rebase/retry checkbox. **Detect:** no workflow check run on the head; compare the head's `committedDate` with the repo's runs around that time.
- **Manual by policy is not F1:** of 49 first-pass "F1" PRs, 46 were `type/major` (manual by policy) and 2 were single updates under a manual rule. Only a non-major _group_ with automerge off is F1 (home-assistant-win-companion #325).
