"""Offline tests for the untappd-exporter helper (synthetic fixtures, no network)."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / ".apm" / "skills" / "untappd-exporter"
HELPER = SKILL_DIR / "scripts" / "untappd_export.py"
FIXTURES = ROOT / "tests" / "fixtures" / "untappd-exporter"
SPEC = importlib.util.spec_from_file_location("untappd_export", HELPER)
helper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(helper)

DAY = "2026-12-17"

LEGACY_ROW = {
    "beer_name": "Test Lager", "brewery_name": "Test Brewery", "beer_type": "Lager - Pale",
    "beer_abv": 5.1, "beer_ibu": 0, "comment": "", "venue_name": "Test Bar", "venue_city": "",
    "venue_state": "", "venue_country": "Netherlands", "venue_lat": 52.1, "venue_lng": 5.1,
    "rating_score": 3, "created_at": "2023-10-05 10:39:09",
    "checkin_url": "https://untappd.com/c/900", "beer_url": "https://untappd.com/beer/1",
    "brewery_url": "https://untappd.com/brewery/2", "brewery_country": "Netherlands",
    "brewery_city": "", "brewery_state": "", "flavor_profiles": "light bodied,smooth",
    "purchase_venue": "", "serving_type": "Can", "checkin_id": 900, "bid": 1, "brewery_id": 2,
    "photo_url": None, "global_rating_score": 3.03, "global_weighted_rating_score": 3.04,
    "tagged_friends": "", "total_toasts": 1, "total_comments": 0,
}


class HelperCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="untappd-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.out = self.tmp / "out"

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(HELPER), *args],
            capture_output=True, text=True, encoding="utf-8", check=False, cwd=self.tmp,
        )

    def fallback(self, *extra, pages=FIXTURES, username="owner_name"):
        return self.run_cli(
            "fallback", "--pages", str(pages), "--username", username,
            "--out-dir", str(self.out), "--date", DAY, *extra,
        )

    def official(self, rows, *extra, raw=None):
        source = self.tmp / "from-email.json"
        source.write_text(raw if raw is not None else json.dumps(rows), encoding="utf-8")
        return self.run_cli("official", "--input", str(source), "--out-dir", str(self.out), "--date", DAY, *extra), source

    def read(self, name):
        return json.loads((self.out / name).read_text(encoding="utf-8"))


class FallbackTests(HelperCase):
    def test_normalizes_own_checkins_to_the_official_field_set(self):
        result = self.fallback()
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = self.read(f"untappd-export-{DAY}.json")
        self.assertEqual([r["checkin_id"] for r in rows], [1000000300, 1000000200, 1000000100])
        for row in rows:
            self.assertEqual(list(row), list(helper.OFFICIAL_FIELDS))
            for field in helper.FALLBACK_UNAVAILABLE:
                self.assertIsNone(row[field], field)

        full = rows[0]
        self.assertEqual(full["beer_name"], "Test Pils")
        self.assertEqual(full["brewery_name"], "Test Brewery")
        self.assertEqual(full["venue_name"], "Test Café")
        self.assertEqual(full["comment"], "Crisp and clean & fresh")
        self.assertEqual(full["purchase_venue"], "Test Bottle Shop")
        self.assertEqual(full["serving_type"], "Draft")
        self.assertEqual(full["rating_score"], 3.75)
        self.assertEqual(full["created_at"], "2026-12-01T19:30:00+00:00")
        self.assertEqual(full["checkin_url"], "https://untappd.com/c/1000000300")
        self.assertEqual(full["beer_url"], "https://untappd.com/beer/111")
        self.assertEqual(full["brewery_url"], "https://untappd.com/brewery/222")
        self.assertEqual((full["bid"], full["brewery_id"]), (111, 222))
        self.assertEqual(
            full["photo_url"],
            "https://untappd.s3.amazonaws.com/photos/2026_12_01/0000synthetic_c_1000000300_raw.jpg",
        )
        self.assertEqual(full["tagged_friends"], ["friend_one", "friend_two"])
        self.assertEqual((full["total_toasts"], full["total_comments"]), (3, 1))

    def test_sparse_and_legacy_markup_keeps_known_empties_and_nulls(self):
        self.assertEqual(self.fallback().returncode, 0)
        rows = {r["checkin_id"]: r for r in self.read(f"untappd-export-{DAY}.json")}
        bare = rows[1000000200]
        self.assertEqual((bare["comment"], bare["venue_name"], bare["serving_type"], bare["purchase_venue"]), ("", "", "", ""))
        self.assertIsNone(bare["rating_score"])
        self.assertIsNone(bare["photo_url"])
        self.assertEqual(bare["tagged_friends"], [])
        self.assertEqual(bare["total_comments"], 0)

        legacy = rows[1000000100]
        self.assertEqual(legacy["comment"], "First line\nSecond line\nthird line")
        self.assertEqual(legacy["created_at"], "2015-06-01T22:30:00+00:00")
        self.assertIsNone(legacy["brewery_id"])
        self.assertEqual(legacy["brewery_url"], "https://untappd.com/LegacyBrewery")
        self.assertEqual(legacy["photo_url"], "https://untappd.s3.amazonaws.com/photos/2015_06_01/1111synthetic_raw.jpg")
        self.assertEqual(legacy["total_toasts"], 1204)
        self.assertIsNone(legacy["total_comments"])

    def test_summary_and_manifest_report_counts_without_rows(self):
        result = self.fallback()
        summary = json.loads(result.stdout)
        self.assertEqual(
            {k: summary[k] for k in ("count", "pages", "duplicates", "skipped_other_user", "skipped_unparsed")},
            {"count": 3, "pages": 2, "duplicates": 1, "skipped_other_user": 1, "skipped_unparsed": 1},
        )
        self.assertNotIn("Crisp", result.stdout)
        self.assertNotIn("friend_one", result.stdout)

        manifest = self.read(f"untappd-export-{DAY}.manifest.json")
        self.assertEqual(manifest["mode"], "fallback")
        self.assertEqual(manifest["count"], 3)
        self.assertEqual(manifest["file"], f"untappd-export-{DAY}.json")
        self.assertEqual(manifest["newest_created_at"], "2026-12-01T19:30:00+00:00")
        self.assertEqual(manifest["oldest_created_at"], "2015-06-01T22:30:00+00:00")
        self.assertEqual(manifest["sha256"], helper.sha256_file(self.out / manifest["file"]))

    def test_only_the_signed_in_users_checkins_are_kept(self):
        result = self.fallback(username="other_user")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = self.read(f"untappd-export-{DAY}.json")
        self.assertEqual([r["checkin_id"] for r in rows], [1000000250])

    def test_rejects_missing_pages_and_bad_usernames(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertEqual(self.fallback(pages=empty).returncode, helper.EXIT_INVALID)
        self.assertEqual(self.fallback(username="../x").returncode, helper.EXIT_INVALID)
        self.assertFalse(self.out.exists())

    def test_writes_nothing_when_a_checkin_lacks_its_brewery(self):
        pages = self.tmp / "pages"
        pages.mkdir()
        page = (FIXTURES / "0001-profile.html").read_text(encoding="utf-8")
        page = page.replace('by <a href="/w/test-brewery/222">Test Brewery</a>', "")
        self.assertNotIn("Test Stout</a> by", page)
        (pages / "0001.html").write_text(page, encoding="utf-8")
        result = self.fallback(pages=pages)
        self.assertEqual(result.returncode, helper.EXIT_INVALID)
        self.assertIn("lacks a valid brewery_name", result.stderr)
        self.assertFalse(self.out.exists())


class OfficialTests(HelperCase):
    def test_copies_the_export_byte_for_byte_and_writes_the_manifest(self):
        newer = dict(LEGACY_ROW, checkin_id=901, created_at="2024-02-01T20:00:00+01:00",
                     tagged_friends=["friend_one"], flavor_profiles=["hoppy"])
        raw = json.dumps([newer, LEGACY_ROW], indent=4)
        result, source = self.official(None, raw=raw)
        self.assertEqual(result.returncode, 0, result.stderr)
        export = self.out / f"untappd-export-{DAY}.json"
        self.assertEqual(export.read_bytes(), source.read_bytes())
        manifest = self.read(f"untappd-export-{DAY}.manifest.json")
        self.assertEqual((manifest["mode"], manifest["count"]), ("official", 2))
        self.assertEqual(manifest["newest_created_at"], "2024-02-01T20:00:00+01:00")
        self.assertEqual(manifest["oldest_created_at"], "2023-10-05 10:39:09")
        self.assertEqual(json.loads(result.stdout)["fields_missing_from_some_rows"], [])

    def test_rejects_files_that_are_not_a_checkin_array(self):
        for raw in ("not json", json.dumps({"checkins": []}), json.dumps([{"beer_name": "x"}])):
            with self.subTest(raw=raw[:20]):
                result, _ = self.official(None, raw=raw)
                self.assertEqual(result.returncode, helper.EXIT_INVALID)
        self.assertFalse(self.out.exists())

    def test_rejects_rows_the_loader_would_reject(self):
        cases = {
            "beer_name": dict(LEGACY_ROW, beer_name=None),
            "brewery_name": dict(LEGACY_ROW, brewery_name="  "),
            "created_at": dict(LEGACY_ROW, created_at="not a date"),
            "checkin_id": dict(LEGACY_ROW, checkin_id="abc"),
        }
        for field, row in cases.items():
            with self.subTest(field=field):
                result, _ = self.official([LEGACY_ROW, row])
                self.assertEqual(result.returncode, helper.EXIT_INVALID)
                self.assertIn(f"check-in #1 lacks a valid {field}", result.stderr)
        self.assertFalse(self.out.exists())
        string_id = dict(LEGACY_ROW, checkin_id="900", beer_ibu=None, photo_url="")
        self.assertEqual(self.official([string_id])[0].returncode, 0)


class PrivacyGuardTests(HelperCase):
    def test_refuses_to_write_inside_a_git_work_tree(self):
        repo = self.tmp / "repo"
        (repo / ".git").mkdir(parents=True)
        self.out = repo / "exports"
        result = self.fallback()
        self.assertEqual(result.returncode, helper.EXIT_REFUSED)
        self.assertIn("git work tree", result.stderr)
        self.assertFalse(self.out.exists())

    def test_does_not_overwrite_an_existing_export_without_force(self):
        self.assertEqual(self.official([LEGACY_ROW])[0].returncode, 0)
        self.assertEqual(self.official([LEGACY_ROW])[0].returncode, helper.EXIT_REFUSED)
        self.assertEqual(self.official([LEGACY_ROW], "--force")[0].returncode, 0)

    def test_refuses_symlinked_output_files_even_with_force(self):
        target = self.tmp / "elsewhere.json"
        self.out.mkdir()
        try:
            (self.out / f"untappd-export-{DAY}.json").symlink_to(target)
        except OSError as error:
            self.skipTest(f"symlinks unavailable: {error}")
        for extra in ((), ("--force",)):
            with self.subTest(extra=extra):
                result, _ = self.official([LEGACY_ROW], *extra)
                self.assertEqual(result.returncode, helper.EXIT_REFUSED)
                self.assertIn("symlink", result.stderr)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
