"""Offline tests for the trek-family-share helper (no network, no Trek, no browser)."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / ".apm" / "skills" / "trek-family-share"
HELPER = SKILL_DIR / "scripts" / "family_share.py"
FIXTURE = ROOT / "tests" / "fixtures" / "trek-family-share" / "trip-input.json"
SPEC = importlib.util.spec_from_file_location("family_share", HELPER)
fs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fs)

TODAY = "2027-03-01"
# Values in the fixture that must never reach any output.
SECRETS = [
    "QX7Y2Z", "8812345671", "Casa Exemplo", "Exemplo Porto", "Rua Augusta", "1100-048", "€ 189",
    "14A", "12345678", "+351", "912 345 678", "info@example.org", "https://", "Meet Ana", "Car 3",
    "38.722252", "-9.139337", "1,240.50", "AP 131",
]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fs.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


def write_input(folder, data):
    path = Path(folder) / "input.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class ScannerTests(unittest.TestCase):
    def rules(self, text, **kwargs):
        return {hit["rule"] for hit in fs.find_leaks(text, **kwargs)}

    def test_flags_each_kind_of_private_detail(self):
        cases = {
            "Your booking code is ready": "keyword",
            "write to jan@example.com": "email",
            "call +31 6 1234 5678": "phone-or-long-number",
            "Booking 8812345671": "phone-or-long-number",
            "paid € 189,00": "currency",
            "total 420 EUR": "currency",
            "PNR QX7Y2Z": "booking-code",
            "Seat 14A": "seat",
            "Via Isarco, 5/7": "address",
            "Keizersgracht 123": "address",
            "Hauptstraße 5": "address",
            "Stay at 123 North Main Street": "address",
            "10 Downing St": "address",
            "postcode 1012 AB": "postcode",
            "see https://example.org": "url",
            "at 38.722252": "coordinates",
            "flight KL 1234": "flight-number",
        }
        for text, rule in cases.items():
            with self.subTest(text=text):
                self.assertIn(rule, self.rules(text))

    def test_dates_times_and_airport_codes_are_not_leaks(self):
        text = "Sat 10 Apr 2027 · 07:05–09:20 · Amsterdam (AMS) → Lisbon (LIS) · 10–14 Apr 2027, 4 nights"
        self.assertEqual(fs.find_leaks(text), [])

    def test_allowed_tokens_and_flight_numbers(self):
        self.assertEqual(fs.find_leaks("flight EX 1234", allow_flight_numbers=True), [])
        self.assertEqual(fs.find_leaks("flight EX 1234", allow_tokens=["EX1234"]), [])
        self.assertTrue(fs.find_leaks("flight EX 1234"))

    def test_booking_codes_are_caught_in_any_case(self):
        for text in ("Arrival qx7y2z", "Arrival Qx7Y2z", "Arrival QX7Y2Z"):
            with self.subTest(text=text):
                self.assertIn("booking-code", self.rules(text))

    def test_postcodes_beyond_dutch_ones(self):
        for text in ("Lisboa 1100-048", "07026 Olbia", "1012 AB Amsterdam"):
            with self.subTest(text=text):
                self.assertIn("postcode", self.rules(text))

    def test_trailing_currency_signs_and_single_digit_flights(self):
        self.assertIn("seat", self.rules("Car 3 seat 45"))
        self.assertIn("seat", self.rules("Stoel 12"))
        self.assertIn("currency", self.rules("Dinner 189 €"))
        self.assertIn("currency", self.rules("Dinner 45,50€"))
        self.assertIn("flight-number", self.rules("Flight EX 7 to Lisbon"))
        self.assertEqual(fs.find_leaks("Flight EX 7 to Lisbon", allow_flight_numbers=True), [])

    def test_known_references_cannot_be_waived(self):
        hits = fs.find_leaks("Arrival EX 1234", allow_tokens=["EX 1234"], allow_flight_numbers=True,
                             private_values=["EX1234"])
        self.assertEqual([h["rule"] for h in hits], ["booking-reference"])

    def test_prefix_currency_codes_css_text_and_short_references(self):
        self.assertIn("currency", self.rules("Dinner CAD 250"))
        self.assertIn("currency", self.rules("Taxi NOK 300"))
        html = ("<html><head><style>p::after { content: 'QX7Y2Z'; }</style></head>"
                "<body><p>Lisbon</p><p style=\"--x:1; content: 'Seat 14A'\">x</p></body></html>")
        rules = {h["rule"] for h in fs.find_leaks(fs.html_visible_text(html))}
        self.assertTrue({"booking-code", "seat"} <= rules, rules)
        self.assertEqual(fs.private_values_of({"stay": {"confirmation": "ABC"}, "t": {"pnr": "AB/CD"}}),
                         ["AB/CD", "ABC"])
        hits = fs.find_leaks("Arrival abc, then ab/cd", private_values=["ABC", "AB/CD"])
        self.assertEqual(sorted(h["match"] for h in hits), ["ab/cd", "abc"])

    def test_known_booking_references_are_caught_even_when_alphabetic(self):
        hits = fs.find_leaks("Arrival abc-def today", private_values=["ABCDEF"])
        self.assertEqual([h["rule"] for h in hits], ["booking-reference"])
        self.assertEqual(fs.find_leaks("Arrival ABCDEFG", private_values=["ABCDEF"]), [])
        self.assertEqual(fs.private_values_of({"trip": {"confirmation": "ABC DEF"}, "days": [
            {"transports": [{"booking_reference": "XYZQWE", "number": "EX 1234"}]}]}), ["ABCDEF", "XYZQWE"])

    def test_inline_markup_cannot_split_a_value(self):
        text = fs.html_visible_text("<p>QX<b>7Y2Z</b></p><p>Lisbon</p>")
        self.assertIn("QX7Y2Z", text)
        self.assertIn("booking-code", self.rules(text))
        self.assertNotIn("QX7Y2ZLisbon", text)

    def test_number_first_addresses_and_short_phone_numbers(self):
        for text in ("Lunch at 10 rue de Rivoli", "12 Avenue Foch", "3 calle Mayor", "7 rua da Prata"):
            with self.subTest(text=text):
                self.assertIn("address", self.rules(text))
        for text in ("4 place settings", "Day 2 via Porto", "2 avenues"):
            with self.subTest(text=text):
                self.assertNotIn("address", self.rules(text))
        for text in ("Call 22 12 34 56", "tel. 2212 3456", "Bel op 612 345 67", "Ring 22.12.34.56"):
            with self.subTest(text=text):
                self.assertIn("phone-or-long-number", self.rules(text))
        self.assertNotIn("phone-or-long-number", self.rules("Sat 10.04.2027 at 07:05, day 22 of 30"))
        self.assertEqual(fs.phones_of({"stay": {"phone": "+45 22 12 34 56", "hotel": "Casa 1234567"}}),
                         ["123456"])
        hits = fs.find_leaks("Meet at 2212-3456", source_phones=["123456"])
        self.assertEqual([h["rule"] for h in hits], ["phone-or-long-number"])

    def test_css_attr_text_and_spaced_flight_numbers_are_scanned(self):
        html = '<style>p::after { content: attr(id) }</style><p id="ABCDEF">x</p>'
        hits = fs.find_leaks(fs.html_visible_text(html), private_values=["ABCDEF"])
        self.assertEqual([h["rule"] for h in hits], ["booking-reference"])
        self.assertEqual(fs.find_leaks(fs.html_visible_text('<p id="ABCDEF">x</p>'), private_values=["ABCDEF"]), [])
        hits = fs.find_leaks("Arrival on ex   1234", source_flights=["EX1234"])
        self.assertEqual([h["rule"] for h in hits], ["flight-number"])

    def test_short_national_phones_extensions_and_uk_postcodes(self):
        self.assertEqual(fs.phone_tails("+354 555 1234"), {"551234"})
        self.assertEqual(fs.phone_tails("+3545551234"), {"551234"})
        self.assertEqual(fs.phone_tails("+31 20 123 4567 ext. 89"), {"234567"})
        tails = fs.phones_of({"p": {"phone": "+354 555 1234"}, "q": {"tel": "+31 20 123 4567 x 89"}})
        for text in ("Dinner, then 555 1234", "Ask for 020 123 4567"):
            with self.subTest(text=text):
                self.assertIn("phone-or-long-number", self.rules(text, source_phones=tails))
        for text in ("Meet near W1A 1AA", "Walk to SW1A 2AA", "EC1A 1BB"):
            with self.subTest(text=text):
                self.assertIn("postcode", self.rules(text))
        self.assertEqual(fs.find_leaks("Flight AMS to LHR, day 2 of 5"), [])

    def test_all_iso_currency_codes_compact_extensions_and_six_digit_national_numbers(self):
        for text in ("Dinner NZD 250", "Taxi AED 80", "Tea 35 CNY", "Hotel 1.200,50 MXN"):
            with self.subTest(text=text):
                self.assertIn("currency", self.rules(text))
        for text in ("Madrid (MAD) to Lisbon (LIS)", "Top 10 sights", "all 3 days"):
            with self.subTest(text=text):
                self.assertNotIn("currency", self.rules(text))
        for value in ("+354 555 1234 x89", "+354 555 1234ext89", "+354 555 1234 #89"):
            with self.subTest(value=value):
                self.assertEqual(fs.phone_tails(value), {"551234"})
        self.assertEqual(fs.phone_tails("+298212345"), {"212345"})
        tails = fs.phones_of({"a": {"phone": "+354 555 1234 x89"}, "b": {"phone": "+298212345"}})
        for text in ("Dinner, then 555 1234", "Ring Jon on 212 345"):
            with self.subTest(text=text):
                self.assertIn("phone-or-long-number", self.rules(text, source_phones=tails))

    def test_iso_currency_and_known_phone_in_titles_block_the_build(self):
        for title, rule in (("Dinner NZD 250", "currency"), ("Then 362 0034", "phone-or-long-number")):
            with self.subTest(title=title):
                data = fixture()
                data["days"][1]["title"] = title
                with tempfile.TemporaryDirectory() as tmp:
                    src = write_input(tmp, data)
                    code, _, err = run("build", src, "--out-dir", Path(tmp) / "out", "--today", TODAY)
                self.assertEqual(code, 2, err)
                self.assertIn(f'"{rule}"', err)

    def test_reservation_and_loyalty_keys_css_strings_and_json_keys_are_known_values(self):
        values = fs.private_values_of({"t": {"reservation_code": "ABCDEF", "loyalty_id": "12345678",
                                             "member_number": "FB 99 88", "members": ["Ana"]}})
        self.assertEqual(values, ["12345678", "ABCDEF", "FB9988"])
        for html in ("<style>p::after { content: \x27ABC\x27 \x27DEF\x27 }</style><p>x</p>",
                     "<style>p::after { content: \x22\\41 BCDEF\x22 }</style><p>x</p>"):
            with self.subTest(html=html):
                hits = fs.find_leaks(fs.html_visible_text(html), private_values=["ABCDEF"])
                self.assertEqual([h["rule"] for h in hits], ["booking-reference"])
        with tempfile.TemporaryDirectory() as tmp:
            src = write_input(tmp, fixture())
            path = Path(tmp) / "family.json"
            path.write_text(json.dumps({"QX7Y\n2Z": "Lisbon"}), encoding="utf-8")
            code, out, _ = run("scan", path, "--input", src)
            self.assertEqual(code, 2, out)
            self.assertIn("booking-reference", {f["rule"] for f in json.loads(out)["findings"]})

    def test_known_values_are_checked_in_hidden_markup_and_calendar_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_input(tmp, fixture())
            cases = {
                "page.html": '<p id="QX7Y2Z">Lisbon</p><!-- Window 14A -->',
                "trip.ics": "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:QX7Y2Z\r\nSUMMARY:Lisbon\r\n"
                            "END:VEVENT\r\nEND:VCALENDAR\r\n",
                "family.json": json.dumps({"QX7Y2Z": "Lisbon"}),
            }
            for name, content in cases.items():
                with self.subTest(file=name):
                    path = Path(tmp) / name
                    path.write_text(content, encoding="utf-8")
                    self.assertEqual(run("scan", path)[0], 0)
                    code, out, _ = run("scan", path, "--input", src)
                    self.assertEqual(code, 2)
                    self.assertIn("booking-reference", {f["rule"] for f in json.loads(out)["findings"]}, out)
            code, out, _ = run("scan", Path(tmp) / "page.html", "--input", src)
            self.assertIn("seat", {f["rule"] for f in json.loads(out)["findings"]}, out)

    def test_scan_checks_values_under_structural_json_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_input(tmp, fixture())
            path = Path(tmp) / "family.json"
            path.write_text(json.dumps({
                "schema": fs.FAMILY_SCHEMA, "date": "2027-04-10", "kind": "QX7Y2Z",
                "mode": {"note": "Seat 14A"}, "lang": ["Keizersgracht 123"],
            }), encoding="utf-8")
            code, out, _ = run("scan", path, "--input", src)
            self.assertEqual(code, 2)
            rules = {f["rule"] for f in json.loads(out)["findings"]}
            self.assertTrue({"booking-reference", "seat", "address"} <= rules, out)
            path.write_text(json.dumps({"schema": fs.FAMILY_SCHEMA, "date": "2027-04-10", "kind": "stay",
                                        "mode": "flight", "depart_utc": "2027-04-10T05:05:00Z"}), encoding="utf-8")
            self.assertEqual(run("scan", path, "--input", src)[0], 0)

    def test_scan_reads_links_contacts_and_numbers_in_every_format(self):
        cases = {
            "page.html": '<p>Hi</p><a href="mailto:person@example.org">Contact</a><img src="https://x.test/c?id=1">',
            "trip.ics": "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Trip\r\nATTENDEE:mailto:person@example.org\r\n"
                        "URL:https://example.org/?code=QX7Y2Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
            "family.json": json.dumps({"points": [{"label": "Lisbon", "lat": 38.722252, "lng": -9.1}],
                                       "phone": 31612345678}),
        }
        expected = {"page.html": {"email", "url"}, "trip.ics": {"email", "url", "booking-code"},
                    "family.json": {"coordinates", "phone-or-long-number"}}
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in cases.items():
                with self.subTest(file=name):
                    path = Path(tmp) / name
                    path.write_text(content, encoding="utf-8")
                    code, out, _ = run("scan", path)
                    self.assertEqual(code, 2)
                    self.assertTrue(expected[name] <= {f["rule"] for f in json.loads(out)["findings"]}, out)


class SanitizeTests(unittest.TestCase):
    def build(self, *extra, data=None):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_input(tmp, data if data is not None else fixture())
            out = Path(tmp) / "family.json"
            code, _, err = run("sanitize", src, "-o", out, "--today", TODAY, *extra)
            family = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        return code, family, err

    def test_keeps_city_level_plan_and_drops_private_fields(self):
        code, family, err = self.build()
        self.assertEqual(code, 0, err)
        text = json.dumps(family, ensure_ascii=False)
        for secret in SECRETS:
            self.assertNotIn(secret, text)
        day1 = family["days"][0]
        self.assertEqual(day1["staying_in"], "Lisbon, Portugal")
        self.assertEqual([i["name"] for i in day1["items"] if i["kind"] == "place"], ["Praça do Comércio"])
        flight = day1["items"][0]
        self.assertEqual((flight["from"], flight["to"], flight["number"]), ("Amsterdam (AMS)", "Lisbon (LIS)", None))
        self.assertEqual(flight["carrier"], "Example Air")
        for point in family["points"]:
            self.assertEqual(point["lat"], round(point["lat"], 1))
            self.assertEqual(point["lng"], round(point["lng"], 1))

    def test_flight_numbers_only_on_request(self):
        code, family, err = self.build("--include-flight-numbers")
        self.assertEqual(code, 0, err)
        numbers = [i["number"] for d in family["days"] for i in d["items"] if i["kind"] == "transport"]
        self.assertEqual(numbers, ["EX 1234", None, "EX 1235"])
        self.assertEqual(family["allow_tokens"], ["EX 1234", "EX 1235"])

    def test_options_shape_the_output(self):
        code, family, err = self.build("--no-places", "--no-carrier", "--title", "Our trip", "--lang", "nl")
        self.assertEqual(code, 0, err)
        self.assertEqual((family["title"], family["lang"]), ("Our trip", "nl"))
        items = [i for d in family["days"] for i in d["items"]]
        self.assertTrue(items and all(i["kind"] == "transport" and i["carrier"] is None for i in items))
        code, family, _ = self.build("--exclude-place", "praça do comércio", "--max-places-per-day", "1")
        places = [i["name"] for d in family["days"] for i in d["items"] if i["kind"] == "place"]
        self.assertEqual(places, ["Torre de Belém", "Ribeira"])
        code, family, _ = self.build("--exclude-place", "  Praça   do  Comércio ")
        places = [i["name"] for d in family["days"] for i in d["items"] if i["kind"] == "place"]
        self.assertNotIn("Praça do Comércio", places)

    def test_alphabetic_reference_from_the_input_blocks_the_output(self):
        data = fixture()
        data["days"][2]["transports"][0]["confirmation"] = "ABCDEF"
        data["days"][2]["title"] = "Train ABCDEF to Porto"
        code, family, err = self.build(data=data)
        self.assertEqual(code, 2)
        self.assertIsNone(family)
        self.assertIn("booking-reference", err)

    def test_stay_names_never_appear_anywhere(self):
        data = fixture()
        data["trip"]["title"] = "Weekend at Casa Exemplo Lisboa"
        data["days"][0]["title"] = "Check in at casa  exemplo LISBOA"
        # Checkout day without a stay still lists the hotel as a place.
        data["days"][4]["places"] = [
            {"name": "Exemplo Porto Apartments", "category": "Sight"},
            {"name": "Casa  Exemplo Lisboa rooftop bar", "category": "Bar"},
            {"name": "Lisboa", "category": "City"},
        ]
        code, family, err = self.build(data=data)
        self.assertEqual(code, 0, err)
        text = json.dumps(family, ensure_ascii=False).lower()
        self.assertNotIn("exemplo", text)
        self.assertEqual(family["title"], "Weekend at our stay")
        self.assertEqual(family["days"][0]["title"], "Check in at our stay")
        last = [i["name"] for i in family["days"][4]["items"] if i["kind"] == "place"]
        self.assertEqual(last, ["Lisboa"])

    def test_short_stay_names_match_whole_words_only(self):
        data = fixture()
        data["days"][1]["stay"]["name"] = "Inn"
        data["days"][1]["title"] = "Dinner at the Inn"
        data["days"][1]["places"] = [{"name": "Dinner Cruise", "category": "Food"},
                                     {"name": "Inn rooftop bar", "category": "Bar"}]
        code, family, err = self.build(data=data)
        self.assertEqual(code, 0, err)
        self.assertEqual(family["days"][1]["title"], "Dinner at the our stay")
        self.assertEqual([i["name"] for i in family["days"][1]["items"]], ["Dinner Cruise"])

    def test_stay_names_are_redacted_from_carrier_and_category(self):
        data = fixture()
        data["days"][2]["transports"][0]["carrier"] = "Casa Exemplo Lisboa"
        data["days"][1]["places"][0]["category"] = "casa exemplo lisboa"
        code, family, err = self.build(data=data)
        self.assertEqual(code, 0, err)
        self.assertNotIn("exemplo", json.dumps(family, ensure_ascii=False).lower())
        self.assertEqual(family["days"][2]["items"][0]["carrier"], "our stay")
        self.assertEqual(family["days"][1]["items"][0]["category"], "our stay")

    def test_long_stay_names_are_redacted_before_truncation(self):
        long_name = "Casa Exemplo Lisboa Riverside Boutique Apartments and Rooftop Suites"
        data = fixture()
        data["days"][0]["stay"]["name"] = long_name
        data["days"][2]["transports"][0]["carrier"] = long_name
        data["days"][1]["places"][0]["category"] = long_name
        data["days"][1]["places"].append({"name": long_name + " rooftop bar", "category": "Bar"})
        code, family, err = self.build(data=data)
        self.assertEqual(code, 0, err)
        text = json.dumps(family, ensure_ascii=False).lower()
        self.assertNotIn("exemplo", text)
        self.assertNotIn("riverside", text)

    def test_short_numeric_seats_do_not_block_dates_or_styles(self):
        data = fixture()
        data["days"][0]["transports"][0]["seat"] = "12"
        data["days"][2]["transports"][0]["seat"] = "45"
        self.assertEqual(fs.input_checks(data)["source_seats"], [])
        with tempfile.TemporaryDirectory() as tmp:
            src = write_input(tmp, data)
            code, _, err = run("build", src, "--out-dir", Path(tmp) / "out", "--ics", "--today", TODAY)
            self.assertEqual(code, 0, err)
        data["days"][0]["title"] = "Seat 12, then Lisbon"
        code, family, err = self.build(data=data)
        self.assertEqual(code, 2, err)
        self.assertIn('"seat"', err)

    def test_source_seat_values_block_the_build_without_a_seat_word(self):
        data = fixture()
        data["days"][0]["title"] = "Window 14A, then Lisbon"
        code, family, err = self.build(data=data)
        self.assertEqual(code, 2, err)
        self.assertIsNone(family)
        self.assertIn('"seat"', err)

    def test_short_stay_names_are_still_hidden(self):
        data = fixture()
        for day in data["days"]:
            if isinstance(day.get("stay"), dict):
                day["stay"]["name"] = "Lo"
        data["days"][1]["title"] = "Dinner at Lo"
        data["days"][1]["places"].append({"name": "Lo rooftop bar", "category": "Bar"})
        code, family, err = self.build(data=data)
        self.assertEqual(code, 0, err)
        self.assertEqual(family["days"][1]["title"], "Dinner at our stay")
        names = [i.get("name") for d in family["days"] for i in d["items"]]
        self.assertNotIn("Lo rooftop bar", names)

    def test_number_first_addresses_and_short_phone_numbers_in_titles_block_the_build(self):
        for title, rule in (("Lunch at 10 rue de Rivoli", "address"), ("Call 22 12 34 56", "phone-or-long-number")):
            with self.subTest(title=title):
                data = fixture()
                data["days"][1]["title"] = title
                code, family, err = self.build(data=data)
                self.assertEqual(code, 2, err)
                self.assertIsNone(family)
                self.assertIn(f'"{rule}"', err)

    def test_lowercase_source_flight_numbers_are_blocked_when_excluded(self):
        data = fixture()
        data["days"][1]["title"] = "Arrival on ex 1235"
        code, family, err = self.build(data=data)
        self.assertEqual(code, 2)
        self.assertIn('"flight-number"', err)
        code, family, err = self.build("--include-flight-numbers", data=data)
        self.assertEqual(code, 0, err)
        page = Path(tempfile.mkdtemp()) / "edited.html"
        try:
            page.write_text("<p>Arrival on ex 1234</p><p>Za 10 apr</p>", encoding="utf-8")
            src = write_input(page.parent, fixture())
            self.assertEqual(run("scan", page)[0], 0)
            code, out, _ = run("scan", page, "--input", src)
            self.assertEqual(code, 2)
            self.assertEqual([f["rule"] for f in json.loads(out)["findings"]], ["flight-number"])
            self.assertEqual(run("scan", page, "--input", src, "--allow-flight-numbers")[0], 0)
        finally:
            shutil.rmtree(page.parent)

    def test_leak_in_an_allowed_field_blocks_the_output(self):
        data = fixture()
        data["days"][1]["places"][0]["name"] = "Pick up tickets, code ZX9Q7W"
        code, family, err = self.build(data=data)
        self.assertEqual(code, 2)
        self.assertIsNone(family)
        self.assertIn("booking-code", err)
        code, family, err = self.build("--allow-token", "ZX9Q7W", data=data)
        self.assertEqual(code, 0, err)
        # A reference that is in the input can't be waived.
        data["days"][1]["places"][0]["name"] = "Pick up tickets, code QX7Y2Z"
        code, family, err = self.build("--allow-token", "QX7Y2Z", data=data)
        self.assertEqual(code, 2)
        self.assertIn("booking-reference", err)

    def test_known_reference_in_the_allow_list_or_behind_a_newline_is_blocked(self):
        code, family, err = self.build("--allow-token", "QX7Y2Z")
        self.assertEqual(code, 2)
        self.assertIsNone(family)
        self.assertIn("booking-reference", err)
        data = fixture()
        data["days"][0]["title"] = "Arrival\nQX7Y2Z"
        code, family, err = self.build(data=data)
        self.assertEqual(code, 2)
        self.assertIn("QX7Y2Z", err)

    def test_invalid_input_is_an_input_error(self):
        bad_from = fixture()
        bad_from["days"][0]["transports"][0]["from"] = "Amsterdam"
        bad_lists = fixture()
        bad_lists["days"][1]["places"] = {"name": "Torre"}
        bad = [
            {"schema": "something-else"},
            dict(fixture(), trip={"title": "x", "start_date": "2027-04-10", "end_date": "2027-04-01"}),
            dict(fixture(), days=[{"date": "2027-05-01"}]),
            dict(fixture(), days=[{"date": "2027-04-10"}, {"date": "2027-04-10"}]),
            bad_from,
            bad_lists,
            dict(fixture(), days=[{"date": "2027-04-10", "transports": 5}]),
        ]
        for data in bad:
            with self.subTest(data=str(data)[:60]):
                code, family, err = self.build(data=data)
                self.assertEqual(code, 1)
                self.assertIn("Input error", err)

    def test_odd_but_valid_shapes_do_not_crash(self):
        data = fixture()
        data["days"][0]["transports"][0]["type"] = ["flight"]
        data["days"][0]["transports"][0]["from"] = None
        code, family, err = self.build(data=data)
        self.assertEqual(code, 0, err)
        item = family["days"][0]["items"][0]
        self.assertEqual((item["mode"], item["from"], item["to"]), ("transport_other", None, "Lisbon (LIS)"))

    def test_polar_points_keep_a_valid_map(self):
        family = {"points": [{"label": "North", "lat": 89.9, "lng": 10.0, "kind": "stay"}], "legs": []}
        view = fs.map_view(family)
        self.assertGreater(view["north"], view["south"])
        self.assertGreater(view["height"], 0)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        src = write_input(self.dir, fixture())
        code, _, err = run("build", src, "--out-dir", self.dir, "--ics", "--today", TODAY)
        self.assertEqual(code, 0, err)

    def tearDown(self):
        self.tmp.cleanup()

    def test_html_is_self_contained_and_private(self):
        html = (self.dir / "family.html").read_text(encoding="utf-8")
        self.assertNotIn("<script", html.lower())
        self.assertNotRegex(html, r"(src|href)\s*=\s*[\"']?(https?:)?//")
        self.assertNotIn("@import", html)
        self.assertIn("default-src 'none'", html)
        for secret in SECRETS:
            self.assertNotIn(secret, html)
        for expected in ("Spring in Portugal", "Belém and the river", "Torre de Belém", "<svg", "Lisbon (LIS)",
                         "Lisbon, Portugal", "2 nights", "Porto (OPO) → Amsterdam (AMS)"):
            self.assertIn(expected, html)
        code, out, _ = run("scan", self.dir / "family.html")
        self.assertEqual(code, 0, out)

    def test_map_draws_land_routes_and_points(self):
        html = (self.dir / "family.html").read_text(encoding="utf-8")
        svg = re.search(r"<svg.*?</svg>", html, re.S).group(0)
        self.assertEqual(len(re.findall(r'class="leg flight"', svg)), 2)
        self.assertEqual(len(re.findall(r'class="leg ground"', svg)), 1)
        self.assertIn('class="land"', svg)
        self.assertGreaterEqual(len(re.findall(r"<circle", svg)), 6)

    def test_dutch_render(self):
        family = json.loads((self.dir / "family.json").read_text(encoding="utf-8"))
        family["lang"] = "nl"
        html = fs.render_html(family)
        self.assertIn('lang="nl"', html)
        self.assertIn("Dag voor dag", html)
        self.assertIn("za 10 apr 2027", html)

    def test_render_blocks_a_tampered_family_file(self):
        family = json.loads((self.dir / "family.json").read_text(encoding="utf-8"))
        family["days"][0]["title"] = "Door code 4821, wifi password secret"
        path = self.dir / "tampered.json"
        path.write_text(json.dumps(family), encoding="utf-8")
        out = self.dir / "tampered.html"
        code, _, err = run("render", path, "-o", out)
        self.assertEqual(code, 2)
        self.assertFalse(out.exists())
        self.assertIn("keyword", err)

    def test_ics_has_trip_and_timed_flights_only(self):
        raw = (self.dir / "family.ics").read_bytes()
        self.assertIn(b"\r\n", raw)
        ics = raw.decode("utf-8")
        self.assertEqual(ics.count("BEGIN:VEVENT"), 3)
        self.assertIn("DTSTART;VALUE=DATE:20270410", ics)
        self.assertIn("DTEND;VALUE=DATE:20270415", ics)
        self.assertIn("DTSTART:20270410T050500Z", ics)
        self.assertTrue(all(len(line.encode()) <= 75 for line in ics.split("\r\n")))
        for secret in SECRETS:
            self.assertNotIn(secret, fs.ics_text(ics))
        code, out, _ = run("scan", self.dir / "family.ics")
        self.assertEqual(code, 0, out)

    def test_ics_folding_keeps_every_physical_line_within_75_octets(self):
        for line in ("X" * 150, "X" * 149, "é" * 120, "DESCRIPTION:" + "ab✈" * 60):
            with self.subTest(length=len(line.encode())):
                folded = fs._fold(line)
                self.assertTrue(all(len(part.encode()) <= 75 for part in folded.split("\r\n")))
                self.assertEqual(folded.replace("\r\n ", ""), line)

    def test_build_writes_nothing_when_a_later_output_is_blocked(self):
        leaky_calendar = "BEGIN:VCALENDAR\r\nSUMMARY:Seat 14A\r\nEND:VCALENDAR\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            src = write_input(tmp, fixture())
            out = Path(tmp) / "out"
            with patch.object(fs, "render_ics", return_value=leaky_calendar):
                code, _, err = run("build", src, "--out-dir", out, "--ics", "--today", TODAY)
            self.assertEqual(code, 2, err)
            self.assertIn('"blocked": "family.ics"', err)
            self.assertFalse(out.exists() and any(out.iterdir()))

    def test_unordered_utc_times_are_left_out_of_the_calendar(self):
        data = fixture()
        flight = data["days"][0]["transports"][0]
        flight["depart_utc"], flight["arrive_utc"] = "2027-04-10T12:00:00+02:00", "2027-04-10T09:00:00Z"
        with tempfile.TemporaryDirectory() as tmp:
            src = write_input(tmp, data)
            out = Path(tmp) / "out"
            code, _, err = run("build", src, "--out-dir", out, "--ics", "--today", TODAY)
            self.assertEqual(code, 0, err)
            self.assertIn("arrives before it departs", err)
            ics = (out / "family.ics").read_text(encoding="utf-8")
            self.assertEqual(ics.count("BEGIN:VEVENT"), 2)
            self.assertNotIn("20270410T100000Z", ics)

    def test_scan_uses_the_original_input_and_refuses_pdfs(self):
        data = fixture()
        data["days"][0]["stay"]["confirmation"] = "ABCDEF"
        src = write_input(self.dir, data)
        page = self.dir / "edited.html"
        page.write_text("<p>Arrival ABCDEF</p>", encoding="utf-8")
        self.assertEqual(run("scan", page)[0], 0)
        code, out, _ = run("scan", page, "--input", src, "--allow-token", "ABCDEF")
        self.assertEqual(code, 2)
        self.assertEqual([f["rule"] for f in json.loads(out)["findings"]], ["booking-reference"])
        pdf = self.dir / "family.pdf"
        pdf.write_bytes(b"%PDF-1.7\n\xff\xfe")
        code, _, err = run("scan", pdf)
        self.assertEqual(code, 1)
        self.assertIn("scan the HTML", err)

    def test_scan_cli_reports_findings_as_json(self):
        leak = self.dir / "note.txt"
        leak.write_text("Booking reference QX7Y2Z, seat 14A", encoding="utf-8")
        code, out, _ = run("scan", leak)
        self.assertEqual(code, 2)
        report = json.loads(out)
        self.assertFalse(report["clean"])
        self.assertTrue({"keyword", "booking-code", "seat"} <= {f["rule"] for f in report["findings"]})


class PdfTests(unittest.TestCase):
    def test_prints_with_a_hidden_headless_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            html = tmp / "family.html"
            html.write_text("<html><body><p>Lisbon</p></body></html>", encoding="utf-8")
            browser = tmp / "msedge.exe"
            browser.write_text("", encoding="utf-8")
            pdf = tmp / "family.pdf"

            def fake_run(cmd, **kwargs):
                self.assertNotIn("shell", kwargs)
                self.assertEqual(cmd[0], str(browser))
                self.assertIn("--headless=new", cmd)
                target = next(a.split("=", 1)[1] for a in cmd if a.startswith("--print-to-pdf="))
                self.assertNotEqual(Path(target), pdf.resolve())
                self.assertTrue(cmd[-1].startswith("file:"))
                Path(target).write_bytes(b"%PDF-1.7\n")
                return subprocess.CompletedProcess(cmd, 0)

            with patch.object(fs.subprocess, "run", side_effect=fake_run) as mocked:
                code, _, err = run("pdf", html, "-o", pdf, "--browser", browser)
            self.assertEqual(code, 0, err)
            mocked.assert_called_once()
            self.assertEqual(pdf.read_bytes(), b"%PDF-1.7\n")
            self.assertEqual(sorted(p.name for p in tmp.iterdir()), ["family.html", "family.pdf", "msedge.exe"])

    def test_a_print_that_writes_nothing_keeps_the_old_pdf_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            html = tmp / "family.html"
            html.write_text("<p>Lisbon</p>", encoding="utf-8")
            browser = tmp / "msedge.exe"
            browser.write_text("", encoding="utf-8")
            pdf = tmp / "family.pdf"
            pdf.write_bytes(b"%PDF-old\n")
            with patch.object(fs.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
                code, _, err = run("pdf", html, "-o", pdf, "--browser", browser)
            self.assertEqual(code, 3, err)
            self.assertEqual(pdf.read_bytes(), b"%PDF-old\n")

    def test_an_unwritable_output_folder_is_a_tool_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            html = tmp / "family.html"
            html.write_text("<p>Lisbon</p>", encoding="utf-8")
            browser = tmp / "msedge.exe"
            browser.write_text("", encoding="utf-8")
            blocker = tmp / "not-a-folder"
            blocker.write_text("", encoding="utf-8")
            with patch.object(fs.subprocess, "run") as mocked:
                code, _, err = run("pdf", html, "-o", blocker / "family.pdf", "--browser", browser)
            self.assertEqual(code, 3, err)
            self.assertIn("PDF printing failed", err)
            mocked.assert_not_called()

    def test_build_prints_the_pdf_after_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            src = write_input(tmp, fixture())
            browser = tmp / "chrome.exe"
            browser.write_text("", encoding="utf-8")

            def fake_run(cmd, **kwargs):
                Path(cmd[-2].split("=", 1)[1]).write_bytes(b"%PDF-1.7\n")
                return subprocess.CompletedProcess(cmd, 0)

            with patch.object(fs.subprocess, "run", side_effect=fake_run):
                code, _, err = run("build", src, "--out-dir", tmp / "out", "--pdf", "--browser", browser,
                                   "--include-flight-numbers", "--today", TODAY)
            self.assertEqual(code, 0, err)
            self.assertTrue((tmp / "out" / "family.pdf").read_bytes().startswith(b"%PDF-"))
            self.assertIn("EX 1234", (tmp / "out" / "family.html").read_text(encoding="utf-8"))

    def test_refuses_to_print_a_leaky_page_or_without_a_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            html = tmp / "family.html"
            html.write_text("<p>Confirmation QX7Y2Z</p>", encoding="utf-8")
            with patch.object(fs.subprocess, "run") as mocked:
                code, _, _ = run("pdf", html, "-o", tmp / "x.pdf", "--browser", sys.executable)
            self.assertEqual(code, 2)
            mocked.assert_not_called()
            html.write_text("<p>Lisbon</p>", encoding="utf-8")
            code, _, err = run("pdf", html, "-o", tmp / "x.pdf", "--browser", str(tmp / "missing.exe"))
            self.assertEqual(code, 3)
            self.assertIn("No Edge or Chrome", err)


class SkillDocTests(unittest.TestCase):
    def test_skill_documents_the_privacy_contract(self):
        skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        for phrase in ("one Trek MCP session", "--include-flight-numbers", "exit code 2", "input-format.md"):
            self.assertIn(phrase, skill)
        world = json.loads((SKILL_DIR / "assets" / "world-110m.json").read_text(encoding="utf-8"))
        self.assertGreater(len(world["rings"]), 100)


if __name__ == "__main__":
    unittest.main()
