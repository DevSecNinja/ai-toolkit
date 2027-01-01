"""Tests for SkillSpector run-summary rendering and SARIF export."""

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "skillspector_report", Path(__file__).resolve().parents[1] / "scripts" / "skillspector-report.py"
)
report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report)

ENV = {
    "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "owner/repo",
    "GITHUB_SHA": "abc1234def", "GITHUB_RUN_ID": "42",
}


def finding(severity, rule="R1", accepted=None, path=".apm/skills/x/SKILL.md", line=3, title="Rule title"):
    return {
        "rule": rule, "severity": severity, "path": path, "line": line, "end_line": None,
        "title": title, "evidence": "matched text", "explanation": "Why.", "remediation": "Fix.",
        "accepted": accepted,
    }


def summary(*findings, exit_code=0, errors=(), diagnostics=(), counts=True):
    return {
        "skillspector_version": "2.13.4",
        "exit_code": exit_code,
        "scans": [{
            "target": ".apm/skills/x", "status": "PASS", "complete": True, "version": "2.13.4", "analyzer_gaps": [],
            "counts": {} if counts else None, "findings": list(findings), "diagnostics": list(diagnostics),
        }],
        "errors": list(errors),
    }


class RenderTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, ENV)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_summary_counts_orders_blocking_first_and_links_sources(self):
        data = summary(
            finding("MEDIUM", "M1"), finding("HIGH", "H1", accepted="Reviewed deny-list."),
            finding("CRITICAL", "C1", line=9), finding("LOW", "L1"), exit_code=1,
        )
        body = report.render(data, limit=10)
        self.assertTrue(body.startswith("## SkillSpector report: ❌ Blocked"))
        self.assertIn("| CRITICAL | 1 | 0 | 1 |", body)
        self.assertIn("| HIGH | 1 | 1 | 0 |", body)
        self.assertIn("| MEDIUM | 1 | - | - |", body)
        rows = [line for line in body.splitlines() if line.startswith("| CRITICAL |") or line.startswith("| HIGH |")]
        self.assertIn("**Blocking**", rows[2])
        self.assertIn("Accepted: Reviewed deny-list.", rows[3])
        self.assertTrue([line for line in body.splitlines() if line.startswith("| ")][-1].startswith("| LOW | L1"))
        self.assertIn("https://github.com/owner/repo/blob/abc1234def/.apm/skills/x/SKILL.md#L9", body)
        self.assertIn("security/code-scanning?query=is%3Aopen%20tool%3ASkillSpector)", body)
        self.assertIn("https://github.com/owner/repo/actions/runs/42", body)

    def test_untrusted_text_cannot_inject_markup_mentions_or_links(self):
        title = "<script>x</script> | ![t](u) @owner #99 it's https://evil.example WWW.evil.example\nnext"
        body = report.render(summary(finding("HIGH", title=title), exit_code=1), limit=10)
        for unsafe in ("<script>", "![t]", "@owner", "#99", "https://evil", "WWW.evil", "\nnext", "&&"):
            self.assertNotIn(unsafe, body)
        self.assertIn("&#60;script&#62;", body)
        self.assertIn("it&#39;s", body)

    def test_limits_errors_unknown_counts_and_limitations(self):
        diagnostic = {"kind": "ledger_exceptions", "reason_code": "static_parse_limit", "message": "m",
                      "path": ".apm/skills/x/SKILL.md", "line": 2, "accepted": "Reviewed."}
        data = summary(*(finding("MEDIUM", line=index + 1) for index in range(12)), exit_code=2,
                       errors=[{"target": ".apm/skills/x", "error": "Scanner exited 124."}],
                       diagnostics=[diagnostic, {**diagnostic, "accepted": None}], counts=False)
        body = report.render(data, limit=10)
        self.assertIn("⚠️ Failed", body)
        self.assertIn("Showing 10 of 12 findings", body)
        self.assertIn("Scanner exited 124.", body)
        self.assertIn("counts are unknown, not zero", body)
        self.assertIn("Analysis limitations (2)", body)
        self.assertIn("Accepted: Reviewed.", body)
        self.assertIn("Caveat, non-blocking", body)
        blocking = "| static&#95;parse&#95;limit | **Blocking** |"
        self.assertNotIn(blocking, body)
        for change in ({"complete": False}, {"analyzer_gaps": ["tool_misuse"]}):
            with self.subTest(change):
                # Any analyzer gap blocks every unaccepted limitation, whatever analyzers it names.
                scan = {**data["scans"][0], **change}
                self.assertIn(blocking, report.render({**data, "scans": [scan]}, limit=10))
        excluded = {**diagnostic, "kind": "scope_exclusions", "reason_code": "excluded", "accepted": None}
        scan = {**data["scans"][0], "diagnostics": [excluded]}
        self.assertIn("| excluded | **Blocking** |", report.render({**data, "scans": [scan]}, limit=10))

    def test_clean_report_passes(self):
        body = report.render(summary(), limit=100)
        self.assertIn("✅ Passed", body)
        self.assertNotIn("### Findings", body)

    def test_archive_members_point_at_the_archive_file(self):
        data = summary(finding("HIGH", path=".apm/skills/x/bundle.zip!/payload.sh", line=4), exit_code=1)
        body = report.render(data, limit=10)
        self.assertIn("(https://github.com/owner/repo/blob/abc1234def/.apm/skills/x/bundle.zip)", body)
        self.assertIn("payload.sh:4", body)
        result = report.build_sarif(data)["runs"][0]["results"][0]
        location = result["locations"][0]["physicalLocation"]
        self.assertEqual((location["artifactLocation"]["uri"], location["region"]),
                         (".apm/skills/x/bundle.zip", {"startLine": 1}))
        self.assertIn("Archive member: payload.sh (line 4)", result["message"]["text"])

    def test_findings_in_pinned_dependencies_link_the_scanned_upstream_file(self):
        commit = "f" * 40
        pin = {"dependency": "up/skills/skills/audit", "repository": "up/skills", "path": "skills/audit",
               "commit": commit, "locked_commit": "e" * 40, "deployed": ".agents/skills/audit", "files": 3,
               "url": f"https://github.com/up/skills/blob/{commit}/skills/audit"}
        data = summary(finding("HIGH", path=".agents/skills/audit/run.cjs", line=7),
                       finding("LOW", path=".agents/skills/auditor/SKILL.md"), exit_code=1)
        body = report.render(data, limit=10, pins=[pin])
        self.assertIn(f"(https://github.com/up/skills/blob/{commit}/skills/audit/run.cjs#L7)", body)
        self.assertIn("(https://github.com/owner/repo/blob/abc1234def/.agents/skills/auditor/SKILL.md#L3)", body)
        self.assertIn("### apm.yml pins scanned before materialize", body)
        self.assertIn(f"| `{'e' * 12}` | [{'f' * 12}]({pin['url']}) |", body)
        high, low = report.build_sarif(data, [pin])["runs"][0]["results"]
        self.assertIn(f"Scanned from up/skills/skills/audit/run.cjs at {commit}", high["message"]["text"])
        self.assertNotIn("Scanned from", low["message"]["text"])
        # An override that added lines makes scan line numbers wrong upstream: no anchor, and SARIF says so.
        pin["shifted"] = [".agents/skills/audit/run.cjs"]
        body = report.render(data, limit=10, pins=[pin])
        self.assertIn(f"(https://github.com/up/skills/blob/{commit}/skills/audit/run.cjs)", body)
        high = report.build_sarif(data, [pin])["runs"][0]["results"][0]
        self.assertIn("line numbers refer to the scanned copy", high["message"]["text"])


class SarifTests(unittest.TestCase):
    def test_sarif_has_stable_rules_encoded_uris_and_accepted_notes(self):
        data = summary(finding("HIGH", accepted="Reviewed."), finding("MEDIUM", path=".apm/a #b.md"),
                       exit_code=0)
        sarif = report.build_sarif(data)
        self.assertEqual(sarif, report.build_sarif(json.loads(json.dumps(data))))
        run = sarif["runs"][0]
        self.assertEqual(run["tool"]["driver"]["version"], "2.13.4")
        rules = {rule["id"]: rule for rule in run["tool"]["driver"]["rules"]}
        self.assertEqual(sorted(rules), ["R1/accepted", "R1/medium"])
        # Accepted findings must not trip Code Scanning's security-severity threshold.
        self.assertNotIn("security-severity", rules["R1/accepted"]["properties"])
        self.assertEqual(rules["R1/medium"]["properties"]["security-severity"], "5.0")
        high, medium = run["results"]
        self.assertEqual((high["ruleId"], high["level"]), ("R1/accepted", "note"))
        self.assertIn("Accepted HIGH finding: Reviewed.", high["message"]["text"])
        self.assertEqual(high["suppressions"][0]["justification"], "Reviewed.")
        self.assertNotIn("suppressions", medium)
        self.assertEqual(medium["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], ".apm/a%20%23b.md")
        self.assertTrue(run["invocations"][0]["executionSuccessful"])

    def test_partial_coverage_is_not_reported_as_complete(self):
        self.assertTrue(report.build_sarif(summary())["runs"][0]["properties"]["analysisComplete"])
        for change in ({"complete": False}, {"analyzer_gaps": ["tool_misuse"]}):
            with self.subTest(change):
                # An accepted limitation can pass the gate while coverage stays partial.
                data = summary()
                data["scans"][0].update(change)
                run = report.build_sarif(data)["runs"][0]
                self.assertFalse(run["properties"]["analysisComplete"])
                self.assertTrue(run["invocations"][0]["executionSuccessful"])

    def test_errors_mark_sarif_execution_unsuccessful(self):
        data = summary(finding("HIGH"), exit_code=2, errors=[{"target": "t", "error": "boom"}])
        invocation = report.build_sarif(data)["runs"][0]["invocations"][0]
        self.assertFalse(invocation["executionSuccessful"])
        self.assertEqual(invocation["exitCode"], 2)
        self.assertIn("t: boom", invocation["toolExecutionNotifications"][0]["message"]["text"])


class CliTests(unittest.TestCase):
    def test_missing_summary_fails(self):
        with tempfile.TemporaryDirectory() as temporary, patch("sys.stderr"), \
                patch("sys.argv", ["report", str(Path(temporary) / "summary.json")]):
            self.assertEqual(report.main(), 2)

    def test_cli_writes_markdown_and_sarif(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "summary.json").write_text(json.dumps(summary(finding("HIGH"), exit_code=1)))
            argv = ["report", str(directory / "summary.json"), "--markdown", str(directory / "step.md"),
                    "--sarif", str(directory / "out.sarif")]
            with patch("sys.argv", argv):
                self.assertEqual(report.main(), 0)
            self.assertIn("### Findings", (directory / "step.md").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((directory / "out.sarif").read_text())["version"], "2.1.0")


if __name__ == "__main__":
    unittest.main()
