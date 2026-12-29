# Third-Party Notices

This repository bundles content from third-party projects. Each entry below is
redistributed under its own license, which is retained alongside the bundled
files. This file is a convenience index — the authoritative license text travels
with each bundled component.

## grill-me and grilling skills

- **Source:** [mattpocock/skills](https://github.com/mattpocock/skills) (`skills/productivity/grill-me/` and `skills/productivity/grilling/`, pinned in [`apm.yml`](apm.yml))
- **Copyright:** © 2026 Matt Pocock
- **License:** MIT
- **Bundled at:** [`.agents/skills/grill-me/`](.agents/skills/grill-me/) and [`.agents/skills/grilling/`](.agents/skills/grilling/)
- **License text:** [grill-me](.agents/skills/grill-me/LICENSE) and [grilling](.agents/skills/grilling/LICENSE)

APM installs both skills unmodified, including their `agents/openai.yaml` files.
The `grill-me` entry point delegates to `grilling`.

## humanizer skill

- **Source:** [blader/humanizer](https://github.com/blader/humanizer) (`skills/humanizer/`, pinned in [`apm.yml`](apm.yml))
- **Copyright:** © 2025 Siqi Chen
- **License:** MIT
- **Bundled at:** [`.agents/skills/humanizer/`](.agents/skills/humanizer/)
- **License text:** [`.agents/skills/humanizer/LICENSE`](.agents/skills/humanizer/LICENSE)

APM installs the unmodified skill subdirectory and carries the upstream license.
The toolkit's [editing safeguards](.apm/instructions/writing-style.instructions.md)
are a separate instruction.

## obsidian skill

- **Source:** [kepano/obsidian-skills](https://github.com/kepano/obsidian-skills) (the `obsidian-markdown` and `obsidian-bases` skills)
- **Copyright:** © 2026 Steph Ango (@kepano)
- **License:** MIT
- **Bundled at:** [`.apm/skills/obsidian/`](.apm/skills/obsidian/)
- **License text:** [`.apm/skills/obsidian/LICENSE`](.apm/skills/obsidian/LICENSE)

The `obsidian` skill (`SKILL.md` and its `references/`, including `BASES.md` and
`FUNCTIONS_REFERENCE.md`) is adapted from the upstream `obsidian-markdown` and
`obsidian-bases` skills and redistributed under the MIT License.

## tripit-exporter skill

- **Source:** [caseyg's "TripIt Export" skill](https://lobehub.com/skills/caseyg-caseys-claude-tripit-export)
- **Copyright:** © Casey Grippi (@caseyg)
- **License:** Personal use (see below)
- **Bundled at:** [`.apm/skills/tripit-exporter/`](.apm/skills/tripit-exporter/)
- **License text:** [`.apm/skills/tripit-exporter/LICENSE`](.apm/skills/tripit-exporter/LICENSE)

The `tripit-exporter` skill (`SKILL.md`) is adapted from Casey Grippi's upstream
`tripit-export` skill and redistributed for personal use. As the upstream author
notes: "Personal use. Skills contain hardcoded assumptions (locations, accounts,
preferences) that you'd need to adapt for your own use."

## security-audit skill

- **Source:** [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill) (`skills/security-audit/`, pinned in [`apm.yml`](apm.yml))
- **Copyright:** © 2025-2026 Cloudflare, Inc.
- **License:** MIT
- **Bundled at:** [`.agents/skills/security-audit/`](.agents/skills/security-audit/)
- **License text:** [`.agents/skills/security-audit/LICENSE`](.agents/skills/security-audit/LICENSE)

The `security-audit` skill is an APM dependency, not authored here: `apm install`
materializes it unmodified, and the committed copy is the reviewable snapshot.
