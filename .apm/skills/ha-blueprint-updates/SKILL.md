---
name: ha-blueprint-updates
description: Check Home Assistant automation blueprint updates (e.g. ones Spook or Repairs flag as outdated). Reports whether each upgrade is safe for the automations using it, and which new features the update brings with UI and YAML steps to apply them. Use when the user asks about blueprint updates, upgrading blueprints, or what's new in their blueprints.
targets:
  - copilot
  - claude
  - agent-skills
---

# Home Assistant blueprint updates

Produce two outputs, in this order, in one reply.

## Rules

- Read-only. Never edit the user's Home Assistant config backup (a local copy of their `/config` directory, called `CONFIG_DIR` below; ask for its path if unknown); it is a backup, not the live config. Never change live Home Assistant unless the user explicitly asks.
- The backup's `blueprints/automation/**` and `automations.yaml` represent the installed state. Mention the backup's last commit date (`git --no-pager log -1 --format=%cd`) so the user knows how fresh it is. If they already upgraded some blueprints live, the backup may lag; say so.
- Always give both UI and YAML steps for any suggested change.
- Compare input names/options only; say plainly that internal blueprint logic was not reviewed.

## Steps

1. Resolve the bundled [helper](scripts/compare_blueprints.py) relative to this installed skill's directory, not the caller's working directory; `HELPER` below is its absolute `scripts/compare_blueprints.py` path. Run the comparison in a throwaway venv (do not install into the system Python):

   ```bash
   python3 -m venv /tmp/ha-bp-venv >/dev/null && /tmp/ha-bp-venv/bin/pip install -q pyyaml \
     && /tmp/ha-bp-venv/bin/python "$HELPER" "$CONFIG_DIR"
   rm -rf /tmp/ha-bp-venv
   ```

   If PyPI is blocked, retry pip with the user's approved package mirror (`--index-url <mirror>`).

2. Optionally confirm live state with the Home Assistant MCP (e.g. `render_template` to check the affected automations are `on`, or Spook `find_usages`).

3. Skip blueprints with `same_inputs_and_options: True` and no version change unless the user named them (or Spook flagged them). Skip ones without `source_url` (custom). For `CANNOT CHECK` (e.g. a forum page or dead link), list them as "can't verify automatically".

## Output 1 — Is it safe to upgrade?

Lead with a one-sentence verdict. Then a table:

| Blueprint | Version | Automations using it |
|---|---|---|

Flag any blueprint where `removed_inputs`, `new_required_inputs`, per-automation `problems`, `changed_defaults_on_unset`, or a raised `min_ha` appear — those need action before or after upgrading. Then:

- **UI:** Spook repair → **Update blueprint**, or **Settings → Automations & scenes → Blueprints → ⋮ → Re-import blueprint**.
- **YAML:** replace the file under `/config/blueprints/automation/<author>/`, then **Developer tools → YAML → reload Automations**.
- Recommend checking safety-critical automations (leak shutoff, lighting) afterwards.

## Output 2 — What's new and how to use it

From `NEW_INPUT` / `NEW_OPTIONS` lines, a table:

| Blueprint | What's new | Worth using? |
|---|---|---|

State that new options are off by default, so behaviour is unchanged until enabled. Give a concrete recommendation tied to the user's actual automations where it helps. Then:

- **UI:** open the automation → fill in the new section → Save.
- **YAML:** **⋮ → Edit in YAML**, add the inputs under `use_blueprint: input:`, with a short example using real input keys and valid option values from the script output.

Keep the whole reply concise.
