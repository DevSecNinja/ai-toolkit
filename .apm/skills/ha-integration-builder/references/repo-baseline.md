# Repository baseline

The checklist for **new** repositories and the audit list for **harden**. Copy
shapes from `DevSecNinja/home-assistant-trek` (the reference) rather than
inventing them. `DevSecNinja/home-assistant-ovapi` adds compatibility tests
worth copying (`tests/test_compatibility.py`, `scripts/check_compatibility.py`).
When the two disagree, this file wins. Check `DevSecNinja/.github` for the
current reusable workflow versions.

## Layout

| Path                                | Purpose                                                                                         |
| ----------------------------------- | ----------------------------------------------------------------------------------------------- |
| `custom_components/<domain>/`       | The integration package. The Marketplace installs only this folder.                             |
| `custom_components/<domain>/api/`   | Typed client for the upstream service, no HA imports.                                           |
| `custom_components/<domain>/brand/` | `icon.png`, `logo.png` and variants. Used since HA 2026.3, before that `home-assistant/brands`. |
| `hacs.json`                         | `name` and the `homeassistant` floor. Required by the Marketplace and HACS.                     |
| `pyproject.toml`, `uv.lock`         | Tooling and test environments only; the integration has no runtime installs.                    |
| `.mise.toml`                        | Pinned tools and tasks: `install`, `test`, `test-minimum`, `lint`, `typecheck`.                 |
| `tests/`, `tests/snapshots/`        | Unit tests with syrupy snapshots.                                                               |
| `tests/e2e/`                        | Compose files, `run.sh`, E2E tests and a README.                                                |
| `frontend/` (optional)              | Card source; bundle committed to `custom_components/<domain>/www/`.                             |
| `.specify/`, `specs/`               | Spec Kit memory, templates and one folder per feature.                                          |
| `release-please-config.json`        | Bumps `manifest.json` `version` through `extra-files`.                                          |
| `renovate.json5`                    | Org presets plus repo rules.                                                                    |
| `lefthook.yml`                      | pre-commit: ruff check and format, mypy, dprint, frontend checks.                               |
| `README.md`                         | Install, auth setup per method, entities, troubleshooting.                                      |

## CI workflows

Call the shared ones from `DevSecNinja/.github`, pinned to a full SHA with a
version comment:

- `lint.yml` (shared lint: ruff, dprint, yamllint, yamlfmt, actionlint,
  zizmor, shellcheck, shfmt, gitleaks, trivy, checkov, inline scripts). It
  installs tools from `.mise.toml`. Most linters fail with guidance when
  their tool is not pinned; a few (ruff, Biome) are skipped with a warning.
- `links.yml`, `release-please.yml`, `config-sync.yml`, `ci-failure-issue.yml`,
  and a `secret-scan.yml` caller that runs gitleaks through
  `lint-include.yml`.
- Do not switch off a shared linter or scanner to get green. When one must be
  off, say why in a comment in the caller and track the fix in an issue.
- `actions/test-report` to publish JUnit results.

Keep these local, because they are integration-specific:

- `ci.yml`: `backend` matrix (`locked` and `minimum`) and typecheck (ruff
  runs in the shared lint once pinned, so do not repeat it here),
  `frontend` (when cards exist, including a check that the committed bundle
  rebuilds byte for byte), `hassfest`
  (`home-assistant/actions/hassfest`) and the Marketplace validation action
  (`hacs/action` with `category: integration`), both required by the
  catalog.
- `e2e.yml`: the container suite, triggered by paths that affect it
  (integration, frontend, `tests/e2e`, lockfiles, tool pins).

Steps in workflows are single commands. Put anything longer in `run.sh` or a
script under `scripts/`, so the shared inline-script lint passes.

## Python tooling

- `requires-python` is a **range** that matches Home Assistant (for example
  `>=3.14.2,<3.15`). Pin the exact interpreter in `.mise.toml` only. An exact
  `requires-python` breaks Dependabot's resolver.
- `dependencies = []`. The version lives in `manifest.json`; `pyproject`
  carries a placeholder `0.0.0`.
- Dependency groups:
  - `dev`: `pytest-homeassistant-custom-component`, `mypy`, `ruff`, pinned
    exactly.
  - `minimum`: the harness release that matches the `hacs.json` floor.
  - Declare `[tool.uv] conflicts = [[{ group = "dev" }, { group = "minimum" }]]`.
- `override-dependencies` raises security floors for test-only packages that
  the HA harness pins exactly (for example Pillow and uv). Comment each line
  with the advisory and when to remove it.
- pytest: `asyncio_mode = "auto"`, `-m 'not e2e'`, `--disable-socket
  --allow-unix-socket`, branch coverage on the package, `fail_under = 100`.
  A lower or per-module gate is a gap in harden mode: raise it, or record a
  reviewed exception.
- ruff: target the HA Python, select at least `E F I UP B ASYNC S SIM RUF`,
  allow `S101` and test-secret rules in `tests/`. Exclude `.specify` and
  vendored skills.
- mypy: `strict = true` on `custom_components`.

## Tool pins and Renovate

- `.mise.toml` pins Python, Node (if cards), uv, ruff, lefthook, dprint and
  the linters the shared lint needs. Keep `min_version` with its
  `# renovate:` comment. The ruff pin in mise must equal the `ruff==` pin in
  the `dev` group; add a small test that fails if they drift, and a Renovate
  rule that groups both.
- `renovate.json5` extends the org presets and disables updates for the
  `minimum` harness pin, which moves only when the supported floor moves.
- CI mise pins may lead `min_version` (the central config trails it further).
  Test that CI pins equal each other and are at least `min_version`, not that
  they equal it.

## Manifest and Marketplace files

- `manifest.json` keys: `domain`, `name`, then the rest alphabetically
  (hassfest fails otherwise). Include `codeowners`, `config_flow: true`,
  `documentation`, `integration_type`, `iot_class`, `issue_tracker`,
  `requirements: []`, `version`, and one to three `categories` from HA's
  integration categories. `connectivity` is optional and validated when
  present. Integrations that serve their own cards add `frontend` and
  `http` to `dependencies`; optional ones such as `automation` for
  blueprints go in `after_dependencies`. For OAuth, depend on
  `application_credentials` when users bring their own client ID, or on
  `auth` and `http` when the integration registers its own client (see
  [integration-patterns.md](integration-patterns.md)).
- `hacs.json` floor equals the `minimum` group's HA version. Test that they
  match. Older keys such as `render_readme` are ignored by the Marketplace.
- README install section: the `hacs_repository` My link badge (it opens HACS
  before 2026.11 and the Marketplace after), plus manual steps for both.
  Wrap the badge and install steps in `<!-- ha-marketplace:exclude-start -->`
  and `<!-- ha-marketplace:exclude-end -->` so the Marketplace page (HA
  2026.12 and later) leaves them out.
- GitHub repository settings the catalog checks: a description, topics,
  issues on, and an OSI license.

## Harden audit output

Report one table, then turn gaps into the Spec Kit feature:

| Area | Expected | Found | Gap and fix |
| ---- | -------- | ----- | ----------- |

Cover at least: layout, shared workflows and pins, local CI jobs, Python
tooling, both test groups and coverage, E2E presence, manifest and `hacs.json`,
release-please, Renovate rules, README sections, repository settings, and the
quality-scale file. A shape that meets the intent differently (for example
an HA-free `client.py` instead of an `api/` package) is acceptable; list it as
divergent, not missing.
