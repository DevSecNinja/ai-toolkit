"""Rot guard for the scoped pre-commit test hooks (DevSecNinja/.github ADR 0016).

Each test in tests/ must keep a lefthook command whose glob covers it and a CI
step that runs it, so a new test or a renamed source can't silently drop out of
the pre-commit run or the CI gate. Every tracked path must be claimed by a glob
or listed as test-free, so only new, unmapped paths reach the full-suite
fallback (`unmapped-paths`).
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
# Runs the full suite for a staged path that no other command claims.
FALLBACK = "unmapped-paths"


def commands():
    config = tomllib.loads((ROOT / ".lefthook.toml").read_text(encoding="utf-8"))
    return config["pre-commit"]["commands"]


def tracked_files():
    # -z keeps non-ASCII and special-character paths literal instead of quoted.
    output = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, encoding="utf-8",
                            check=True).stdout
    return [path for path in output.split("\0") if path]


def matches(path, globs):
    # lefthook's default glob matcher lets `*` cross `/`, like fnmatch.
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in globs)


def selected(path, command):
    return matches(path, command.get("glob", [])) and not matches(path, command.get("exclude", []))


def selection(path):
    return {name for name, command in commands().items() if name not in UNSCOPED and selected(path, command)}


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
            if name == FALLBACK:
                continue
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
            for pattern in command.get("glob", []) + command.get("exclude", []):
                with self.subTest(command=name, glob=pattern):
                    self.assertTrue(any(fnmatch.fnmatchcase(path, pattern) for path in files))

    def test_fallback_runs_the_full_suite(self):
        run = commands()[FALLBACK]["run"]
        self.assertIn("tests/validate-prompts.sh", run)
        modules = set(run.split("-m unittest ", 1)[1].split())
        expected = {path.stem for path in (ROOT / "tests").glob("test_*.py") if path.name not in CI_ONLY}
        self.assertEqual(modules, expected, "the fallback must name every test module except CI_ONLY")

    def test_fallback_excludes_every_scoped_glob(self):
        exclude = commands()[FALLBACK]["exclude"]
        for name, command in commands().items():
            if name in UNSCOPED or name == FALLBACK:
                continue
            for pattern in command["glob"]:
                with self.subTest(command=name, glob=pattern):
                    self.assertIn(pattern, exclude, "repeat this glob in the unmapped-paths exclude list")

    def test_no_tracked_file_falls_through_to_the_full_suite(self):
        fallback = commands()[FALLBACK]
        for path in tracked_files():
            with self.subTest(path=path):
                self.assertFalse(selected(path, fallback),
                                 "add this path to a test command's glob or to the test-free paths")

    def test_representative_selections(self):
        scoped = {name for name in commands() if name not in UNSCOPED and name != FALLBACK}
        cases = {
            "CONTRIBUTING.md": set(),
            "docs/apm.md": set(),
            "site/cowork-personal-assistant/index.html": set(),
            "README.md": {"release-please-config"},
            ".apm/skills/ha-release-review/scripts/release_review.py": {"validate-prompts", "ha-skill-helpers"},
            "scripts/new-helper.py": {FALLBACK},
            ".mise.toml": scoped,
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(selection(path), expected)

if __name__ == "__main__":
    unittest.main()
