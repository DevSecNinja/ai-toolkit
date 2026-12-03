"""Offline tests for the Home Assistant skill helpers (no network, no live HA)."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".apm" / "skills"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rr = load("release_review", SKILLS / "ha-release-review" / "scripts" / "release_review.py")

try:
    import yaml  # noqa: F401
except ImportError:
    if os.environ.get("HA_SKILLS_REQUIRE_YAML") == "1":
        raise
    cb = None
else:
    cb = load("compare_blueprints", SKILLS / "ha-blueprint-updates" / "scripts" / "compare_blueprints.py")

POST = """---
title: "2027.1: Test release"
description: "Fixture"
---

## Headline feature

A new thing.

## Backward-incompatible changes

{% details "Hue" %}
The [Hue][hue] integration changed.
{% enddetails %}

{% details "Covers" %}
The [cover](/integrations/cover) platform changed.
{% enddetails %}

{% details "Unused" %}
The [Foo][foo] integration changed.
{% enddetails %}

{% details "Authentication" %}
Long-lived tokens now expire.
{% enddetails %}

[hue]: /integrations/hue
[foo]: /integrations/foo
"""


def run_main(module, argv):
    out = io.StringIO()
    with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
        module.main()
    return out.getvalue()


class ReleaseReviewTests(unittest.TestCase):
    def test_parse_version_is_numeric_and_rejects_prereleases(self):
        self.assertGreater(rr.parse_version("2027.1.0"), rr.parse_version("2026.12.9"))
        self.assertGreater(rr.parse_version("2026.10"), rr.parse_version("2026.9.9"))
        for bad in ("2026.13.0", "2026.12.0b1", "latest"):
            with self.assertRaises(SystemExit):
                rr.parse_version(bad)

    def test_months_between_crosses_year_boundary(self):
        self.assertEqual(rr.months_between((2026, 11), (2027, 2)), [(2026, 12), (2027, 1), (2027, 2)])
        self.assertEqual(rr.months_between((2026, 11), (2026, 11)), [])

    def test_yaml_domains_reads_top_level_keys_platforms_and_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "configuration.yaml").write_text("template:\nsensor:\n  - platform: rest\n")
            (base / "integrations").mkdir()
            (base / "integrations" / "mqtt.yaml").write_text("")
            self.assertEqual(rr.yaml_domains(tmp), ({"template", "sensor", "rest", "mqtt"}, []))
        self.assertEqual(rr.yaml_domains(None), (set(), []))

    def test_yaml_domains_follows_nested_package_includes_and_reports_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "configuration.yaml").write_text(
                "homeassistant:\n  packages: !include_dir_named packages\n")
            (base / "packages" / "devices").mkdir(parents=True)
            (base / "packages" / "devices" / "garage.yaml").write_text("sensor:\n  - platform: rest\n")
            doms, gaps = rr.yaml_domains(tmp)
            self.assertTrue({"sensor", "rest"} <= doms)
            self.assertEqual(gaps, [])
            (base / "configuration.yaml").write_text("homeassistant:\n  packages: !include_dir_named missing\n")
            self.assertEqual(rr.yaml_domains(tmp)[1], ["packages: !include_dir_named missing (not found)"])

    def test_unknown_board_is_rejected_instead_of_falling_back(self):
        feed = json.dumps({"homeassistant": {"default": "2026.11.3"}})
        with patch.object(rr, "get", return_value=feed), self.assertRaises(SystemExit) as ctx:
            run_main(rr, ["release_review.py", "--installed", "2026.11.3", "--board", "typo"])
        self.assertIn("Unknown --board 'typo'", str(ctx.exception.code))

    def test_prose_improvements_and_nested_removals_are_matched(self):
        post = POST + """
### Noteworthy improvements to existing integrations

- The [SwitchBot] integration now supports garage doors. Thanks [@someone]!

### Farewell to the following

- **IBM Watson IoT Platform** has been removed.
- Removed as incompatible:
  - **CUPS**

[SwitchBot]: /integrations/switchbot
"""
        with patch.object(rr, "find_post", return_value=(7, post)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            rr.review(2027, 1, {"switchbot", "cups", "watson_iot"}, set())
        text = out.getvalue()
        self.assertIn("- [switchbot] The [SwitchBot] integration now supports garage doors.", text)
        self.assertIn("- CUPS   <-- YOU USE THIS (cups)", text)
        self.assertIn("POSSIBLY YOU (watson_iot; name-based guess)", text)

    def test_up_to_date_install_stops_before_fetching_notes(self):
        feed = json.dumps({"homeassistant": {"default": "2026.11.3"}})
        with patch.object(rr, "get", return_value=feed) as get:
            out = run_main(rr, ["release_review.py", "--installed", "2026.11.3"])
        self.assertIn("NEW_MAJOR: no (up to date)", out)
        get.assert_called_once_with(rr.VERSION_URL)

    def test_breaking_changes_are_matched_to_used_domains(self):
        feed = json.dumps({"homeassistant": {"default": "2027.1.0"}})
        with tempfile.TemporaryDirectory() as tmp:
            domains = Path(tmp) / "domains.txt"
            domains.write_text("hue,cover\nlight")
            with patch.object(rr, "get", return_value=feed), \
                    patch.object(rr, "find_post", return_value=(7, POST)):
                out = run_main(rr, ["release_review.py", "--installed", "2026.12.2",
                                    "--domains-file", str(domains)])
        self.assertIn("NEW_MAJOR: yes — 2027.1", out)
        self.assertIn("LIKELY_AFFECTS_YOU (1)", out)
        self.assertIn("#### Hue  [matched: hue]", out)
        self.assertIn("- Covers [cover]", out)
        self.assertIn("GENERAL_CHANGES (1)", out)
        self.assertIn("- Authentication: Long-lived tokens now expire.", out)
        self.assertIn("NO_MATCH (1): Unused", out)


BLUEPRINT = """blueprint:
  name: Motion light
  description: "Version: {version}"
  domain: automation
  source_url: https://github.com/example/bp/blob/main/motion.yaml
  input:
{inputs}
"""


@unittest.skipIf(cb is None, "PyYAML not installed")
class CompareBlueprintsTests(unittest.TestCase):
    def test_requires_config_dir(self):
        with self.assertRaises(SystemExit) as ctx:
            run_main(cb, ["compare_blueprints.py"])
        self.assertIn("Usage", str(ctx.exception.code))

    def test_reports_removed_option_and_new_input(self):
        old = BLUEPRINT.format(version="1.0", inputs=(
            "    mode:\n      selector:\n        select:\n          options: [a, b]\n"))
        new = BLUEPRINT.format(version="2.0", inputs=(
            "    mode:\n      selector:\n        select:\n          options: [a]\n"
            "    extra:\n      name: Extra\n      default: false\n"))
        with tempfile.TemporaryDirectory() as tmp:
            bp_dir = Path(tmp) / "blueprints" / "automation" / "example"
            bp_dir.mkdir(parents=True)
            (bp_dir / "motion.yaml").write_text(old)
            (Path(tmp) / "automations.yaml").write_text(
                "- alias: Hall\n  use_blueprint:\n    path: example/motion.yaml\n    input:\n      mode: b\n")
            with patch.object(cb, "fetch", return_value=new):
                out = run_main(cb, ["compare_blueprints.py", tmp])
        self.assertIn("version: 1.0 -> 2.0", out)
        self.assertIn("Hall: problems=[\"mode: option(s) removed ['b']\"]", out)
        self.assertIn("NEW_INPUT extra | Extra | default=False", out)

    def write_config(self, tmp, old, automation_inputs):
        bp_dir = Path(tmp) / "blueprints" / "automation" / "example"
        bp_dir.mkdir(parents=True)
        (bp_dir / "motion.yaml").write_text(old)
        (Path(tmp) / "automations.yaml").write_text(
            "- alias: Hall\n  use_blueprint:\n    path: example/motion.yaml\n    input:\n" + automation_inputs)

    def test_custom_value_selector_accepts_unlisted_value(self):
        old = BLUEPRINT.format(version="1.0", inputs=(
            "    mode:\n      selector:\n        select:\n          options: [a, b]\n"))
        new = BLUEPRINT.format(version="2.0", inputs=(
            "    mode:\n      selector:\n        select:\n          options: [a]\n          custom_value: true\n"))
        with tempfile.TemporaryDirectory() as tmp:
            self.write_config(tmp, old, "      mode: b\n")
            with patch.object(cb, "fetch", return_value=new):
                out = run_main(cb, ["compare_blueprints.py", tmp])
        self.assertIn("Hall: problems=none", out)

    def test_removed_null_default_makes_input_required(self):
        old = BLUEPRINT.format(version="1.0", inputs="    lux:\n      default: null\n    other:\n      default: 1\n")
        new = BLUEPRINT.format(version="1.0", inputs="    lux:\n      name: Lux\n    other:\n      default: 2\n")
        with tempfile.TemporaryDirectory() as tmp:
            self.write_config(tmp, old, "      unrelated: 1\n")
            with patch.object(cb, "fetch", return_value=new):
                out = run_main(cb, ["compare_blueprints.py", tmp])
        self.assertIn("now_required_inputs: ['lux']", out)
        self.assertIn("changed_defaults: ['lux', 'other']", out)
        self.assertIn("lux: required input not set", out)

    def test_malformed_upstream_is_reported_and_scan_continues(self):
        good = BLUEPRINT.format(version="1.0", inputs="    lux:\n      default: 1\n")
        with tempfile.TemporaryDirectory() as tmp:
            self.write_config(tmp, good, "      lux: 2\n")
            (Path(tmp) / "blueprints" / "automation" / "example" / "zeta.yaml").write_text(good)
            with patch.object(cb, "fetch", side_effect=["blueprint: null\n", good]):
                out = run_main(cb, ["compare_blueprints.py", tmp])
        self.assertIn("status: CANNOT CHECK", out)
        self.assertIn("[example/zeta.yaml]", out)
        self.assertIn("version: 1.0 -> 1.0", out)

    def test_fetch_rejects_non_https_urls(self):
        with self.assertRaises(ValueError):
            cb.fetch("http://example.com/bp.yaml")


if __name__ == "__main__":
    unittest.main()
