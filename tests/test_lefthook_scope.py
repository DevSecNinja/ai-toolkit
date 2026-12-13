"""Rot guard for the scoped pre-commit test hooks (DevSecNinja/.github ADR 0016).

Each test in tests/ must keep a lefthook command whose glob covers it and a CI
step that runs it, so a new test or a renamed source can't silently drop out of
the pre-commit run or the CI gate.
"""

import fnmatch
from pathlib import Path
import re
import subprocess
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]
SHARED = ["scripts/py.sh", "scripts/hook-timeout.sh", ".python-version", ".mise.toml", ".lefthook.toml"]
# Tests that no pre-commit command runs, with the reason.
CI_ONLY = {
    # POSIX shell and jq tests for the push-approval hooks; hook-scripts.yml runs them.
    "test_hook_scripts.py",
}
UNSCOPED = {
    # Filters staged paths itself so deletions still refresh the index (#219).
    "generate-index",
}


def commands():
    config = tomllib.loads((ROOT / ".lefthook.toml").read_text(encoding="utf-8"))
    return config["pre-commit"]["commands"]


def tracked_files():
    output = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, encoding="utf-8", check=True).stdout
    return output.splitlines()


def matches(path, globs):
    # lefthook's default glob matcher lets `*` cross `/`, like fnmatch.
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in globs)


class LefthookScopeTests(unittest.TestCase):
    def test_every_test_command_has_a_glob_and_a_timeout(self):
        for name, command in commands().items():
            if name in UNSCOPED:
                continue
            with self.subTest(command=name):
                self.assertTrue(command.get("glob"), "test commands need a glob (ADR 0016)")
                self.assertIn("scripts/hook-timeout.sh", command["run"])

    def test_every_test_file_has_a_command_whose_glob_covers_it(self):
        runs = {}
        for name, command in commands().items():
            for pattern in re.findall(r"-p '([^']+)'", command["run"]):
                runs.setdefault(pattern, []).append(command.get("glob", []))
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            if path.name in CI_ONLY:
                continue
            with self.subTest(test=path.name):
                globs = [glob for pattern, found in runs.items() if fnmatch.fnmatchcase(path.name, pattern)
                         for glob in found]
                self.assertTrue(globs, "add a pre-commit command for this test or list it in CI_ONLY")
                self.assertTrue(all(matches(f"tests/{path.name}", glob) for glob in globs))

    def test_every_test_file_runs_in_ci(self):
        # CI runs the full suite and is the gate (ADR 0016), so a test only the
        # scoped hook runs could fail unnoticed.
        patterns = set()
        for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
            patterns.update(re.findall(r"-p '([^']+)'", workflow.read_text(encoding="utf-8")))
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            with self.subTest(test=path.name):
                self.assertTrue(any(fnmatch.fnmatchcase(path.name, pattern) for pattern in patterns),
                                "add a CI step that runs this test")

    def test_python_commands_share_the_launcher_and_tool_pins(self):
        for name, command in commands().items():
            if "scripts/py.sh" not in command["run"]:
                continue
            with self.subTest(command=name):
                for path in SHARED:
                    self.assertTrue(matches(path, command["glob"]), f"{path} is missing from the glob")

    def test_every_glob_matches_a_tracked_file(self):
        # windows-hooks.yml runs `lefthook run pre-commit --all-files`; a glob
        # that matches nothing would skip its command there without a signal.
        files = tracked_files()
        for name, command in commands().items():
            for pattern in command.get("glob", []):
                with self.subTest(command=name, glob=pattern):
                    self.assertTrue(any(fnmatch.fnmatchcase(path, pattern) for path in files))

    def test_docs_only_changes_skip_the_tests(self):
        for name, command in commands().items():
            if name in UNSCOPED:
                continue
            with self.subTest(command=name):
                self.assertFalse(matches("README.md", command["glob"]))
                self.assertFalse(matches("CONTRIBUTING.md", command["glob"]))


if __name__ == "__main__":
    unittest.main()
