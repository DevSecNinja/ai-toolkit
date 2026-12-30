"""scripts/ci-changes.sh lets required checks skip their work on unrelated PRs,
but must never skip when it can't tell what the PR changed."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from posix_shell import posix_shell


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci-changes.sh"
# GITHUB_OUTPUT for: nothing listed changed; a listed path changed; run anyway, match unknown.
NOTHING = "relevant=false\nchanged=false\n"
MATCHED = "relevant=true\nchanged=true\n"
UNKNOWN = "relevant=true\nchanged=false\n"


def without_git_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}


class CiChangesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Ignore the contributor's Git config (hooksPath, signing, protocol.file.allow, ...).
        isolation = tempfile.TemporaryDirectory(prefix="ci-changes-config-")
        cls.addClassCleanup(isolation.cleanup)
        gitconfig = Path(isolation.name) / "gitconfig"
        gitconfig.write_text("", encoding="utf-8")
        cls.hooks = Path(isolation.name) / "no-hooks"
        cls.hooks.mkdir()
        cls.env = {**without_git_env(), "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "1"}

    def setUp(self):
        self.make_repo()

    def make_repo(self):
        temp = tempfile.TemporaryDirectory(prefix="ci-changes-")
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q", "-b", "main")
        self.commit({"README.md": "x\n", "site/index.html": "x\n"}, "base")

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                               "-c", "merge.verifySignatures=false", "-c", f"core.hooksPath={self.hooks.as_posix()}",
                               *args], cwd=self.repo, env=self.env,
                              check=True, capture_output=True, encoding="utf-8", timeout=60).stdout

    def commit(self, files, message):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def pull_request(self, files):
        # Mirror refs/pull/N/merge: a merge commit of the PR branch into main.
        self.git("switch", "-q", "-c", "feature")
        self.commit(files, "change")
        self.git("switch", "-q", "main")
        self.commit({"unrelated-on-main.txt": "x\n"}, "main moves on")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "feature")

    def run_gate(self, paths="site/**\n.github/workflows/pages.yml", event="pull_request"):
        output = self.repo.parent / f"{self.repo.name}-output"
        output.write_text("", encoding="utf-8")
        self.addCleanup(output.unlink, missing_ok=True)
        env = {**self.env, "GITHUB_EVENT_NAME": event, "GITHUB_OUTPUT": str(output),
               "CHANGE_PATHS": paths}
        result = subprocess.run([posix_shell("bash"), str(SCRIPT)], cwd=self.repo, env=env,
                                capture_output=True, encoding="utf-8", timeout=60, check=False)
        return result, output.read_text(encoding="utf-8")

    def test_skips_a_pull_request_that_touches_no_listed_path(self):
        self.pull_request({"README.md": "changed\n"})
        result, output = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output, NOTHING)

    def test_runs_when_a_listed_glob_matches(self):
        for name in ("site/index.html", "site/new/page.html", ".github/workflows/pages.yml"):
            with self.subTest(name=name):
                self.make_repo()
                self.pull_request({name: "changed\n"})
                self.assertEqual(self.run_gate()[1], MATCHED)

    def test_a_deleted_path_counts(self):
        self.git("switch", "-q", "-c", "feature")
        self.git("rm", "-q", "site/index.html")
        self.git("commit", "-qm", "delete")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "feature")
        self.assertEqual(self.run_gate()[1], MATCHED)

    def test_single_star_does_not_cross_directories(self):
        self.pull_request({".apm/skills/a/deep/scripts/x.sh": "x\n"})
        self.assertEqual(self.run_gate(".apm/skills/*/scripts/**")[1], NOTHING)

    def test_a_change_to_the_gate_itself_runs_the_job_without_claiming_a_match(self):
        self.pull_request({"scripts/ci-changes.sh": "x\n"})
        self.assertEqual(self.run_gate()[1], UNKNOWN)

    def test_fails_closed_without_a_pull_request_merge_commit(self):
        self.pull_request({"site/index.html": "changed\n"})
        self.assertEqual(self.run_gate(event="push")[1], UNKNOWN)
        self.commit({"README.md": "again\n"}, "linear")
        self.assertEqual(self.run_gate()[1], UNKNOWN)

    def test_needs_both_parents_of_the_merge_commit(self):
        # Actions checks out the PR merge commit shallowly; fetch-depth: 2 brings both parents.
        for files, expected_at_depth_2 in (({"site/index.html": "changed\n"}, MATCHED),
                                           ({"README.md": "changed\n"}, NOTHING)):
            with self.subTest(files=files):
                self.make_repo()
                self.pull_request(files)
                source = self.repo
                for depth, expected in ((1, UNKNOWN), (2, expected_at_depth_2)):
                    clone = Path(tempfile.mkdtemp(prefix="ci-changes-clone-"))
                    self.addCleanup(shutil.rmtree, clone, ignore_errors=True)
                    self.repo = source
                    self.git("clone", "-q", f"--depth={depth}", source.as_uri(), str(clone))
                    self.repo = clone
                    self.assertEqual(self.run_gate()[1], expected, f"depth {depth}")

    def test_rejects_an_empty_path_list(self):
        result, output = self.run_gate(paths="\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("CHANGE_PATHS is empty", result.stderr)
        self.assertEqual(output, "")


if __name__ == "__main__":
    unittest.main()
