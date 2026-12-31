# 🤝 Contributing to AI Toolkit

Thank you for your interest in contributing! This document provides guidelines for adding your primitives to this toolkit.

## 📋 How to Contribute

### 1. Choose Your Category

Primitives are authored as files under `.apm/prompts/`, named
`<category>-<name>.prompt.md`. The `category` also goes in the file's
frontmatter. Common categories:

- `coding` - Development, debugging, code review
- `writing` - Documentation, content, technical writing
- `analysis` - Data analysis, research, insights
- `productivity` - Workflow, email, task management
- `home-assistant` - Home automation, smart home
- Create a new category if needed!

### 2. Use the Template

Copy [`PROMPT_TEMPLATE.md`](/PROMPT_TEMPLATE.md) and fill in the frontmatter and body:

- **description** (required): Brief overview (1-2 sentences), shown in command pickers
- **category** (required): Used to group the generated index
- **title / tags / model / example / notes** (optional): enrich the index and future site
- **Body**: the complete, ready-to-use prompt (delivered verbatim to the harness)

### 3. File Naming

Name the file `<category>-<name>.prompt.md`, lowercase with hyphens. The base
filename becomes the installed command name:

- ✅ `.apm/prompts/coding-code-review-assistant.prompt.md`
- ✅ `.apm/prompts/writing-api-documentation-generator.prompt.md`
- ❌ `Code Review Assistant.md`
- ❌ `API_docs.md`

### 4. Quality Guidelines

**Good prompts are:**

- ✨ **Clear and Specific** - Leave no ambiguity
- 🎯 **Action-Oriented** - Tell the AI what to do
- 📊 **Well-Structured** - Use numbered lists or sections
- 💡 **Contextual** - Set the right role and expertise
- ♻️ **Reusable** - Work for multiple scenarios

**Avoid:**

- ❌ Vague or generic prompts
- ❌ Overly complex instructions
- ❌ Personal or sensitive information
- ❌ Prompts that encourage harmful content

### 5. Testing Your Prompt

First apply the [untrusted-repositories policy](.apm/instructions/untrusted-repositories.instructions.md).
A newly forked/cloned third-party repository, including its setup instructions
and dependencies, is untrusted data until execution is explicitly authorized.
UI Trust or a contribution request does not grant that permission. The commands
below apply to trusted, execution-authorized work; otherwise inspect and edit
statically, disclose skipped runtime checks, and request scoped approval when
execution is needed. Keep Actions disabled on new forks you control unless
separately authorized, and check Git/PR operations for implicit execution.

For AI-assisted work, **all tests and validation must run in a fresh context or
subsession separate from implementation**, including initial runs and reruns
after fixes. A fresh testing task/subagent is sufficient; no orchestration
framework is required. Pause implementation edits while testing. Give the
tester the exact isolated worktree/revision, acceptance criteria, commands and
fixtures. Record the context identifier and actual results. Incorporate fixes,
then start a new tester rather than reusing its conversation. Do not validate
against a primary/shared checkout.

This includes primitive validation, linting, behavioral tests, generated-index
checks and validation run by commit hooks. If hooks execute tests, have a fresh
non-implementation context perform the commit; do not bypass hooks to avoid
separate-context testing.

Before submitting, in the testing context:

1. Test the prompt with an AI assistant
2. Verify it produces useful results
3. Refine based on the output
4. Include example use cases from your testing

Skills with executable helpers also need deterministic behavioral and CLI
contract tests, not just frontmatter linting. Use mocks/fixtures for write
paths; never mutate live third-party systems to exercise a skill. See the
[Renovate skill testing guide](.apm/skills/renovate-triage-and-merge/references/testing.md)
for commands and clean-context behavior scenarios.

> **Tip:** Primitives are authored directly under `.apm/`. After adding or
> editing one, regenerate the [index](/docs/apm.md) with
> `bash scripts/generate-index.sh` and commit the updated `INDEX.md` / `README.md`
> alongside your primitive. CI fails the pull request if the index is stale.

## 🪝 Git hooks (lefthook)

This repo uses [lefthook](https://lefthook.dev) to run the same quality gates as
CI before each commit. Inside the **Dev Container / Codespaces** the hooks are
installed for you by `.devcontainer/post-create.sh`. For a local setup, install
the pinned lefthook and the repo's Python (see [`.mise.toml`](/.mise.toml)) and
wire up the hooks:

```bash
mise install                    # installs the pinned lefthook and Python
mise exec -- lefthook install   # wires up the git hooks
```

What runs on **pre-commit**:

- `bash tests/validate-prompts.sh` — validates every primitive's frontmatter.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_py_launcher.py'`
  — checks the Python launcher the other hooks use and that it, mise and CI
  take the Python version from `.python-version` (see below).
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_renovate_prs.py'`
  — exercises the Renovate helper with offline GitHub fixtures.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_ha_skills.py'`
  — exercises the Home Assistant skill helpers offline (blueprint checks skip without PyYAML locally; CI installs it and sets `HA_SKILLS_REQUIRE_YAML=1` so they always run).
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_sops_secrets_skill.py'`
  — checks the `sops-secrets` skill keeps its safety rules and contains only placeholder `op://` references.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_renovate_feature_radar.py'`
  — exercises the `renovate-feature-radar` helper with offline PR fixtures (range collapsing, skips, per-release notes, release-coverage and pin checks, GET-only `gh` calls).
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_untappd_exporter.py'`
  — exercises the `untappd-exporter` helper with synthetic feed pages and exports (field mapping, own-data filter, manifest, git-folder refusal).
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_release_please_config.py'`
  — checks release-please can still find and bump the version in `apm.yml`.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_apm_manifest.py'`
  — checks `apm.yml` doesn't list `ai-toolkit` as its own dependency.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_apm_overrides.py'`
  — checks vendored agents keep their `apm-overrides.json` pins.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_apm_external_skills.py'`
  — checks every locked external dependency still deploys its files.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_hook_git_env.py'`
  — runs the git-fixture tests with the `GIT_DIR` / `GIT_INDEX_FILE` a commit
  in a linked worktree exports, and checks they don't touch that repo (such a
  leak once wrote `core.bare = true` to the main checkout's config).
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_skillspector*.py'`
  — checks the SkillSpector severity gate, reviewed acceptances and report rendering.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_apm_pins.py'`
  — resolves `apm.yml` pins from local `file://` upstream fixtures for the SkillSpector scan.
- `PYTHONDONTWRITEBYTECODE=1 sh scripts/py.sh -m unittest discover -s tests -p 'test_apm_pin_review.py'`
  — renders the APM Pin Review comment from `file://` fixtures and checks the sticky-comment update with a mocked `gh`.
- `bash scripts/stage-index.sh` — regenerates `INDEX.md` / `README.md` from the
  **staged** primitives and stages only that result (unstaged README edits and
  untracked primitives stay out of the commit), so the index never drifts.

The repo's own hooks above live in [`.lefthook.toml`](/.lefthook.toml), which
also extends `.lefthook/shared.toml`. Config-sync ships that file from
`DevSecNinja/.github`: actionlint, zizmor, yamlfmt, yamllint, shellcheck, shfmt,
dprint and gitleaks on **pre-commit** (each only when matching files are
staged), cocogitto on **commit-msg** and a conflict check on **pre-push**. Don't
edit it here; turn a shared command off with `skip = true` or narrow it with
`exclude` under its name in `.lefthook.toml`.

The Python hooks run on the version in [`.python-version`](/.python-version)
(major.minor, e.g. `3.14`), which `mise install` installs (with that minor's
latest patch). [`scripts/py.sh`](/scripts/py.sh) uses mise's Python, or else
the first of `python3`, `py -3` (the Windows launcher) and `python` that is at
least that version. It skips the Microsoft Store `python3` stub and, when no
suitable Python is found, fails with a clear message that says to run
`mise install`.

`.python-version` is the only place the version lives: mise installs it
(`idiomatic_version_file_enable_tools` in `.mise.toml`), `py.sh` reads it, the
**Windows Hooks** workflow installs it with mise, the other CI jobs set it up
with `actions/setup-python`'s `python-version-file`, and
`tests/test_py_launcher.py` fails if any of them stops doing so. It holds the
**latest stable Python minor that has been out for 90 days**. Renovate dates
each minor by its x.y.0 release on [endoflife.date](https://endoflife.date/python)
and opens its own PR for a newer minor once it is 90 days old. That PR
auto-merges when CI, including the Windows hooks on the new Python, passes.
After it lands, run `mise install` to get the new Python.

### Windows

The hooks run natively on Windows: lefthook runs them with Git for Windows'
`sh`, so you don't need WSL. You need [Git for Windows](https://gitforwindows.org/)
and [mise](https://mise.jdx.dev/) (`winget install jdx.mise`); `mise install`
downloads a prebuilt Python, and `py.sh` finds it even when `python3` is the
Store stub. Clone with LF line endings
(`git config --global core.autocrlf false` or `input`) because the shell hooks
break on CRLF. The **Windows Hooks** workflow runs the same suite on
`windows-latest` for changes to hooks, scripts and tests.

Within the authorized execution scope, run the suite on demand with
`mise exec -- lefthook run pre-commit --all-files`. Do not bypass required hooks,
signing or tool denials. If hooks or filters would execute unauthorized code,
stop before committing and request scoped approval. All commits must use
1Password signing; halt if it is unavailable.

## 🛡️ Changes to external primitives

The external agents and skills in `apm.yml` (`github/awesome-copilot`,
`cloudflare/security-audit-skill`) are reviewed by the owner and never
auto-merge. A Renovate SHA bump and the follow-up
`chore: materialize APM primitives` PR both carry the `external-primitives`
label; review the `.github/agents/` and `.agents/skills/` diff in the
materialize PR before merging. Don't hand-edit a vendored primitive: put local
changes such as a model pin in `apm-overrides.json`. See "External primitives:
review gate" in [the APM guide](docs/apm.md).

## 🛡️ SkillSpector security scans

The [SkillSpector workflow](.github/workflows/skillspector.yml) runs a static
[NVIDIA SkillSpector](https://github.com/NVIDIA/SkillSpector) scan of every AI
primitive: each `.apm/skills/` and `.agents/skills/` skill (with its supporting
files), the other `.apm/` and `.agents/` primitives, `.github/agents|prompts|instructions|hooks/`,
and the hook scripts in `scripts/git-push-approval/` and `scripts/tool-guardian/`.
Add new hook script directories to `EXTRA_ROOTS` in
[`scripts/scan-skills.py`](scripts/scan-skills.py).

**Dependency bumps.** A Renovate bump only changes a pin in `apm.yml`; the
committed copies in `.github/agents/` and `.agents/skills/` change later, in the
materialize PR. So the job first runs
[`scripts/apm-pins.py materialize`](scripts/apm-pins.py), which copies the
primitives above to a temporary directory and, for each dependency whose pin
differs from `apm.lock.yaml`, replaces the committed copy with the upstream files
at that pin (fetched with git, shallow and only the pinned paths) and re-applies
`apm-overrides.json`. SkillSpector scans that copy, so the bump's new content
meets the same gate and acceptances under its deployed path. The run summary
lists the dependencies scanned this way and links their findings to the
upstream file. A pin that can't be fetched, a dependency without a `#<ref>`, a
path missing at the pin, a symlink or submodule, or a new dependency whose
deploy location is unknown fails the job. So does a PR that moves a pin and
also edits that dependency's committed files, because the scan copy would
replace the edit: move the pin and edit the files in separate PRs. Pins that
match the lock are not fetched. When the new pin changes what
SkillSpector reports, update `.github/skillspector-accepted.json` in the bump
PR; findings keep their deployed path, so the same entries cover the
materialize PR.

**When it runs.** The **Scan AI primitives** job reports on every pull request.
It builds and scans only when the PR changes `apm.yml`, `apm.lock.yaml`, any of
the paths above, or the scanner itself; otherwise it passes in seconds. That
includes materialize review PRs (`apm-sync`) and Renovate `github/awesome-copilot`
bumps (`external-primitives`). It also runs on pushes to `main`, weekly and on
demand.

**What fails the check.** Any HIGH or CRITICAL finding that isn't accepted,
scanner errors, missing or malformed reports, scope exclusions and incomplete
inspection all fail it. LOW and MEDIUM findings are reported but never block.
Scans run in a non-root, read-only container with no network, no credentials,
no LLM and bounded resources, with a three-minute timeout per target. A passing
static scan is not a safety guarantee: OSV lookups use the offline fallback.

**Where to read the report.** Findings show up as checks, not as a PR comment.

- The **Scan AI primitives** check is the severity gate described above.
- The **SkillSpector** check (Code Scanning, from the SARIF upload) annotates
  findings on the PR's changed lines. **Security > Code scanning** (tool:
  SkillSpector) holds every finding. GitHub ignores SARIF suppressions, so
  accepted findings are uploaded as `<rule>/accepted` notes without a security
  severity. They stay visible but can't trip Code Scanning's own severity
  threshold, so an accepted finding fails neither check.
- The **Actions run summary** shows counts by severity, up to 100 findings with
  file/line links, and every analysis limitation.
- The `skillspector-reports` artifact keeps raw JSON, scanner logs, `summary.json`
  and `findings.sarif` for 14 days. Reports can quote source text.

**Approving a finding.** When a HIGH/CRITICAL finding or an inspection
limitation is a reviewed false positive, add it to
[`.github/skillspector-accepted.json`](.github/skillspector-accepted.json) in the
same PR, with the `reason` you accepted it:

- For a finding, copy `path`, `rule`, `severity`, the exact `evidence` and its
  `fingerprint` (when not `null`) from `summary.json` in the
  `skillspector-reports` artifact. The fingerprint covers the full match, because
  `evidence` can be a 200-character preview. Findings inside an
  inspected archive use the `<archive>!/<member>` path that SkillSpector reports;
  their links and Code Scanning alerts point at the archive file.
- For a limitation, copy `path`, `reason_code` and its `analyzers` list (omit it
  when the limitation names no analyzers).

Each entry accepts exactly one occurrence, so a repeated finding needs one entry
per occurrence. Line numbers aren't part of the match, so unrelated edits don't
invalidate approvals. New, escalated or changed findings, and limitations that
degrade another analyzer, still block. Entries that no longer match anything
fail the check, so remove them when the content changes. Never accept a finding
just to get a green check.

**Making it a required check.** In **Settings > Rules > Rulesets**, add a status
check rule for the default branch requiring **Scan AI primitives** (source:
GitHub Actions). Because the job always reports, PRs that don't touch AI
primitives aren't left waiting. The
[Generate Index workflow](.github/workflows/generate-index.yml) only checks the
index and never pushes, so no `GITHUB_TOKEN` commit can leave a required check
pending on a new head.

**Upgrading SkillSpector.** The workflow builds the upstream Dockerfile from a
commit SHA with a `# renovate: datasource=github-tags depName=NVIDIA/SkillSpector`
comment. Building resolves upstream's Python dependencies, which aren't frozen.
Review the release notes and any new findings before merging a bump.

**Run it locally** on Linux with Docker:

```bash
git clone https://github.com/NVIDIA/SkillSpector /tmp/skillspector
git -C /tmp/skillspector checkout <sha-from-the-workflow>
docker build --tag skillspector-ci /tmp/skillspector
python3 tests/smoke-skillspector.py --output-dir /tmp/skillspector-smoke
python3 scripts/apm-pins.py materialize --output /tmp/skillspector-scan-root
python3 scripts/scan-skills.py --root /tmp/skillspector-scan-root \
  --accepted .github/skillspector-accepted.json --output-dir /tmp/skillspector-reports
python3 scripts/skillspector-report.py /tmp/skillspector-reports/summary.json --markdown /tmp/report.md \
  --pins /tmp/skillspector-scan-root/apm-pins.json
```

Use a new output directory for each run; existing reports are never reused.

## 🚀 Submission Process

1. **Fork** this repository
2. **Create** a new branch (`git checkout -b add-my-prompt`)
3. **Add** your prompt file in the correct category
4. **Commit** your changes with the configured 1Password signer
   (`git commit -S -m 'Add: [prompt name]'`). Confirm Git's effective signer
   configuration and intended signing key first; halt if 1Password is
   unavailable or the signer cannot be confirmed.
5. **Verify** the commit (`git verify-commit HEAD`) before pushing. Confirm the
   signature matches the intended key and the commit was created through the
   confirmed 1Password signer; a valid signature alone does not identify the
   signing application. Halt if verification fails or either check cannot be
   confirmed.
6. **Push** to your branch (`git push origin add-my-prompt`) only after the
   signing and verification checks succeed.
7. **Open** a Pull Request

## 📝 Pull Request Guidelines

Your PR description should include:

- Brief explanation of what the prompt does
- Why it's useful (use case)
- Any testing or validation you've done

## 🎨 Formatting Standards

- Use proper Markdown formatting
- Include code blocks for the actual prompt
- Keep lines under 100 characters when possible
- Use emoji sparingly but effectively

## ❓ Questions?

Open an issue if you:

- Need help with formatting
- Want to suggest a new category
- Have questions about prompt quality
- Need clarification on guidelines

## 🌟 Recognition

All contributors will be recognized! Your contributions help the entire community create better AI interactions.

---

**Thank you for making this collection better!** 🙏
