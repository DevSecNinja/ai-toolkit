# Copilot Agent Instructions for AI Toolkit

## Repository Overview

This is a **content repository** that ships a curated, multi-harness toolkit of
**APM (Agent Package Manager) primitives**. It's a small, lightweight project
focused on Markdown primitives with Bash automation and dependency-free Python
skill helpers.

**Repository Type**: APM producer / content repository
**Primary Language**: Markdown (with YAML frontmatter)
**Automation**: Bash scripts and Python standard-library skill helpers
**No Dependencies**: No package.json, requirements.txt, or external build deps

**Producer vs. consumer**: `ai-toolkit` is the **producer** — the single source
of truth where primitives are authored. Other repos (including
`DevSecNinja/.github`) are **consumers** that install these primitives via
`apm install`. Org-wide primitives (e.g. the `devsecninja-conventions`
instruction and `commit-and-release` skill) are authored **here** and consumed
elsewhere — never the reverse. Do not move producer primitives into a consumer
repo.

**Do not onboard this repo as an APM consumer (no self-consumption).** The
`DevSecNinja/.github` APM sync pipeline (`apm-materialize.yml` + a Renovate
custom manager) is for **consumer** repos that pull _from_ this package. Running
it here would make `ai-toolkit` consume itself: pure duplication of `.apm/`, and
`apm install --target copilot` writes prompts into `.github/prompts/`, colliding
with `tests/validate-prompts.sh` and `scripts/generate-index.sh` (which scan that
directory). Revisit only if the org-wide primitives are split into a separate
producer package that both this repo and consumers pull.

## Source of truth: `.apm/`

`.apm/` is the **single source of truth**. Primitives are authored directly there
in native APM format. `INDEX.md` and the README index are **generated from**
`.apm/` — never hand-edit them. There is no separate browsable `prompts/` tree.

## Project Structure

```
/workspaces/ai-toolkit/
├── .apm/
│   └── prompts/                # Prompt primitives (SOURCE OF TRUTH)
│       └── <category>-<name>.prompt.md
├── apm.yml                     # APM producer manifest (name, version, includes)
├── release-please-config.json  # release-please config (bumps apm.yml via extra-files)
├── .release-please-manifest.json
├── .github/
│   ├── prompts/                # Repo-local Copilot prompts (not shipped in the package)
│   └── workflows/              # CI/CD automation
├── scripts/
│   └── generate-index.sh       # Generates INDEX.md + README index FROM .apm/
├── tests/
│   └── validate-prompts.sh     # Validates .apm/ primitives + .github/prompts
├── docs/apm.md                 # APM producer guide
├── site/                       # Static pages published to Cloudflare Pages (not in the APM package)
├── README.md                   # Main docs (contains auto-generated index)
├── INDEX.md                    # Standalone index (auto-generated)
├── PROMPT_TEMPLATE.md          # Frontmatter template for new primitives
└── CONTRIBUTING.md             # Contribution guidelines
```

Future primitive types live alongside prompts: `.apm/instructions/`,
`.apm/agents/`, `.apm/hooks/`, `.apm/skills/`.

## Primitive format

Each `.apm/prompts/<category>-<name>.prompt.md` is YAML frontmatter + a body:

- `description` (**required**) — APM-preserved; shown in command pickers.
- `category` (**required**) — groups the generated index.
- Optional repo-only keys: `title`, `tags`, `model`, `platform`, `example`, `notes`.
- Body after the frontmatter = the prompt, delivered verbatim to the harness.

The base filename is the installed command name, so the `<category>-` prefix
avoids collisions in the flat command namespace.

## Build & Validation Commands

```bash
bash tests/validate-prompts.sh   # validate primitives (must pass; ~1s)
bash scripts/generate-index.sh   # regenerate INDEX.md + README index (~1s)
```

- `validate-prompts.sh` checks each `.apm/prompts/*.prompt.md` has frontmatter,
  a `description`, a `category`, and a non-empty body.
- `generate-index.sh` reads the frontmatter, groups by `category`, writes
  `INDEX.md`, and replaces the block between `<!-- INDEX_START -->` and
  `<!-- INDEX_END -->` in `README.md`.

## CI/CD Workflows

- **Generate Index** (`generate-index.yml`): `check-index.sh` fails if
  `INDEX.md` / `README.md` are stale, on pull requests and on `main`. It never
  pushes; regenerate the index in the PR (lefthook does this on pre-commit).
- **Markdown Validation** (`markdown-validation.yml`): `validate-prompts.sh`,
  the unit tests and the consumer install check (MUST pass). Markdown formatting
  is checked by the shared lint's dprint (`lint.yml`).
- **Release Please** (`release-please.yml`): on push to `main` (or
  `workflow_dispatch`), calls the central `DevSecNinja/.github` reusable workflow
  to open/update a release PR. Merging it bumps `apm.yml` (via the config's
  `extra-files`) + `CHANGELOG.md`, tags `vX.Y.Z`, and publishes the GitHub Release.
- **Pages** (`pages.yml`): calls the central `DevSecNinja/.github` reusable
  Pages workflow once per page. `site/cowork-personal-assistant/` is its own
  Cloudflare Pages project (`cowork-skills`), served at the root of
  `https://cowork-skills.ravensberg.org`: production on push to `main` that
  touches `site/**` or the workflow, previews on same-repository PRs that
  change them. A second
  job keeps the legacy GitHub Pages copy of `site/` until the cutover. Each
  page's `_headers` CSP pins its inline script hash; `test_site_headers.py`
  fails when they drift. See `docs/site-hosting.md`. The pages are
  self-contained HTML with no build step.
- **Path-gated checks**: jobs that may be required checks (`Validate Prompt
  Structure`, `Check Consumer Install`, `Test Hook Scripts`, `Pre-commit Hooks
  (Windows)`, `Check index`) have no `paths` filter on `pull_request`. Each
  starts on every PR and runs `scripts/ci-changes.sh` first, which diffs the PR
  against the workflow's `CHANGE_PATHS` and skips the remaining steps when its
  `relevant` output is false. Add new paths to `CHANGE_PATHS` (and to the
  `push` filter, if any). Pages works differently: its validation and `Run
  tests` always run on PRs; a separate `changes` job uses the gate's `changed`
  output (a confirmed match) only to decide whether to deploy a preview.

## Adding or modifying a primitive

1. Create/edit `.apm/prompts/<category>-<name>.prompt.md` (see `PROMPT_TEMPLATE.md`).
   Use `lowercase-with-hyphens`; include required `description` + `category`.
2. `bash tests/validate-prompts.sh`
3. `bash scripts/generate-index.sh`
4. Commit the primitive together with the regenerated `INDEX.md` / `README.md`.

**Common mistake**: forgetting to commit the regenerated `INDEX.md` / `README.md`.

## Separate-context testing

All test/validation execution must happen in a **fresh testing context/subsession
separate from implementation**, including initial runs and every rerun after a
fix. Use a fresh testing task/subagent, pause implementation edits, and provide
the exact isolated worktree/revision, complete acceptance criteria, reproducible
commands and fixtures. Record the testing context identifier and actual results.
Fix findings in the implementation context, then launch a new tester; do not
reuse the previous testing conversation.

This applies to tests, lint, primitive validation, generated-index checks and
commit-hook validation. If hooks run tests, delegate the commit to a fresh
non-implementation context rather than bypassing hooks. Never use primary/shared
checkouts for testing. No extra orchestration framework is required.

Executable skills require automated fixture-based behavior and CLI contract
tests as well as clean-context skill scenarios. Never exercise remote writes
against live PRs or other user data merely to test behavior. For the Renovate
helper, run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p
'test_renovate_prs.py'` from the repo root in the tester context. See
`.apm/skills/renovate-triage-and-merge/references/testing.md`.

## Markdown Configuration

### Linting Rules (`.markdownlint.json`)

The VS Code markdownlint extension (recommended in `.vscode/extensions.json`)
reads these rules; CI doesn't run markdownlint.

- **MD013**: Line length - DISABLED
- **MD033**: HTML tags - DISABLED
- **MD041**: First line heading - DISABLED
- **MD024**: Duplicate headings - Siblings only

### Link Checking (`.markdown-link-check.json`)

- Ignores localhost links
- Accepts status codes: 200, 206, 301, 302, 307, 308, 403, 405, 999

## Critical Notes for Agents

1. **`.apm/` is the source of truth** — author primitives there; never hand-edit
   `INDEX.md` or the generated README block.
2. **No compilation required** — Bash scripts and Python standard-library tests.
3. **`description` and `category` are required** in every primitive's frontmatter.
4. **Bash scripts are executable** — run as `bash script-name.sh`.
5. **No background processes** — all commands complete immediately.
6. **Never hand-edit vendored agents** in `.github/agents/` that come from
   `apm.yml` dependencies; `apm install` reverts them. Put local pins in
   `apm-overrides.json` (see the review gate section of `docs/apm.md`).

## Coding Style Preferences

- **Avoid inline scripts**: don't bury logic in pipeline YAML.
- **Use external scripts**: separate files (e.g., `.devcontainer/post-create.sh`)
  for readability, diffs, testing and reuse.
- **Make scripts executable**: `chmod +x`.

## Environment

- **OS**: Ubuntu (dev container)
- **Shell**: Bash
- **Standard tools**: grep, awk, sed, find, python3
- **No additional tools required**: No npm, pip, bundle, make, etc.
