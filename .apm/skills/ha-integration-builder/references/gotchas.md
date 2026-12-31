# Gotchas

Real failures from building and maintaining HA integrations, each with its
fix. Check the sections you touched before opening a PR.

## Manifest, Marketplace and hassfest

- hassfest fails unless `manifest.json` keys are `domain`, `name`, then
  alphabetical. Re-sort after adding any key.
- The Marketplace validation action warns when `categories` is missing. Pick
  one to three from HA's integration categories.
- The `hacs.json` floor and the `minimum` test harness drift apart unless a
  test ties them together.

## Python dependencies

- An exact `requires-python` (for example `==3.14.11`) blocks Dependabot's
  resolver. Use a range and pin the interpreter in mise.
- The HA test harness pins packages exactly, including ones with advisories
  (for example Pillow and uv). Raise floors with `override-dependencies`, comment
  why, and remove them when HA catches up.
- Dependabot alerts on those packages are test-only when `requirements` is
  empty. Say so in triage, and leave alerts without a patched release open
  until one ships.
- Renovate must not bump the `minimum` harness. Disable that one pin.

## Tooling and CI

- The shared lint skips some linters (ruff, Biome) with only a warning when
  their tool is not pinned in `.mise.toml`. Pin ruff, test that it matches the
  `dev` group pin, and read the lint annotations for other skips.
- The shared inline-script lint flags multi-line `run:` blocks and command
  lists (`&&`, `||`, `;`, `&`), and warns on pipes, `$(...)` and expressions
  inside commands. Move them into the E2E driver or a script.
- `retention-days` above the repository cap produces a warning on every run.
  Use the cap (often 7).
- Test that CI mise pins equal each other and are at least `min_version`.
  Requiring equality with `min_version` fails every time the central Renovate
  config moves them at different paces.

## Auth

- `auth` is reserved in `AbstractOAuth2FlowHandler`; a menu step with that id
  silently collides.
- Discovered OAuth endpoints can point at a public URL HA cannot reach.
  Rebase server-side endpoints onto the configured URL.
- Services may store consent per client; "sign in again" then skips consent.
  A fresh client registration forces it, within the registration rate limit.
- Many services reject `http://` LAN redirect URIs. The `my.home-assistant.io`
  redirect avoids that.
- Missing optional scopes must not fail setup: skip the entities and raise a
  repair.

## Entities and data

- Entities for scopes the user no longer grants stay in the registry as
  restored and unavailable. Tests must distinguish live from restored.
- Do not derive a value by correlating two endpoints that lack a shared ID.
  Match on stable fields with a guard, or leave the attribute out.
- A `geo_location` rename keeps the cached name; recreate the entity.
- Blueprints copied before HA has started are not picked up. Install after
  `EVENT_HOMEASSISTANT_STARTED`.

## E2E and browser

- Restarting the container that owns a shared network namespace breaks the
  ones that join it. Restart the joiners too.
- `networkidle` never settles with streaming map tiles. Wait for elements.
- Seeded E2E data differs from unit fixtures. Assert on what the real service
  returns, and keep contract tests for any format another feature parses.
- Background helpers in agent sessions can outlive their purpose. A
  `pgrep -f` loop that matches its own command line never exits.

## Process

- A token that can push may still lack rights for Dependabot alerts,
  Actions permissions, branch protection, forks or workflow dispatch. Probe
  before planning around them.
- Reviews arrive after CI. Re-read threads and review bodies after every
  push, not only the first.
- Stacked PRs lose closing keywords on edits and rebases. Verify them before
  asking for merge.
