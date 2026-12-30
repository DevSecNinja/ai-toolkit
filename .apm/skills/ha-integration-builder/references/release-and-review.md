# Release and review

## Slicing the work

- One logical change per PR, roughly 200 to 400 hand-written lines. A new
  integration naturally stacks: baseline and CI, API client, config flow and
  auth, coordinator and entities, diagnostics and repairs, E2E, cards,
  blueprints, docs. Use the `pr-stack` skill for dependent PRs.
- Every PR closes an issue. Split-off or leftover work becomes a new issue,
  not a PR comment.
- After a lower PR changes, rebase the layers above bottom to top and push
  with a lease. Re-check that each PR body still has its closing keyword.

## Before opening a PR

- Run the local gates: `mise run check` (or the repo's equivalent),
  `mise exec -- lefthook run pre-commit`, and the E2E suite when the change
  touches what it covers.
- Run the shared inline-script linter on changed workflows.
- Read [gotchas.md](gotchas.md) for the area you touched.

## After CI runs

- Green is not enough. Read the **annotations** on every check run, not just
  the conclusion:

  ```bash
  gh api "repos/$REPO/commits/$SHA/check-runs" \
    --jq '.check_runs[] | select(.output.annotations_count > 0) | "\(.id) \(.name)"'
  gh api "repos/$REPO/check-runs/$ID/annotations"
  ```

  Fix warnings in the PR that introduced them, or open an issue for ones
  already on `main`.
- Read every review: inline threads, review bodies (some bots put nitpicks
  there), and the summary. Fix valid findings, reply with the commit that
  fixed each, and explain any you decline. Re-request review after fixes.

## Marketplace validation and hassfest

- Home Assistant 2026.11 built HACS into core as the Marketplace. It reads
  the same `hacs.json`, uses the same `hacs/default` catalog, and
  `hacs/action` is now called the Marketplace validation action. HACS remains
  what users below 2026.11 run.
- Both actions run in CI on every PR. `hacs/action` validates the repository
  as it stands on the PR branch, so an outdated bot branch can fail for
  reasons unrelated to its change; update the branch before debugging.
- Brand images live in `custom_components/<domain>/brand/`. Only ship a
  service's logo when its license or trademark terms allow it.
- Users get full GitHub releases as versions (without any release, they get
  the latest commit on the default branch). Until the repository is in the
  catalog, users add it with **Add from link** (HACS: custom
  repository), which needs a GitHub connection.

## Release

- release-please, through the shared workflow, opens a release PR from the
  Conventional Commit history. Its config bumps `manifest.json` `version`
  through `extra-files` and writes `CHANGELOG.md`. Never edit either by hand.
- Before 1.0, `bump-minor-pre-major` keeps breaking changes on minor bumps.
- The user merges the release PR. Afterwards check that the tag, the GitHub
  release and the `manifest.json` version agree, and that the Marketplace
  (or HACS) offers the update. Catalog data refreshes every few hours, so the
  update can take several hours to appear.

## Marketplace catalog

The catalog is still the `hacs/default` repository. Reviews take months.
Submit only when:

- there is at least one full GitHub release, not just a tag,
- hassfest and the Marketplace validation action pass without ignores,
- the repository has a description, topics, issues on and an OSI license,
- the brand question is settled with the service owner when it is
  someone else's trademark,
- the README covers installation, every auth method, entities and
  troubleshooting.

Only the owner or a major contributor submits, from a personal account.
Add the repository to the `integration` file in alphabetical order and fill
in the whole PR template, with links to the release and to passing runs of
both actions.
