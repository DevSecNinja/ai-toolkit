"""Static checks for the generic sops-secrets skill (no network, no secrets)."""

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / ".apm" / "skills" / "sops-secrets"
SKILL = SKILL_DIR / "SKILL.md"
WINDOWS = SKILL_DIR / "references" / "windows-op-run.md"
DISCLOSURE = SKILL_DIR / "references" / "disclosure.md"
FILES = (SKILL, WINDOWS, DISCLOSURE)


def read(path):
    return path.read_text(encoding="utf-8")


class SopsSecretsSkillTest(unittest.TestCase):
    def test_frontmatter(self):
        text = read(SKILL)
        self.assertTrue(text.startswith("---\n"))
        front = text.split("\n---\n", 1)[0]
        self.assertIn("name: sops-secrets", front)
        self.assertRegex(front, r"(?m)^description: ")
        for target in ("copilot", "claude", "agent-skills"):
            self.assertIn(f"  - {target}", front)

    def test_no_real_secrets_or_references(self):
        # Report only the filename and violation type, never the matched text.
        for path in FILES:
            text = read(path)
            # Assert booleans: assertIsNone would print the matched secret via repr.
            has_key = re.search(r"AGE-SECRET-KEY-[A-Z0-9]{8,}", text) is not None
            self.assertFalse(has_key, f"{path.name}: Age secret key")
            has_recipient = re.search(r"age1[a-z0-9]{50,}", text) is not None
            self.assertFalse(has_recipient, f"{path.name}: Age recipient")
            for ref in re.findall(r"op://[^\s`\"',]*", text):
                ok = re.fullmatch(r"op://<[a-z-]+>/<[a-z-]+>/<[a-z-]+>", ref) is not None or ref == "op://"
                self.assertTrue(ok, f"{path.name}: non-placeholder op:// reference")

    def test_safety_rules_present(self):
        text = read(SKILL)
        for phrase in (
            "Never print an Age private key",
            "do not retry automatically",
            "references/disclosure.md",
            "`SOPS_AGE_KEY_CMD` does not work with `sops.exe`",
            "sops set --value-stdin",
            "workbench.localHistory.exclude",
            "Invoke-SopsOp",
        ):
            self.assertIn(phrase, text)

    def test_windows_recipe(self):
        text = read(WINDOWS)
        for phrase in (
            "op run --env-file=$envFile --",
            r"C:\Program Files\Git\bin\bash.exe",
            "mise which sops",
            "} finally {",
            "Remove-Item -LiteralPath $envFile",
            "New-TemporaryFile",
            "$prevSopsBin",
            "WSL",
        ):
            self.assertIn(phrase, text)

    def test_disclosure_template(self):
        text = read(DISCLOSURE)
        for phrase in ("read-only", "broadly", "temporary plaintext editor file", "Do not retry automatically"):
            self.assertIn(phrase, text)

    def test_relative_links_resolve(self):
        for path in FILES:
            for target in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", read(path)):
                self.assertTrue((path.parent / target).is_file(), f"{path.name}: {target}")


if __name__ == "__main__":
    unittest.main()
