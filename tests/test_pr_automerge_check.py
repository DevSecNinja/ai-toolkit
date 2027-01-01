"""Offline tests for the pr-automerge-check helper (recorded fixtures, no network, no gh)."""

import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / ".apm" / "skills" / "pr-automerge-check" / "scripts" / "pr_automerge_check.py"
FIXTURES = ROOT / "tests" / "fixtures" / "pr-automerge-check"
SPEC = importlib.util.spec_from_file_location("pr_automerge_check", HELPER)
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)

# Recorded read-only on 30 Dec 2026, trimmed: lovelace-ovapi#83, worldtime#57 (after its rerun),
# travel-prep#124 and scratchpad#139 (private, rollup holds only renovate/stability-days).
LIVE = json.loads((FIXTURES / "live-samples.json").read_text(encoding="utf-8"))


def item(number):
    return copy.deepcopy(next(i for i in LIVE["items"] if i["pr"]["number"] == number))


def contexts(it):
    return it["pr"]["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"]


def set_contexts(it, nodes):
    rollup = it["pr"]["commits"]["nodes"][0]["commit"]["statusCheckRollup"]
    rollup["contexts"] = {"totalCount": len(nodes), "nodes": nodes}


def run(it, name):
    return next(n for n in contexts(it) if n.get("name") == name)


def verdict(it, mend=None):
    return check.classify(check.normalise(it), mend)


def fixed_lovelace():
    """lovelace-ovapi#83 with the F10 rename applied, so later rules get a turn."""
    it = item(83)
    for rule in it["rules"]:
        for req in (rule.get("parameters") or {}).get("required_status_checks") or []:
            req["context"] = req["context"].replace("24.21.0", "24.24.0")
    it["pr"]["mergeStateStatus"] = "CLEAN"
    return it


def related(number, title, labels=(), author="renovate"):
    return {"number": number, "title": title, "headRefName": "x", "createdAt": "2026-12-01T00:00:00Z",
            "author": {"login": author}, "autoMergeRequest": None,
            "labels": {"nodes": [{"name": label} for label in labels]}}


class LiveSamples(unittest.TestCase):
    def test_versioned_required_check_never_arrives(self):
        result = verdict(item(83))
        self.assertEqual(result["verdict"], check.BLOCKED)
        root = result["root_cause"]
        self.assertEqual(root["id"], "F10")
        self.assertIn("(24.21.0)", root["summary"])
        self.assertIn("head reports: `Frontend / offline verification (24.24.0)`", root["evidence"])
        self.assertIn("repo-steward ruleset", root["fix_owner"])

    def test_green_pr_without_required_checks_is_blocked(self):
        for number in (124, 57):
            result = verdict(item(number))
            self.assertEqual(result["verdict"], check.BLOCKED)
            self.assertEqual(result["root_cause"]["id"], "F2")
            self.assertIn("autoMergeRequest = null", " ".join(result["root_cause"]["evidence"]))

    def test_cancelled_check_before_rerun(self):
        it = item(57)
        build = run(it, "Build and validate site")
        build["conclusion"] = "CANCELLED"
        build["checkSuite"]["workflowRun"]["databaseId"] = 52582939368
        result = verdict(it)
        self.assertEqual(result["root_cause"]["id"], "F13")
        self.assertIn("`Build and validate site` = CANCELLED (run 52582939368)", result["root_cause"]["evidence"])
        self.assertIn("gh run rerun", result["root_cause"]["fix"])
        self.assertIn("F2", [f["id"] for f in result["also"]])

    def test_superseded_cancelled_run_still_counts_without_auto_merge(self):
        it = item(57)
        older = copy.deepcopy(run(it, "Build and validate site"))
        older.update(conclusion="CANCELLED", startedAt="2000-01-01T00:00:00Z")
        contexts(it).append(older)
        self.assertEqual(verdict(it)["root_cause"]["id"], "F13")

    def test_private_repo_with_only_renovate_status_means_no_ci(self):
        result = verdict(item(139))
        self.assertEqual(result["verdict"], check.HUMAN)
        self.assertEqual(result["root_cause"]["id"], "F16")
        self.assertIn("No CI ran", result["root_cause"]["summary"])
        self.assertIn("`renovate/stability-days`", result["root_cause"]["evidence"][0])
        self.assertIn("never merges", result["local_review"][-1])
        self.assertTrue(any("upstream release notes" in step for step in result["local_review"]))


class Rules(unittest.TestCase):
    def test_public_pr_with_only_renovate_statuses_needs_human(self):
        it = item(124)
        set_contexts(it, [n for n in contexts(it) if n.get("context", "").startswith("renovate/")])
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.HUMAN, "F16"))
        self.assertNotIn("local_review", result)

    def test_billing_annotation(self):
        it = item(124)
        run(it, "Lint & test")["annotations"] = {"nodes": [{"message": "The job was not started because recent "
                                                           "account payments have failed or your spending limit "
                                                           "needs to be increased."}]}
        self.assertEqual(verdict(it)["root_cause"]["id"], "F8")

    def test_private_tool_manager_bump_gets_cold_install_step(self):
        it = item(139)
        it["pr"]["title"] = "build(github-release): update jdx/mise to v2026.12.9"
        steps = verdict(it)["local_review"]
        self.assertTrue(any("cold-install" in step and "$HOME/.cache" in step for step in steps))

    def test_group_automerge_disabled_despite_title(self):
        it = item(124)
        it["pr"]["body"] = it["pr"]["body"].replace(
            "**Automerge**: Enabled.", "**Automerge**: Disabled by config. Please merge this manually.")
        it["pr"]["title"] += " [automerge]"
        result = verdict(it)
        root = result["root_cause"]
        self.assertEqual((result["verdict"], root["id"]), (check.HUMAN, "F1"))
        self.assertIn("groupName: null", root["fix"])
        self.assertTrue(any("[automerge]" in e for e in root["evidence"]))

    def test_policy_manual_major_is_not_f1_and_outranks_no_ci(self):
        it = item(124)
        pr = it["pr"]
        pr.update(title="ci(github-tag): update tag devsecninja/.github to v6", headRefName="renovate/devsecninja-.github-6.x")
        pr["labels"] = {"nodes": [{"name": "merge: manual"}, {"name": "type/major"}]}
        pr["body"] = ("| [DevSecNinja/.github] | `v5.4.0` → `v6.3.0` |\n\n"
                      "🚦 **Automerge**: Disabled by config. Please merge this manually once you are satisfied.\n")
        set_contexts(it, [n for n in contexts(it) if n.get("context") == "renovate/stability-days"])
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.POLICY, "POLICY"))
        self.assertIn("major update", result["root_cause"]["summary"])
        self.assertEqual([f["id"] for f in result["also"]], ["F16"])

    def test_policy_manual_single_update_and_onboarding(self):
        it = item(139)
        it["pr"]["body"] = it["pr"]["body"].replace("**Automerge**: Enabled.", "**Automerge**: Disabled by config.")
        result = verdict(it)
        self.assertEqual(result["verdict"], check.POLICY)
        self.assertIn("manual-only rule", result["root_cause"]["summary"])
        self.assertIn("local_review", result)
        onboarding = item(124)
        onboarding["pr"].update(title="chore: Configure Renovate", headRefName="renovate/configure", body="Welcome!")
        self.assertEqual(verdict(onboarding)["verdict"], check.POLICY)

    def test_no_ci_evidence_shows_head_push_time(self):
        it = item(124)
        set_contexts(it, [])
        it["pr"]["commits"]["nodes"][0]["commit"]["committedDate"] = "2026-12-23T06:54:18Z"
        root = verdict(it)["root_cause"]
        self.assertEqual(root["id"], "F16")
        self.assertIn("head pushed 2026-12-23T06:54:18Z", root["evidence"])
        self.assertIn("rebase/retry checkbox", root["fix"])

    def test_mend_log_decides_automerge(self):
        log = "\n".join(json.dumps(r) for r in (
            {"level": 20, "msg": "PR is not configured for automerge", "branch": "renovate/all-non-major"},
            {"level": 40, "msg": "Could not determine new digest for update.", "packageName": "jdx/mise",
             "newValue": "2026.12.9", "suggestedValue": "v2026.12.9"},
            {"level": 30, "msg": "Some release(s) did not have a releaseTimestamp"},
        ))
        records = check.parse_mend_log(json.dumps({"id": 1, "logs": log}))
        mend = check.mend_signals(records, "renovate/all-non-major")
        result = verdict(item(124), mend)
        self.assertEqual(result["root_cause"]["id"], "F1")
        self.assertIn("Mend log: PR is not configured for automerge", result["root_cause"]["evidence"])
        self.assertEqual({n["id"] for n in result["notes"]} & {"F4", "F9"}, {"F4", "F9"})

    def test_mend_log_native_automerge_refused(self):
        records = check.parse_mend_log(json.dumps({
            "msg": "GitHub-native automerge: fail", "branch": "renovate/all-non-major",
            "errors": [{"message": "Pull request Branch does not have required protected branch rules"}]}))
        self.assertEqual(check.mend_signals(records, "renovate/all-non-major")[0][0], "F2")
        self.assertEqual(check.mend_signals(records, "renovate/other"), [])

    def test_auto_merge_off_in_settings(self):
        it = item(124)
        it["pr"]["repository"]["autoMergeAllowed"] = False
        result = verdict(it)
        self.assertEqual(result["root_cause"]["id"], "F3")
        self.assertIn("--enable-auto-merge", result["root_cause"]["fix"])

    def test_required_check_from_path_filtered_workflow(self):
        it = fixed_lovelace()
        it["rules"][2]["parameters"]["required_status_checks"].append({"context": "Backend tests"})
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.BLOCKED, "F14"))

    def test_armed_merges_despite_red_non_required_check(self):
        it = fixed_lovelace()
        run(it, "lint / ruff")["conclusion"] = "FAILURE"
        it["pr"]["mergeStateStatus"] = "UNSTABLE"
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "ARMED"))
        self.assertTrue(any(n["id"] == "F14" and "lint / ruff" in n["text"] for n in result["notes"]))

    def test_armed_waits_for_pending_required_check(self):
        it = fixed_lovelace()
        run(it, "Version and runtime contracts")["status"] = "IN_PROGRESS"
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "PENDING"))

    def test_unresolved_threads_block_when_required(self):
        it = fixed_lovelace()
        it["pr"]["reviewThreads"] = {"totalCount": 1, "nodes": [{"isResolved": False, "isOutdated": False}]}
        it["pr"]["mergeStateStatus"] = "BLOCKED"
        self.assertEqual(verdict(it)["root_cause"]["id"], "THREADS")

    def test_config_sync_pr_gates_central_bump(self):
        it = item(124)
        it["pr"]["body"] += "| [DevSecNinja/.github] | `v6.2.0` → `v6.3.0` |\n"
        run(it, "lint / shellcheck")["conclusion"] = "FAILURE"
        it["related"] = [related(77, "chore: sync config files from central repo", ["config-sync"],
                                 author="devsecninja-automation")]
        result = verdict(it)
        self.assertEqual(result["root_cause"]["id"], "F11")
        self.assertIn("#77", result["root_cause"]["fix"])

    def test_config_sync_only_explains_central_lint_failures(self):
        it = item(124)
        it["pr"]["body"] += "| [DevSecNinja/.github] | `v6.2.0` → `v6.3.0` |\n"
        run(it, "Lint & test")["conclusion"] = "FAILURE"
        it["related"] = [related(77, "chore: sync config files from central repo", ["config-sync"],
                                 author="devsecninja-automation")]
        self.assertEqual(verdict(it)["root_cause"]["id"], "CHECKS")

    def test_setup_failure_points_at_pending_major(self):
        it = item(124)
        lint = run(it, "Lint & test")
        lint["conclusion"] = "FAILURE"
        lint["annotations"] = {"nodes": [{"message": "Unable to locate executable file: unzip"}]}
        it["related"] = [related(271, "ci(github-action): update jdx/mise-action action to v5", ["type/major"])]
        result = verdict(it)
        self.assertEqual(result["root_cause"]["id"], "F15")
        self.assertIn("open major #271: ci(github-action): update jdx/mise-action action to v5",
                      result["root_cause"]["evidence"])

    def test_artifact_errors(self):
        for text, rule in (("apm.lock.yaml: no trustworthy local deployment baseline", "F5"),
                           ("npm error code EALLOWREMOTE", "F6")):
            it = item(124)
            contexts(it).append({"__typename": "StatusContext", "context": "renovate/artifacts", "state": "FAILURE",
                                 "createdAt": "2026-12-30T00:00:00Z"})
            it["pr"]["comments"] = {"nodes": [{"author": {"login": "renovate"},
                                               "body": f"### ⚠️ Artifact update problem\n{text}"}]}
            self.assertEqual(verdict(it)["root_cause"]["id"], rule)

    def test_human_config_sync_pr_without_auto_merge(self):
        it = item(124)
        it["pr"]["author"] = {"login": "devsecninja-automation"}
        it["pr"]["title"] = "chore: sync config files from central repo"
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.HUMAN, "F11"))

    def test_draft_and_closed(self):
        it = item(124)
        it["pr"]["isDraft"] = True
        self.assertEqual(verdict(it)["root_cause"]["id"], "DRAFT")
        it["pr"]["state"] = "MERGED"
        self.assertEqual(verdict(it)["verdict"], check.NOT_OPEN)


class ReviewFixes(unittest.TestCase):
    """Regressions from the first Copilot review of #341."""

    def test_truncated_evidence_is_partial_and_incomplete(self):
        it = fixed_lovelace()
        it["pr"]["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["totalCount"] = 250
        self.assertEqual(verdict(it)["root_cause"]["id"], "PARTIAL")
        report = check.evaluate({"schema": 1, "items": [it]})
        self.assertFalse(report["complete"])

    def test_required_check_pinned_to_an_app_ignores_other_apps(self):
        it = fixed_lovelace()
        gha = run(it, "Version and runtime contracts")
        gha.update(conclusion="FAILURE", startedAt="2026-12-01T00:00:00Z")
        gha["checkSuite"]["app"] = {"databaseId": 15368}
        other = copy.deepcopy(gha)
        other.update(conclusion="SUCCESS", startedAt="2026-12-02T00:00:00Z")
        other["checkSuite"] = {"app": {"databaseId": 999}, "workflowRun": None}
        contexts(it).append(other)
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.BLOCKED, "CHECKS"))

    def test_skipped_runs_and_renovate_only_required_checks_are_not_ci(self):
        it = item(124)
        for node in contexts(it):
            if node.get("__typename") == "CheckRun":
                node["conclusion"] = "SKIPPED"
        self.assertEqual(verdict(it)["root_cause"]["id"], "F16")
        it = item(124)
        set_contexts(it, [n for n in contexts(it) if n.get("context") == "renovate/stability-days"])
        it["rules"].append({"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "renovate/stability-days"}]}})
        self.assertEqual(verdict(it)["root_cause"]["id"], "F16")

    def test_unknown_marker_is_not_treated_as_enabled(self):
        it = item(124)
        it["pr"]["body"] = it["pr"]["body"].replace("🚦 **Automerge**: Enabled.", "")
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.HUMAN, "UNKNOWN_MARKER"))

    def test_stale_copilot_billing_review_is_not_current_evidence(self):
        it = item(124)
        it["pr"]["reviews"] = {"nodes": [{"author": {"login": "copilot-pull-request-reviewer"}, "state": "COMMENTED",
                                          "body": "The job was not started because recent account payments have "
                                                  "failed.", "commit": {"oid": "0" * 40}}]}
        self.assertEqual(verdict(it)["root_cause"]["id"], "F2")

    def test_live_auto_merge_request_overrides_manual_config(self):
        it = fixed_lovelace()
        it["pr"]["title"] = "ci(github-tag): update tag devsecninja/.github to v6"
        it["pr"]["labels"] = {"nodes": [{"name": "type/major"}]}
        it["pr"]["body"] = it["pr"]["body"].replace("**Automerge**: Enabled.", "**Automerge**: Disabled by config.")
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "ARMED"))
        self.assertIn("POLICY", [n["id"] for n in result["notes"]])

    def test_release_note_tables_do_not_make_a_group(self):
        it = item(139)
        it["pr"]["body"] = it["pr"]["body"].replace("**Automerge**: Enabled.", "**Automerge**: Disabled by config.")
        it["pr"]["body"] += ("\n### Release Notes\n\n| Benchmark | Before → After |\n|---|---|\n"
                             "| startup | 10ms → 8ms |\n| install | 5s → 4s |\n")
        facts = check.normalise(it)
        self.assertEqual((facts["renovate"]["updates"], facts["renovate"]["group"]), (1, False))
        self.assertEqual(check.classify(facts)["verdict"], check.POLICY)
        lock = ("This PR contains the following updates:\n\n| Update | Change |\n|---|---|\n"
                "| lockFileMaintenance | All locks refreshed |\n")
        self.assertEqual(check.update_rows(lock), 1, "rows without an arrow still count")

    def test_head_mismatch_marks_scan_incomplete(self):
        it = item(124)
        it["pr"]["commits"]["nodes"][0]["commit"]["oid"] = "f" * 40
        self.assertEqual(verdict(it)["root_cause"]["id"], "PARTIAL")
        self.assertFalse(check.evaluate({"schema": 1, "items": [it]})["complete"])

    def test_every_ruleset_pin_on_a_shared_context_counts(self):
        it = fixed_lovelace()
        it["rules"].append({"type": "required_status_checks", "parameters": {"required_status_checks": [
            {"context": "Version and runtime contracts", "integration_id": None}]}})
        it["rules"][2]["parameters"]["required_status_checks"] = [
            c for c in it["rules"][2]["parameters"]["required_status_checks"]
            if c["context"] != "Version and runtime contracts"]
        it["rules"].append({"type": "required_status_checks", "parameters": {"required_status_checks": [
            {"context": "Version and runtime contracts", "integration_id": 15368}]}})
        gha = run(it, "Version and runtime contracts")
        gha.update(conclusion="FAILURE", startedAt="2026-12-01T00:00:00Z")
        gha["checkSuite"]["app"] = {"databaseId": 15368}
        other = copy.deepcopy(gha)
        other.update(conclusion="SUCCESS", startedAt="2026-12-02T00:00:00Z")
        other["checkSuite"] = {"app": {"databaseId": 999}, "workflowRun": None}
        contexts(it).append(other)
        self.assertEqual(verdict(it)["root_cause"]["id"], "CHECKS")

    def test_pending_flags_a_versioned_required_check_not_reported_yet(self):
        it = item(83)
        set_contexts(it, [n for n in contexts(it) if "(24.24.0)" not in (n.get("name") or "")])
        run(it, "Version and runtime contracts")["status"] = "IN_PROGRESS"
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "PENDING"))
        self.assertTrue(any("(24.21.0)" in e and "F10" in e for e in result["root_cause"]["evidence"]))

    def test_archived_repository_blocks(self):
        it = item(124)
        it["pr"]["repository"]["isArchived"] = True
        self.assertEqual(verdict(it)["root_cause"]["id"], "ARCHIVED")

    def test_rerun_billing_failure_is_history(self):
        it = item(124)
        old = copy.deepcopy(run(it, "Lint & test"))
        old.update(conclusion="FAILURE", startedAt="2000-01-01T00:00:00Z",
                   annotations={"nodes": [{"message": "recent account payments have failed"}]})
        contexts(it).append(old)
        self.assertEqual(verdict(it)["root_cause"]["id"], "F2")

    def test_mend_automerge_failure_is_not_hidden_by_clean_state(self):
        it = fixed_lovelace()
        it["pr"]["autoMergeRequest"] = None
        mend = [("AUTOMERGE_FAIL", "Resource not accessible by integration")]
        result = verdict(it, mend)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.HUMAN, "UNARMED"))
        self.assertIn("Mend log: Resource not accessible by integration", result["root_cause"]["evidence"])

    def test_review_required_without_approval_count(self):
        it = fixed_lovelace()
        it["pr"]["reviewDecision"] = "REVIEW_REQUIRED"
        run(it, "Version and runtime contracts")["status"] = "IN_PROGRESS"
        self.assertEqual(verdict(it)["root_cause"]["id"], "APPROVAL")


def armed_major(it):
    it["pr"]["title"] = "ci(github-tag): update tag devsecninja/.github to v6"
    it["pr"]["labels"] = {"nodes": [{"name": "type/major"}]}
    it["pr"]["body"] = it["pr"]["body"].replace("**Automerge**: Enabled.", "**Automerge**: Disabled by config.")
    return it


def pin(it, context, apps):
    for rule in it["rules"]:
        reqs = (rule.get("parameters") or {}).get("required_status_checks")
        if reqs:
            reqs[:] = [c for c in reqs if c["context"] != context]
    it["rules"].append({"type": "required_status_checks", "parameters": {"required_status_checks": [
        {"context": context, "integration_id": app} for app in apps]}})


class SecondReview(unittest.TestCase):
    """Regressions from the Copilot and CodeRabbit reviews of 930f0d9."""

    def test_merge_queue_is_handled_by_github(self):
        it = armed_major(fixed_lovelace())
        it["pr"]["autoMergeRequest"] = None
        it["pr"]["isInMergeQueue"] = True
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "QUEUED"))

    def test_previous_merge_safeguard_is_not_f1(self):
        it = item(124)
        it["pr"]["body"] = it["pr"]["body"].replace(
            "**Automerge**: Enabled.", "**Automerge**: Disabled because a matching PR was automerged previously.")
        self.assertEqual(verdict(it)["root_cause"]["id"], "PREV_MERGED")

    def test_artifact_errors_only_count_for_their_branch(self):
        records = [{"msg": "artifact update failed", "branch": "renovate/other", "detail": "EALLOWREMOTE"},
                   {"msg": "artifact update failed", "branch": "renovate/all-non-major", "detail": "EALLOWREMOTE"}]
        self.assertEqual(check.mend_signals(records[:1], "renovate/all-non-major"), [])
        self.assertEqual(check.mend_signals(records, "renovate/all-non-major")[0][0], "F6")

    def test_failure_outranks_pending_whatever_the_rule_order(self):
        for apps in ([15368, 999], [999, 15368]):
            it = fixed_lovelace()
            pin(it, "Version and runtime contracts", apps)
            gha = run(it, "Version and runtime contracts")
            gha.update(status="IN_PROGRESS", conclusion=None)
            gha["checkSuite"]["app"] = {"databaseId": 15368}
            other = copy.deepcopy(gha)
            other.update(status="COMPLETED", conclusion="FAILURE")
            other["checkSuite"] = {"app": {"databaseId": 999}, "workflowRun": None}
            contexts(it).append(other)
            self.assertEqual(verdict(it)["root_cause"]["id"], "CHECKS", apps)

    def test_reported_failure_counts_while_another_pin_is_missing(self):
        it = fixed_lovelace()
        pin(it, "Version and runtime contracts", [15368, 999])
        gha = run(it, "Version and runtime contracts")
        gha["conclusion"] = "FAILURE"
        gha["checkSuite"]["app"] = {"databaseId": 15368}
        run(it, "lint / ruff")["status"] = "IN_PROGRESS"
        self.assertEqual(verdict(it)["root_cause"]["id"], "CHECKS")

    def test_missing_required_context_while_checks_run_is_pending(self):
        it = fixed_lovelace()
        set_contexts(it, [n for n in contexts(it) if n.get("name") != "Version and runtime contracts"])
        run(it, "lint / ruff")["status"] = "IN_PROGRESS"
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "PENDING"))
        self.assertTrue(any("Version and runtime contracts" in e for e in result["root_cause"]["evidence"]))

    def test_queued_rerun_is_newer_than_a_finished_run(self):
        it = fixed_lovelace()
        rerun = copy.deepcopy(run(it, "Version and runtime contracts"))
        rerun.update(status="QUEUED", conclusion=None, startedAt=None, completedAt=None)
        run(it, "Version and runtime contracts")["conclusion"] = "FAILURE"
        contexts(it).append(rerun)
        self.assertEqual(verdict(it)["root_cause"]["id"], "PENDING")

    def test_billing_on_a_non_required_job_does_not_block_an_armed_pr(self):
        it = fixed_lovelace()
        run(it, "lint / ruff")["annotations"] = {"nodes": [{"message": "recent account payments have failed"}]}
        self.assertEqual(verdict(it)["root_cause"]["id"], "ARMED")

    def test_required_reviews_also_qualify_for_auto_merge(self):
        it = item(124)
        it["rules"].append({"type": "pull_request", "parameters": {"required_approving_review_count": 1}})
        it["pr"]["reviewDecision"] = "APPROVED"
        self.assertEqual(verdict(it)["root_cause"]["id"], "FALLBACK")

    def test_mend_modified_refusal_blocks_fallback(self):
        it = item(124)
        it["rules"].append({"type": "pull_request", "parameters": {"required_approving_review_count": 1}})
        it["pr"]["reviewDecision"] = "APPROVED"
        records = [{"msg": "PR is ready for automerge but has been modified", "branch": "renovate/all-non-major"}]
        result = verdict(it, check.mend_signals(records, "renovate/all-non-major"))
        self.assertEqual(result["root_cause"]["id"], "UNARMED")

    def test_unreadable_rules_or_open_prs_are_partial(self):
        for key, value in (("rules", None), ("related_error", "HTTP 502")):
            it = item(124)
            it[key] = value
            if key == "rules":
                it["rules_error"] = "HTTP 404"
            self.assertEqual(verdict(it)["root_cause"]["id"], "PARTIAL", key)

    def test_bot_style_renovate_logins(self):
        self.assertEqual(check.parse_login("my-renovate[bot]"), "my-renovate[bot]")
        self.assertTrue(check.is_renovate("my-renovate", ("my-renovate[bot]",)))
        self.assertTrue(check.is_renovate("renovate", ("app/renovate",)))


class ThirdReview(unittest.TestCase):
    """Regressions from the Copilot review of 019ea42."""

    def test_pinned_app_run_decides_over_a_newer_status(self):
        it = fixed_lovelace()
        pin(it, "Version and runtime contracts", [15368])
        gha = run(it, "Version and runtime contracts")
        gha.update(conclusion="FAILURE", startedAt="2026-12-01T00:00:00Z")
        gha["checkSuite"]["app"] = {"databaseId": 15368}
        contexts(it).append({"__typename": "StatusContext", "context": "Version and runtime contracts",
                             "state": "SUCCESS", "createdAt": "2026-12-02T00:00:00Z"})
        self.assertEqual(verdict(it)["root_cause"]["id"], "CHECKS")

    def test_unpinned_name_needs_every_source_to_pass(self):
        it = fixed_lovelace()
        pin(it, "Version and runtime contracts", [None])
        run(it, "Version and runtime contracts").update(conclusion="FAILURE", startedAt="2026-12-01T00:00:00Z")
        contexts(it).append({"__typename": "StatusContext", "context": "Version and runtime contracts",
                             "state": "SUCCESS", "createdAt": "2026-12-02T00:00:00Z"})
        self.assertEqual(verdict(it)["root_cause"]["id"], "CHECKS")

    def test_classic_protection_keeps_app_pins(self):
        it = fixed_lovelace()
        for rule in it["rules"]:
            reqs = (rule.get("parameters") or {}).get("required_status_checks")
            if reqs:
                reqs[:] = [c for c in reqs if c["context"] != "Version and runtime contracts"]
        it["pr"]["baseRef"] = {"branchProtectionRule": {"requiresStatusChecks": True, "requiredStatusChecks": [
            {"context": "Version and runtime contracts", "app": {"databaseId": 15368}}]}}
        gha = run(it, "Version and runtime contracts")
        gha["checkSuite"]["app"] = {"databaseId": 15368}
        other = copy.deepcopy(gha)
        other.update(conclusion="FAILURE", startedAt="2026-12-30T00:00:00Z")
        other["checkSuite"] = {"app": {"databaseId": 999}, "workflowRun": None}
        contexts(it).append(other)
        self.assertEqual(verdict(it)["root_cause"]["id"], "ARMED")

    def test_explicit_app_login_searches_as_an_app(self):
        self.assertEqual(check.search_authors(("app/my-renovate", "renovate", "someone")),
                         ["app/my-renovate", "app/renovate", "someone"])

    def test_failed_rules_read_stays_partial_with_classic_protection(self):
        it = item(124)
        it["rules"], it["rules_error"] = None, "HTTP 500"
        it["pr"]["baseRef"] = {"branchProtectionRule": {"requiresStatusChecks": False}}
        self.assertEqual(verdict(it)["root_cause"]["id"], "PARTIAL")

    def test_armed_with_only_required_reviews_ignores_optional_failures(self):
        it = fixed_lovelace()
        it["rules"] = [r for r in it["rules"] if r["type"] != "required_status_checks"]
        it["rules"].append({"type": "pull_request", "parameters": {"required_approving_review_count": 1}})
        it["pr"]["reviewDecision"] = "APPROVED"
        run(it, "lint / ruff")["conclusion"] = "FAILURE"
        self.assertEqual(verdict(it)["root_cause"]["id"], "ARMED")

    def test_queued_without_auto_merge_request_is_queued(self):
        it = item(124)
        it["pr"].update(isInMergeQueue=True, mergeStateStatus="BLOCKED", autoMergeRequest=None)
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "QUEUED"))

    def test_off_schedule_is_a_scheduled_wait(self):
        it = item(124)
        it["rules"].append({"type": "pull_request", "parameters": {"required_approving_review_count": 1}})
        it["pr"]["reviewDecision"] = "APPROVED"
        records = [{"msg": "PR automerge is off schedule", "branch": "renovate/all-non-major"}]
        result = verdict(it, check.mend_signals(records, "renovate/all-non-major"))
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "SCHEDULED"))


class FourthReview(unittest.TestCase):
    """Regressions from the Copilot and CodeRabbit reviews of 95a2b79."""

    def status(self, context, state, app_login, created="2026-12-30T00:00:00Z"):
        return {"__typename": "StatusContext", "context": context, "state": state, "createdAt": created,
                "creator": {"__typename": "Bot", "login": app_login}}

    def test_status_from_another_app_does_not_satisfy_a_pin(self):
        it = fixed_lovelace()
        it["status_apps"] = {"renovate": 2740, "other": 999}
        pin(it, "renovate/stability-days", [2740])
        set_contexts(it, [n for n in contexts(it) if n.get("context") != "renovate/stability-days"]
                     + [self.status("renovate/stability-days", "SUCCESS", "other")])
        self.assertIsNone(check.required_run(check.normalise(it), "renovate/stability-days"))
        set_contexts(it, contexts(it) + [self.status("renovate/stability-days", "SUCCESS", "renovate",
                                                     "2026-12-29T00:00:00Z")])
        facts = check.normalise(it)
        self.assertEqual(check.required_run(facts, "renovate/stability-days")["app"], 2740)
        self.assertEqual(check.classify(facts)["root_cause"]["id"], "ARMED")

    def test_workflow_dispatch_runs_do_not_decide_required_checks(self):
        it = fixed_lovelace()
        gha = run(it, "Version and runtime contracts")
        gha.update(conclusion="FAILURE", startedAt="2026-12-01T00:00:00Z")
        manual = copy.deepcopy(gha)
        manual.update(conclusion="SUCCESS", startedAt="2026-12-02T00:00:00Z")
        manual["checkSuite"]["workflowRun"] = dict(manual["checkSuite"]["workflowRun"], event="workflow_dispatch")
        contexts(it).append(manual)
        self.assertEqual(verdict(it)["root_cause"]["id"], "CHECKS")

    def test_armed_pr_with_unknown_merge_state_is_not_a_promise(self):
        it = fixed_lovelace()
        it["pr"]["mergeStateStatus"] = "UNKNOWN"
        run(it, "Version and runtime contracts")["status"] = "IN_PROGRESS"
        self.assertEqual(verdict(it)["root_cause"]["id"], "STATE_UNKNOWN")
        it["pr"]["isInMergeQueue"] = True
        self.assertNotEqual(verdict(it)["root_cause"]["id"], "STATE_UNKNOWN")

    def test_modified_refusal_without_a_marker_is_unarmed(self):
        it = item(124)
        it["pr"]["body"] = it["pr"]["body"].replace("🚦 **Automerge**: Enabled.", "")
        it["rules"].append({"type": "pull_request", "parameters": {"required_approving_review_count": 1}})
        it["pr"]["reviewDecision"] = "APPROVED"
        mend = check.mend_signals([{"msg": "PR is ready for automerge but has been modified",
                                    "branch": "renovate/all-non-major"}], "renovate/all-non-major")
        self.assertEqual(verdict(it, mend)["root_cause"]["id"], "UNARMED")

    def test_live_settings_outrank_an_old_mend_refusal(self):
        it = item(124)
        mend = [("F3", "GitHub-native automerge: not enabled in repo settings")]
        self.assertNotIn("F3", [f["id"] for f in [verdict(it, mend)["root_cause"]] + verdict(it, mend)["also"]])

    def test_source_note_covers_every_pin(self):
        for apps in ([15368, 999], [999, 15368]):
            it = fixed_lovelace()
            pin(it, "Version and runtime contracts", apps)
            run(it, "Version and runtime contracts")["checkSuite"]["app"] = {"databaseId": 15368}
            fallback = copy.deepcopy(run(it, "Version and runtime contracts"))
            fallback["checkSuite"] = {"app": None, "workflowRun": {"databaseId": 1}}
            contexts(it).append(fallback)
            notes = [n["text"] for n in verdict(it)["notes"] if n["id"] == "SOURCE"]
            self.assertTrue(notes and "Version and runtime contracts" in notes[0], apps)


class FifthReview(unittest.TestCase):
    """Regressions from the Copilot review of fd55ee3."""

    def test_superseded_pending_run_does_not_hide_a_missing_required_check(self):
        it = fixed_lovelace()
        set_contexts(it, [n for n in contexts(it) if n.get("name") != "Version and runtime contracts"])
        older = copy.deepcopy(run(it, "lint / ruff"))
        older.update(status="IN_PROGRESS", conclusion=None, startedAt="2000-01-01T00:00:00Z")
        contexts(it).append(older)
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.BLOCKED, "F14"))

    def test_queued_pr_is_not_blocked_by_its_head_checks(self):
        it = fixed_lovelace()
        it["pr"].update(isInMergeQueue=True, mergeQueueEntry={"state": "AWAITING_CHECKS", "position": 1})
        run(it, "Version and runtime contracts")["conclusion"] = "FAILURE"
        run(it, "lint / ruff")["conclusion"] = "CANCELLED"
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.WILL, "QUEUED"))
        self.assertIn("mergeQueueEntry.state = AWAITING_CHECKS", result["root_cause"]["evidence"])
        self.assertIn("QUEUE", [n["id"] for n in result["notes"]])

    def test_unmergeable_queue_entry_is_blocked(self):
        it = fixed_lovelace()
        it["pr"].update(isInMergeQueue=True, mergeQueueEntry={"state": "UNMERGEABLE", "position": 2})
        result = verdict(it)
        self.assertEqual((result["verdict"], result["root_cause"]["id"]), (check.BLOCKED, "QUEUE_FAIL"))


class FakeGitHub:
    """Records read-only calls; returns canned responses (never runs gh)."""

    def __init__(self, ids, rules_error=None):
        self.ids, self.rules_error, self.calls = ids, rules_error, []

    def graphql(self, query, **variables):
        self.calls.append(("graphql", query, variables))
        if "search(" in query and "{ id }" in query:
            return {"search": {"pageInfo": {"hasNextPage": False}, "nodes": [{"id": i} for i in self.ids]}}
        if "search(" in query:
            return {"search": {"pageInfo": {"hasNextPage": False}, "nodes": []}}
        if "pullRequest(number" in query:
            return {"repository": {"pullRequest": dict(item(139)["pr"], number=variables["number"])}}
        pr = item(139)["pr"]
        # A distinct PR per node ID: PR_<n> becomes #<n>.
        return {alias: dict(pr, number=int(node_id.rsplit("_", 1)[1]))
                for alias, node_id in re.findall(r'(p\d+): node\(id: "([^"]+)"\)', query)}

    def search(self, query, fields_query, limit_pages=check.MAX_PAGES):
        return check.GitHub.search(self, query, fields_query, limit_pages)

    def details(self, ids):
        return check.GitHub.details(self, ids)

    def get(self, path):
        self.calls.append(("get", path))
        if self.rules_error:
            raise check.Refusal(self.rules_error)
        return []


class Collection(unittest.TestCase):
    def test_search_pages_of_30_and_detail_batches_of_10(self):
        gh = FakeGitHub([f"PR_{n}" for n in range(23)])
        bundle = check.collect(gh, [], [], ["DevSecNinja"], renovate_only=True)
        searches = [c for c in gh.calls if c[0] == "graphql" and "search(" in c[1]]
        self.assertEqual(searches[0][2]["first"], 30)
        self.assertIn("author:app/renovate", searches[0][2]["q"])
        batches = [c[1].count("node(id:") for c in gh.calls if c[0] == "graphql" and "node(id:" in c[1]]
        self.assertEqual(batches, [10, 10, 3])
        self.assertEqual(len(bundle["items"]), 23)
        self.assertEqual(sum(1 for c in gh.calls if c[0] == "get"), 1, "rules are read once per repo and base")

    def test_custom_renovate_login_is_searched(self):
        gh = FakeGitHub(["PR_1"])
        bundle = check.collect(gh, [], [], ["DevSecNinja"], renovate_only=True,
                               renovate_logins=("renovate", "renovate[bot]", "my-renovate"))
        queries = [c[2]["q"] for c in gh.calls if c[0] == "graphql" and "search(" in c[1] and "{ id }" in c[1]]
        self.assertEqual(sorted(q.split("author:")[1] for q in queries), ["app/renovate", "my-renovate"])
        self.assertEqual(len(bundle["items"]), 1, "the same PR found twice is collected once")

    def test_rules_failure_marks_scan_incomplete(self):
        gh = FakeGitHub(["PR_1"], rules_error="gh failed: HTTP 404")
        bundle = check.collect(gh, [], ["DevSecNinja/scratchpad"], [], renovate_only=False)
        self.assertFalse(bundle["complete"])
        self.assertIn("rules/branches", bundle["errors"][0]["scope"])

    def test_base_branch_is_one_encoded_path_segment(self):
        gh = FakeGitHub(["PR_1"])
        fetch = gh.details
        gh.details = lambda ids: [dict(node, baseRefName="release#1") for node in fetch(ids)]
        check.collect(gh, [], ["DevSecNinja/scratchpad"], [], renovate_only=False)
        self.assertIn(("get", "repos/DevSecNinja/scratchpad/rules/branches/release%231?per_page=100&page=1"),
                      gh.calls)

    def test_branch_rules_read_every_page(self):
        pages = {1: [{"type": "deletion"}] * 100, 2: [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "tests"}]}}]}
        gh = FakeGitHub([])
        gh.get = lambda path: pages[int(path.rsplit("page=", 1)[1])]
        rules = check.branch_rules(gh, "o/r", "main")
        self.assertEqual(len(rules), 101)
        self.assertEqual(check.normalise_rules(rules, None)["required"], ["tests"])

    def test_free_plan_private_repo_has_no_rules(self):
        gh = FakeGitHub(["PR_1"], rules_error="gh failed: Upgrade to GitHub Pro or make this repository public")
        bundle = check.collect(gh, [], ["DevSecNinja/scratchpad"], [], renovate_only=False)
        facts = check.normalise(bundle["items"][0])
        self.assertTrue(facts["rules"]["readable"])
        self.assertTrue(bundle["complete"])

    def test_classify_cli_offline(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check.main(["classify", "--evidence", str(FIXTURES / "live-samples.json"), "--format", "text"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("DevSecNinja/lovelace-ovapi#83  BLOCKED  [F10]", text)
        self.assertIn("DevSecNinja/scratchpad#139  NEEDS HUMAN  [F16]", text)

    def test_mend_log_cli_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "job.ndjson"
            log.write_text(json.dumps({"msg": "PR is not configured for automerge",
                                       "branch": "renovate/all-non-major"}) + "\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = check.main(["classify", "--evidence", str(FIXTURES / "live-samples.json"),
                                   "--mend-log", f"DevSecNinja/travel-prep={log}"])
        self.assertEqual(code, 0)
        result = next(r for r in json.loads(out.getvalue())["results"] if r["pr"] == "DevSecNinja/travel-prep#124")
        self.assertEqual(result["root_cause"]["id"], "F1")

    def test_same_pr_from_ref_and_search_is_classified_once(self):
        gh = FakeGitHub(["PR_139"])
        bundle = check.collect(gh, [("DevSecNinja", "scratchpad", 139), ("DevSecNinja", "scratchpad", 139)],
                               ["DevSecNinja/scratchpad"], [], renovate_only=False)
        self.assertEqual(len(bundle["items"]), 1)

    def test_status_creators_resolve_to_app_ids(self):
        gh = FakeGitHub(["PR_1"])
        fetch = gh.details
        status = {"__typename": "StatusContext", "context": "renovate/stability-days", "state": "SUCCESS",
                  "createdAt": "2026-12-30T00:00:00Z", "creator": {"__typename": "Bot", "login": "renovate"}}
        def details(ids):
            nodes = fetch(ids)
            for node in nodes:
                node["commits"] = {"nodes": [{"commit": {"oid": node["headRefOid"], "statusCheckRollup": {
                    "state": "SUCCESS", "contexts": {"totalCount": 1, "nodes": [status]}}}}]}
            return nodes
        gh.details = details
        gh.get = lambda path: (gh.calls.append(("get", path)) or {"id": 2740}) if path.startswith("apps/") else []
        bundle = check.collect(gh, [], ["DevSecNinja/scratchpad"], [], renovate_only=False)
        self.assertIn(("get", "apps/renovate"), gh.calls)
        facts = check.normalise(bundle["items"][0])
        self.assertEqual(facts["checks"]["runs"][0]["app"], 2740)

    def test_check_requires_a_scope(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check.main(["check"]), 2)


if __name__ == "__main__":
    unittest.main()
