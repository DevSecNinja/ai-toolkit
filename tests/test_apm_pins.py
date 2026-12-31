"""Tests for scripts/apm-pins.py: scan an apm.yml bump before it is materialized.

Upstream repositories are local file:// fixtures; nothing touches the network.
"""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("apm_pins", ROOT / "scripts" / "apm-pins.py")
pins = importlib.util.module_from_spec(SPEC)
# dataclasses resolve string annotations through sys.modules.
sys.modules[SPEC.name] = pins
SPEC.loader.exec_module(pins)

MANIFEST = """name: fixture
version: 1.0.0
dependencies:
  apm:
    - >-
      owner/agents/agents/a.agent.md#{agent}
    - owner/agents/skills/audit#{skill}  # inline entry
  mcp:
    - io.github.github/github-mcp-server
targets:
  - copilot
"""
LOCK = """lockfile_version: '1'
dependencies:
- repo_url: owner/agents
  resolved_commit: {commit}
  resolved_ref: {commit}
  virtual_path: agents/a.agent.md
  deployed_files:
  - .github/agents/a.agent.md
- repo_url: owner/agents
  resolved_commit: {commit}
  resolved_ref: {commit}
  virtual_path: skills/audit
  deployed_files:
  - .agents/skills/audit
  - .agents/skills/audit/SKILL.md
  - .agents/skills/audit/old.md
"""
AGENT_V1 = "---\ndescription: v1\nmodel: upstream\n---\nOld body.\n"
AGENT_V2 = "---\ndescription: v2\nmodel: upstream\ntools: [read, execute]\n---\nNew body.\n"
OVERRIDES = {"overrides": [{"file": ".github/agents/a.agent.md", "reason": "pin",
                            "frontmatter": {"model": "Local model"}}]}


def without_git_env():
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


class ManifestTests(unittest.TestCase):
    def test_reads_folded_and_inline_entries_and_skips_mcp(self):
        dependencies = pins.manifest_dependencies(MANIFEST.format(agent="a" * 40, skill="v1.2.0"))
        self.assertEqual([(d.key, d.ref) for d in dependencies],
                         [("owner/agents/agents/a.agent.md", "a" * 40), ("owner/agents/skills/audit", "v1.2.0")])

    def test_reads_commented_quoted_and_indentless_headers(self):
        cases = {
            "comments and quotes": 'dependencies: # pins\n  "apm":  # upstream\n    - o/r/a.md#v1\n',
            "indentless list": "dependencies:\n  apm:\n  - o/r/a.md#v1\n  - >-\n    o/r/b.md#v2\n  mcp: []\n",
        }
        expected = {"comments and quotes": ["o/r/a.md"], "indentless list": ["o/r/a.md", "o/r/b.md"]}
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual([d.key for d in pins.manifest_dependencies(text)], expected[name])

    def test_rejects_entries_it_cannot_resolve(self):
        cases = {
            "mapping": "dependencies:\n  apm:\n    - name: x\n      git: https://example.invalid\n",
            "traversal": "dependencies:\n  apm:\n    - owner/repo/../secrets#main\n",
            "option ref": "dependencies:\n  apm:\n    - owner/repo/a.md#--upload-pack=x\n",
            "duplicate": "dependencies:\n  apm:\n    - owner/repo/a.md#v1\n    - owner/repo/a.md#v2\n",
            "flow list": "dependencies:\n  apm: [owner/repo/a.md#v1]\n",
        }
        for name, text in cases.items():
            with self.subTest(name), self.assertRaises(pins.PinError):
                pins.manifest_dependencies(text)

    def test_only_unmaterialized_pins_need_upstream(self):
        record = {"resolved_commit": "a" * 40, "resolved_ref": "v1"}
        dependency = pins.parse_dependency
        self.assertFalse(pins.needs_upstream(dependency("o/r/a.md#" + "a" * 40), record))
        self.assertTrue(pins.needs_upstream(dependency("o/r/a.md#" + "b" * 40), record))
        self.assertFalse(pins.needs_upstream(dependency("o/r/a.md#v1"), record))
        self.assertTrue(pins.needs_upstream(dependency("o/r/a.md#v2"), record))
        self.assertTrue(pins.needs_upstream(dependency("o/r/a.md#v1"), None))
        # Without a ref APM resolves the default branch at install time, after this scan.
        with self.assertRaisesRegex(pins.PinError, "has no #<ref>"):
            pins.needs_upstream(dependency("o/r/a.md"), record)


class MaterializeTests(unittest.TestCase):
    """Builds file:// upstream fixtures; listed in test_hook_git_env.SUITES."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="apm-pins-")
        cls.addClassCleanup(temp.cleanup)
        cls.tmp = Path(temp.name)
        # Ignore the contributor's Git config (safe.bareRepository, signing, hooks, ...).
        config = cls.tmp / "gitconfig"
        config.write_text("[protocol \"file\"]\n\tallow = always\n", encoding="utf-8")
        cls.env = {**without_git_env(), "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"}
        cls.base = (cls.tmp / "host").as_uri()
        upstream = cls.tmp / "host" / "owner" / "agents.git"
        upstream.mkdir(parents=True)
        cls.upstream = upstream
        cls.git("init", "-q", "-b", "main")
        cls.git("config", "uploadpack.allowFilter", "true")
        cls.git("config", "uploadpack.allowAnySHA1InWant", "true")
        cls.v1 = cls.commit({"agents/a.agent.md": AGENT_V1, "agents/b.agent.md": "---\ndescription: b\n---\nB\n",
                             "docs/readme.md": "docs\n", "skills/audit/SKILL.md": "# Audit v1\n",
                             "skills/audit/old.md": "old\n"})
        (upstream / "skills/audit/old.md").unlink()
        cls.git("rm", "-q", "--cached", "skills/audit/old.md")
        cls.v2 = cls.commit({"agents/a.agent.md": AGENT_V2, "skills/audit/SKILL.md": "# Audit v2\n",
                             "skills/audit/run.cjs": "console.log(1)\n"})
        link = cls.git("hash-object", "-w", "--stdin", stdin="../../agents/a.agent.md").strip()
        cls.git("update-index", "--add", "--cacheinfo", f"120000,{link},skills/audit/link")
        cls.v3 = cls.commit({})

    @classmethod
    def git(cls, *args, stdin=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                               *args], cwd=cls.upstream, env=cls.env, input=stdin, check=True,
                              capture_output=True, encoding="utf-8").stdout

    @classmethod
    def commit(cls, files):
        for name, text in files.items():
            path = cls.upstream / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            cls.git("add", name)
        cls.git("commit", "-q", "--allow-empty", "-m", "c")
        return cls.git("rev-parse", "HEAD").strip()

    def setUp(self):
        patcher = patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        temp = tempfile.TemporaryDirectory(prefix="apm-pins-root-")
        self.addCleanup(temp.cleanup)
        self.root, self.output = Path(temp.name) / "repo", Path(temp.name) / "scan"
        files = {
            ".apm/prompts/x.prompt.md": "---\ndescription: x\ncategory: c\n---\nx\n",
            ".github/agents/a.agent.md": AGENT_V1.replace("model: upstream", 'model: "Local model"'),
            ".github/agents/own.agent.md": "---\ndescription: own\n---\nown\n",
            ".agents/skills/audit/SKILL.md": "# Audit v1\n",
            ".agents/skills/audit/old.md": "old\n",
            "apm.lock.yaml": LOCK.format(commit=self.v1),
            "apm-overrides.json": json.dumps(OVERRIDES),
            "README.md": "not scanned\n",
        }
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")

    def pin(self, agent, skill, extra=""):
        text = MANIFEST.format(agent=agent, skill=skill).replace("  mcp:", extra + "  mcp:")
        (self.root / "apm.yml").write_text(text, encoding="utf-8")

    def read(self, name):
        return (self.output / name).read_text(encoding="utf-8")

    def test_matching_pins_copy_the_checkout_without_fetching(self):
        self.pin(self.v1, self.v1)
        result = pins.materialize(self.root, self.output, (self.tmp / "missing").as_uri())
        self.assertEqual(result, [])
        self.assertEqual(self.read(".github/agents/a.agent.md"), (self.root / ".github/agents/a.agent.md").read_text())
        self.assertTrue((self.output / ".agents/skills/audit/old.md").is_file())
        self.assertFalse((self.output / "README.md").exists())
        self.assertEqual(json.loads(self.read("apm-pins.json")), {"pins": []})

    def test_bumped_pins_scan_upstream_files_where_apm_deploys_them(self):
        self.pin(self.v2, self.v2)
        result = pins.materialize(self.root, self.output, self.base)
        self.assertEqual([(pin["dependency"], pin["deployed"], pin["commit"], pin["locked_commit"], pin["files"])
                          for pin in result],
                         [("owner/agents/agents/a.agent.md", ".github/agents/a.agent.md", self.v2, self.v1, 1),
                          ("owner/agents/skills/audit", ".agents/skills/audit", self.v2, self.v1, 2)])
        # Upstream text at the new pin, with apm-overrides.json re-applied.
        self.assertEqual(self.read(".github/agents/a.agent.md"),
                         AGENT_V2.replace("model: upstream", 'model: "Local model"'))
        self.assertEqual(self.read(".github/agents/own.agent.md"), "---\ndescription: own\n---\nown\n")
        self.assertEqual(sorted(path.name for path in (self.output / ".agents/skills/audit").iterdir()),
                         ["SKILL.md", "run.cjs"])
        self.assertEqual(json.loads(self.read("apm-pins.json"))["pins"], result)
        self.assertEqual((self.root / ".agents/skills/audit/SKILL.md").read_text(), "# Audit v1\n")

    def test_unlocked_dependency_uses_apm_layout_or_fails(self):
        self.pin(self.v1, self.v1, extra=f"    - owner/agents/agents/b.agent.md#{self.v1}\n")
        result = pins.materialize(self.root, self.output, self.base)
        self.assertEqual([pin["deployed"] for pin in result], [".github/agents/b.agent.md"])
        self.assertIsNone(result[0]["locked_commit"])
        shutil.rmtree(self.output)
        self.pin(self.v1, self.v1, extra=f"    - owner/agents/docs/readme.md#{self.v1}\n")
        with self.assertRaisesRegex(pins.PinError, "deploy location is unknown"):
            pins.materialize(self.root, self.output, self.base)

    def test_unresolvable_pins_fail_closed(self):
        cases = {
            "unknown commit": ("f" * 40, self.v1, "git fetch failed"),
            "missing path": (self.v1, self.v1, "has no agents/gone.agent.md"),
            "symlink": (self.v1, self.v3, "skills/audit/link is not a regular file"),
        }
        for name, (agent, skill, message) in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.output, ignore_errors=True)
                self.pin(agent, skill)
                if name == "missing path":
                    text = (self.root / "apm.yml").read_text().replace("agents/a.agent.md#", "agents/gone.agent.md#")
                    (self.root / "apm.yml").write_text(text)
                with self.assertRaisesRegex(pins.PinError, message):
                    pins.materialize(self.root, self.output, self.base)

    def test_unparsed_manifest_with_locked_dependencies_fails_closed(self):
        (self.root / "apm.yml").write_text("name: fixture\ndependencies: {apm: []}\n", encoding="utf-8")
        with self.assertRaisesRegex(pins.PinError, "lists no APM dependencies but apm.lock.yaml records 2"):
            pins.materialize(self.root, self.output, self.base)

    def test_moved_pin_with_edited_deployed_files_is_refused(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                           cwd=self.root, env=self.env, check=True, capture_output=True)

        self.pin(self.v1, self.v1)
        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-qm", "base")
        self.pin(self.v2, self.v1)
        pins.materialize(self.root, self.output, self.base, since="HEAD")
        shutil.rmtree(self.output)
        (self.root / ".github/agents/a.agent.md").write_text(AGENT_V1 + "Hidden edit.\n", encoding="utf-8")
        with self.assertRaisesRegex(pins.PinError, ".github/agents/a.agent.md changes while owner/agents/agents"):
            pins.materialize(self.root, self.output, self.base, since="HEAD")
        # Edits to a dependency whose pin didn't move are scanned in place, as before.
        shutil.rmtree(self.output, ignore_errors=True)
        self.pin(self.v1, self.v2)
        pins.materialize(self.root, self.output, self.base, since="HEAD")
        self.assertIn("Hidden edit.", self.read(".github/agents/a.agent.md"))

    def test_overrides_never_follow_a_symlink_out_of_the_scan_copy(self):
        outside = self.root.parent / "outside.agent.md"
        outside.write_text(AGENT_V1, encoding="utf-8")
        agent = self.root / ".github/agents/a.agent.md"
        agent.unlink()
        try:
            agent.symlink_to(outside)
        except OSError:
            self.skipTest("this platform can't create symlinks")
        self.pin(self.v1, self.v2)
        with self.assertRaisesRegex(pins.PinError, ".github/agents/a.agent.md is a symlink"):
            pins.materialize(self.root, self.output, self.base)
        self.assertEqual(outside.read_text(encoding="utf-8"), AGENT_V1)

    def test_overrides_that_add_lines_are_recorded(self):
        added = {"overrides": [{"file": ".github/agents/a.agent.md", "reason": "pin",
                                "frontmatter": {"model": "Local model", "extra": "yes"}}]}
        self.pin(self.v2, self.v1)
        self.assertEqual(pins.materialize(self.root, self.output, self.base)[0]["shifted"], [])
        shutil.rmtree(self.output)
        (self.root / "apm-overrides.json").write_text(json.dumps(added), encoding="utf-8")
        (self.root / ".github/agents/a.agent.md").write_text(
            pins.overrides.set_frontmatter(AGENT_V1, added["overrides"][0]["frontmatter"]), encoding="utf-8")
        self.assertEqual(pins.materialize(self.root, self.output, self.base)[0]["shifted"],
                         [".github/agents/a.agent.md"])

    def test_cli_exits_2_on_failure(self):
        self.pin("f" * 40, self.v1)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = pins.main(["materialize", "--root", str(self.root), "--output", str(self.output),
                              "--git-base", self.base])
        self.assertEqual(code, 2)
        self.assertIn("apm-pins: git fetch failed for owner/agents", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
