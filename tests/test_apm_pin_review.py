"""Tests for scripts/apm-pin-review.py: the sticky review comment for an apm.yml pin bump.

Upstream repositories are local file:// fixtures and `gh` is mocked; nothing touches the network.
"""

import contextlib
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("apm_pin_review", ROOT / "scripts" / "apm-pin-review.py")
review = importlib.util.module_from_spec(SPEC)
# dataclasses resolve string annotations through sys.modules.
sys.modules[SPEC.name] = review
SPEC.loader.exec_module(review)

AGENT_V1 = "---\ndescription: v1\nmodel: GPT-5\ntools: [read]\n---\nOld body.\n"
AGENT_V2 = "---\ndescription: v2\ntools:\n  - read\n  - execute\n---\nNew body with ``` fence.\n"
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=90)
MANIFEST = """name: fixture
dependencies:
  apm:
{entries}  mcp: []
"""


def without_git_env():
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def git(cwd, *args, env, stdin=None):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, env=env, input=stdin, check=True, capture_output=True, encoding="utf-8").stdout


class RenderTests(unittest.TestCase):
    """Builds file:// upstream and consumer fixtures; listed in test_hook_git_env.SUITES."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="apm-pin-review-")
        cls.addClassCleanup(temp.cleanup)
        cls.tmp = Path(temp.name)
        config = cls.tmp / "gitconfig"
        config.write_text("[protocol \"file\"]\n\tallow = always\n", encoding="utf-8")
        cls.env = {**without_git_env(), "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"}
        cls.base = (cls.tmp / "host").as_uri()
        cls.upstream = cls.tmp / "host" / "owner" / "kit.git"
        cls.upstream.mkdir(parents=True)
        cls.git(cls.upstream, "init", "-q", "-b", "main")
        cls.git(cls.upstream, "config", "uploadpack.allowFilter", "true")
        cls.git(cls.upstream, "config", "uploadpack.allowAnySHA1InWant", "true")
        cls.v1 = cls.commit(cls.upstream, {
            "agents/a.agent.md": AGENT_V1, "agents/same.agent.md": "same\n",
            "skills/audit/SKILL.md": "# Audit\n", "skills/audit/old.md": "old\n", "skills/audit/keep.md": "keep\n",
        })
        (cls.upstream / "skills/audit/old.md").unlink()
        cls.git(cls.upstream, "rm", "-q", "--cached", "skills/audit/old.md")
        cls.v2 = cls.commit(cls.upstream, {
            "agents/a.agent.md": AGENT_V2, "skills/audit/SKILL.md": "# Audit\nRun run.cjs.\n",
            "skills/audit/run.cjs": "console.log(1)\n", "skills/audit/@owner[x](y).md": "x\n",
        })

    @classmethod
    def git(cls, cwd, *args):
        return git(cwd, *args, env=cls.env)

    @classmethod
    def commit(cls, repo, files):
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
            cls.git(repo, "add", name)
        cls.git(repo, "commit", "-q", "--allow-empty", "-m", "c")
        return cls.git(repo, "rev-parse", "HEAD").strip()

    def setUp(self):
        patcher = patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        temp = tempfile.TemporaryDirectory(prefix="apm-pin-review-root-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git(self.root, "init", "-q", "-b", "main")
        # Upstream ages come from the GitHub API; every path is old unless a test says otherwise.
        self.ages = {}
        self.age_calls = []
        ages = patch.object(review, "last_change", self.last_change)
        ages.start()
        self.addCleanup(ages.stop)

    def last_change(self, repository, commit, path):
        self.age_calls.append((repository, commit, path))
        result = self.ages.get(path, OLD)
        if isinstance(result, Exception):
            raise result
        return result

    def manifest(self, pins):
        entries = "".join(f"    - >-\n      owner/kit/{path}#{ref}\n" for path, ref in pins.items())
        return self.commit(self.root, {"apm.yml": MANIFEST.format(entries=entries)})

    def bump(self, old, new):
        return self.manifest(old), self.manifest(new)

    def run_review(self, base, head, limit=review.COMMENT_LIMIT):
        changes = review.review(self.root, base, head, self.base)
        return changes, review.render(changes, limit) if changes else None

    def test_comment_lists_changed_files_links_and_permission_changes(self):
        base, head = self.bump(
            {"agents/a.agent.md": self.v1, "agents/same.agent.md": self.v1, "skills/audit": self.v1},
            {"agents/a.agent.md": self.v2, "agents/same.agent.md": self.v2, "skills/audit": self.v2},
        )
        changes, body = self.run_review(base, head)
        self.assertTrue(body.startswith(review.MARKER + "\n## APM dependency review"))
        self.assertIn("This PR moves 3 apm.yml pins in owner/kit.", body)
        statuses = {(change.dependency.path, item.name): item.status for change in changes for item in change.files}
        self.assertEqual(statuses, {
            ("agents/a.agent.md", "a.agent.md"): "modified",
            ("skills/audit", "SKILL.md"): "modified", ("skills/audit", "old.md"): "removed",
            ("skills/audit", "run.cjs"): "added", ("skills/audit", "@owner[x](y).md"): "added",
        })
        self.assertIn("1 modified, 2 added, 1 removed, 1 unchanged", body)
        # Permission-relevant changes lead the comment.
        callouts = body.split("### ⚠️ Permission-relevant changes", 1)[1].split("###", 1)[0]
        self.assertIn("a.agent.md: `tools`: &#91;read&#93; → - read - execute", callouts)
        self.assertIn("a.agent.md: `model`: GPT-5 → (not set)", callouts)
        self.assertIn("run.cjs: new executable file", callouts)
        self.assertIn("Unchanged at the new pin (1)</summary>", body)
        self.assertIn("- agents/same.agent.md (owner/kit): "
                      f"[`{self.v1[:12]}`](https://github.com/owner/kit/commit/{self.v1}) → "
                      f"[`{self.v2[:12]}`](https://github.com/owner/kit/commit/{self.v2}), 1 file", body)
        web = "https://github.com/owner/kit"
        self.assertIn(f"[old]({web}/blob/{self.v1}/agents/a.agent.md) · [new]({web}/blob/{self.v2}/agents/a.agent.md)",
                      body)
        anchor = review.hashlib.sha256(b"skills/audit/SKILL.md").hexdigest()
        self.assertIn(f"[diff]({web}/compare/{self.v1}...{self.v2}#diff-{anchor})", body)
        self.assertIn(f"[history]({web}/commits/{self.v2}/skills/audit/run.cjs)", body)
        self.assertNotIn(f"[old]({web}/blob/{self.v1}/skills/audit/run.cjs)", body)
        self.assertIn("<details><summary>Diff: a.agent.md (+5 −4)</summary>", body)
        # The upstream text contains ``` so the fence must be longer.
        self.assertIn("````diff\n--- a/a.agent.md\n+++ b/a.agent.md", body)
        self.assertIn("+New body with ``` fence.\n", body)
        # Untrusted names can't inject markup or mentions outside the inert code blocks.
        prose = re.sub(r"(`{3,})diff\n.*?\n\1\n", "", body, flags=re.S)
        self.assertNotIn("[x](y)", prose)
        self.assertNotIn("@owner", prose)
        self.assertIn("@\u200bowner&#91;x&#93;&#40;y&#41;.md", body)

    def test_size_limit_truncates_and_omits_diffs_by_priority(self):
        base, head = self.bump({"agents/a.agent.md": self.v1, "skills/audit": self.v1},
                               {"agents/a.agent.md": self.v2, "skills/audit": self.v2})
        changes = review.review(self.root, base, head, self.base)
        full = review.render(changes, limit=None)
        no_diffs = len(review.compose_comment(changes, [], review.TABLE_ROWS, NOW))
        a_agent = next(item for change in changes for item in change.files if item.name == "a.agent.md")
        limit = no_diffs + len(review.diff_block(a_agent, True)) + 40
        body = review.render(changes, limit, now=NOW)
        self.assertLessEqual(len(body), limit)
        # The permission change wins the budget over later files.
        self.assertIn("<details><summary>Diff: a.agent.md", body)
        self.assertNotIn("<details><summary>Diff: SKILL.md", body)
        self.assertIn("_4 diffs omitted to keep this comment under GitHub's size limit", body)
        self.assertIn("<details><summary>Diff: SKILL.md", full)
        with patch.object(review, "NOTES_SHOWN", 1):
            self.assertIn("- … and 2 more; see the file tables below.", review.render(changes))
            self.assertNotIn("… and", review.render(changes, limit=None))
        with patch.object(review, "DIFF_LINES", 3):
            self.assertIn("_Truncated: showing 3 of", review.render(changes))
        with self.assertRaisesRegex(ValueError, "even without diffs"):
            review.render(changes, limit=200)

    def test_unresolvable_pin_is_reported_in_the_comment(self):
        base, head = self.bump({"agents/a.agent.md": self.v1}, {"agents/a.agent.md": "f" * 40})
        changes, body = self.run_review(base, head)
        self.assertIn("git fetch failed for owner/kit", changes[0].error)
        self.assertIn("⚠️ Could not compare this pin: git fetch failed", body)
        self.assertIn("- owner/kit/agents/a.agent.md: could not be compared", body)

    def test_added_dependency_and_unchanged_pins(self):
        base, head = self.bump({"agents/a.agent.md": self.v1}, {"agents/a.agent.md": self.v1,
                                                               "skills/audit": self.v2})
        changes, body = self.run_review(base, head)
        self.assertEqual([change.dependency.key for change in changes], ["owner/kit/skills/audit"])
        self.assertIn("Pin added: (none) → ", body)
        self.assertIn("4 added, 0 unchanged", body)
        self.assertEqual(self.run_review(head, head), ([], None))

    def test_cli_writes_outputs_only_when_pins_move(self):
        base, head = self.bump({"agents/a.agent.md": self.v1}, {"agents/a.agent.md": self.v2})
        output, full, github = self.root / "out" / "comment.md", self.root / "out" / "full.md", self.root / "gh-out"
        arguments = ["render", "--root", str(self.root), "--base", base, "--head", head, "--output", str(output),
                     "--full", str(full), "--git-base", self.base]
        with patch.dict(os.environ, {"GITHUB_OUTPUT": str(github)}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(review.main(arguments), 0)
            self.assertTrue(output.read_text(encoding="utf-8").startswith(review.MARKER))
            self.assertTrue(full.is_file())
            output.unlink()
            self.assertEqual(review.main([*arguments[:4], head, *arguments[5:6], head, *arguments[7:]]), 0)
        self.assertEqual(github.read_text(encoding="utf-8"), "changed=true\nchanged=false\n")
        self.assertFalse(output.exists())
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(review.main([*arguments[:4], "no-such-revision", *arguments[5:]]), 2)
        self.assertIn("apm-pin-review:", stderr.getvalue())

    def test_upstream_age_of_each_path_that_brings_content(self):
        base, head = self.bump(
            {"agents/a.agent.md": self.v1, "agents/same.agent.md": self.v1, "skills/audit": self.v1},
            {"agents/a.agent.md": self.v2, "agents/same.agent.md": self.v2, "skills/audit": self.v2},
        )
        self.ages = {"agents/a.agent.md": NOW - timedelta(days=3), "skills/audit": ValueError("rate limited")}
        changes = review.review(self.root, base, head, self.base)
        # Only pins that bring new content need an age, and it's taken at the new commit.
        self.assertEqual(sorted(self.age_calls), [("owner/kit", self.v2, "agents/a.agent.md"),
                                                  ("owner/kit", self.v2, "skills/audit")])
        body = review.render(changes, now=NOW)
        self.assertIn("Last upstream change to this path: 2026-12-28 (3 days ago)", body)
        self.assertIn("⚠️ Upstream age unknown: rate limited", body)
        self.assertEqual(body.count("Last upstream change"), 1)


class CompareTests(unittest.TestCase):
    def change(self, name, status, old_mode="100644", new_mode="100644"):
        old = (old_mode, "a" * 40) if status != "added" else None
        new = (new_mode, "b" * 40) if status != "removed" else None
        return review.FileChange(name, f"skills/x/{name}", status, old, new)

    def test_counts_content_lines_that_start_like_headers(self):
        item = self.change("run.c", "modified")
        review.compare_file(item, b"--counter;\nkeep\n", b"++counter;\nkeep\n")
        self.assertEqual((item.additions, item.deletions), (1, 1))

    def test_reports_executable_mode_transitions(self):
        cases = {
            ("tool", "100644", "100755"): ["file mode 100644 → 100755 (executable bit set)", "executable file changed"],
            ("run.sh", "100755", "100644"): ["file mode 100755 → 100644 (executable bit removed)",
                                             "executable file changed"],
            ("run.sh", "100755", "100755"): ["executable file changed"],
            ("notes.md", "100644", "100644"): [],
        }
        for (name, old_mode, new_mode), notes in cases.items():
            with self.subTest(name=name, old=old_mode, new=new_mode):
                item = self.change(name, "modified", old_mode, new_mode)
                review.compare_file(item, b"a\n", b"b\n")
                self.assertEqual(item.notes, notes)
        # A mode change with identical content is still a change.
        item = self.change("tool", "modified", "100644", "100755")
        item.new = ("100755", "a" * 40)
        review.compare_file(item, b"same\n", b"same\n")
        self.assertEqual(item.notes, ["file mode 100644 → 100755 (executable bit set)"])

    def test_entry_points_get_diff_space_whether_added_or_modified(self):
        added_skill = self.change("SKILL.md", "added")
        added_agent = self.change("a.agent.md", "added")
        other_doc = self.change("REFERENCE.md", "modified")
        new_code = self.change("run.cjs", "added")
        new_code.notes = ["new executable file"]
        tiers = [review.priority(item)[0] for item in (added_skill, added_agent, other_doc, new_code)]
        self.assertEqual(tiers, [1, 1, 2, 4])


class LastChangeTests(unittest.TestCase):
    def test_reads_the_newest_commit_touching_the_path(self):
        calls = []

        def gh(*args):
            calls.append(args)
            return "2026-12-17T12:50:39Z\n" if "path=skills/audit" in args else "\n"

        with patch.object(review, "gh", gh):
            self.assertEqual(review.last_change("owner/kit", "a" * 40, "skills/audit"),
                             datetime(2026, 12, 17, 12, 50, 39, tzinfo=timezone.utc))
            with self.assertRaisesRegex(ValueError, "no commit touching agents/x.md"):
                review.last_change("owner/kit", "a" * 40, "agents/x.md")
        self.assertEqual(calls[0], ("api", "--method", "GET", "repos/owner/kit/commits", "-f", f"sha={'a' * 40}",
                                    "-f", "path=skills/audit", "-f", "per_page=1", "--jq",
                                    ".[0].commit.committer.date // empty"))


class PostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="apm-pin-review-post-")
        self.addCleanup(temp.cleanup)
        self.body = Path(temp.name) / "comment.md"
        self.body.write_text(review.MARKER + "\nbody\n", encoding="utf-8")

    def post(self, existing):
        calls = []

        def gh(*args):
            calls.append(args)
            return existing if "--paginate" in args else ""

        with patch.object(review, "gh", gh):
            result = review.post("owner/repo", 7, self.body, "github-actions[bot]")
        return result, calls

    def test_updates_the_sticky_comment_or_creates_it(self):
        result, calls = self.post("101\n202\n")
        self.assertEqual(result, "updated")
        self.assertEqual(calls[0][:3], ("api", "--paginate", "repos/owner/repo/issues/7/comments"))
        self.assertIn('select(.user.login == "github-actions[bot]"', calls[0][4])
        self.assertEqual(calls[1], ("api", "--method", "PATCH", "repos/owner/repo/issues/comments/101",
                                    "-F", f"body=@{self.body}"))
        result, calls = self.post("")
        self.assertEqual(result, "created")
        self.assertEqual(calls[1], ("api", "--method", "POST", "repos/owner/repo/issues/7/comments",
                                    "-F", f"body=@{self.body}"))

    def test_clear_deletes_a_stale_sticky_comment(self):
        calls = []

        def gh(*args):
            calls.append(args)
            return "101\n" if "--paginate" in args else ""

        with patch.object(review, "gh", gh):
            self.assertEqual(review.post("owner/repo", 7, None, "github-actions[bot]"), "deleted")
        self.assertEqual(calls[1], ("api", "--method", "DELETE", "repos/owner/repo/issues/comments/101"))
        with patch.object(review, "gh", lambda *args: ""):
            self.assertEqual(review.post("owner/repo", 7, None, "github-actions[bot]"), "none")

    def test_rejects_unexpected_input(self):
        with self.assertRaises(ValueError):
            review.post("owner/repo; rm", 7, self.body, "github-actions[bot]")
        self.body.write_text("no marker\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not an apm-pin-review comment"):
            review.post("owner/repo", 7, self.body, "github-actions[bot]")


if __name__ == "__main__":
    unittest.main()
