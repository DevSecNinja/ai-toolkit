#!/usr/bin/env python3
"""Turn a Trek trip into a privacy-filtered page that family can read.

The agent maps what Trek returns into the input format in
references/input-format.md. This helper then works offline:

- sanitize  keeps an allow-list of fields, coarsens places to city level and
            writes family.json;
- render    writes one self-contained HTML file with an inline SVG map;
- ics       writes a calendar file with the trip span and timed flights;
- scan      checks a file for booking codes, prices, contact details, exact
            addresses and similar leaks;
- pdf       prints the HTML to PDF with a local headless Edge or Chrome;
- build     runs sanitize, render and optionally ics and pdf in one go.

Every output is scanned before it is written. A hit blocks the output (exit
code 2) and lists what was found, so the owner can fix the trip text or allow
one reviewed token. Standard library only; no network access.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
from html import escape, unescape
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

INPUT_SCHEMA = "trek-family-share/input-v1"
FAMILY_SCHEMA = "trek-family-share/family-v1"
WORLD = Path(__file__).resolve().parent.parent / "assets" / "world-110m.json"

EXIT_OK, EXIT_INPUT, EXIT_LEAK, EXIT_TOOL = 0, 1, 2, 3

MODES = {
    "flight": "✈",
    "train": "🚆",
    "transit": "🚆",
    "bus": "🚌",
    "car": "🚗",
    "taxi": "🚕",
    "bicycle": "🚲",
    "cruise": "🚢",
    "ferry": "⛴",
    "cable_car": "🚡",
    "transport_other": "➜",
}
LODGING_WORDS = (
    "hotel", "accommodation", "lodging", "hostel", "airbnb", "apartment",
    "b&b", "bed and breakfast", "guesthouse", "guest house", "resort", "villa",
    "holiday home", "accommodatie", "verblijf", "appartement", "vakantiehuis",
)
PRIVATE_PLACE_NAMES = {"home", "thuis", "huis", "work", "werk", "office", "kantoor"}

TEXT = {
    "en": {
        "days": "days", "day": "Day", "map": "Route map", "travel": "Getting there and around",
        "sleep": "Where we sleep", "plan": "Day by day", "staying": "Staying in",
        "arrives": "arrives", "made": "Made on", "nights": "nights", "night": "night",
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "months": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        "free": "Free day", "our_stay": "our stay",
    },
    "nl": {
        "days": "dagen", "day": "Dag", "map": "Routekaart", "travel": "Heen, terug en onderweg",
        "sleep": "Waar we slapen", "plan": "Dag voor dag", "staying": "Overnachting in",
        "arrives": "aankomst", "made": "Gemaakt op", "nights": "nachten", "night": "nacht",
        "weekdays": ["ma", "di", "wo", "do", "vr", "za", "zo"],
        "months": ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"],
        "free": "Vrije dag", "our_stay": "ons verblijf",
    },
}


class InputError(Exception):
    """The input file is not usable."""


# --------------------------------------------------------------------------
# Leak scanner


def _rx(pattern: str, flags: int = 0) -> re.Pattern:
    return re.compile(pattern, flags)


KEYWORDS = _rx(
    r"\b(confirmation|booking\s*(ref|reference|code|number|no)|reservation\s*(ref|number|code|no)|"
    r"pnr|e-?ticket|ticket\s*(number|no)|voucher|check-?in\s*code|door\s*code|pin\s*code|"
    r"key\s*code|lock\s*code|wi-?fi\s*password|password|frequent\s*flyer|flying\s*blue|loyalty|"
    r"member(ship)?\s*(number|no|id)|passport|bevestiging(scode|snummer)?|boekingsnummer|"
    r"reserveringsnummer|toegangscode|deurcode|wachtwoord|paspoort)\b",
    re.IGNORECASE,
)
EMAIL = _rx(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
PHONE = _rx(r"(?<![\w])\+?\d[\d ()./-]{6,}\d(?![\w])")
CURRENCY = _rx(
    r"([€$£¥₹]\s?\d)|(\d[\d.,]*\s?[€$£¥₹])|(\d[\d.,]*\s?(eur|euro|euros|usd|gbp|chf|jpy|dkk|sek|nok|aud|cad)\b)|"
    r"\b(eur|euro|euros|usd|gbp|chf|jpy|dkk|sek|nok|aud|cad)\s?\d",
    re.IGNORECASE,
)
# Every active ISO 4217 code plus common aliases; uppercase only, so ordinary words never match.
ISO_CURRENCIES = (
    "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN "
    "BZD CAD CDF CHF CLP CNY COP CRC CUC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL "
    "GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW "
    "KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN "
    "NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK "
    "SGD SHP SLE SLL SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD UYU "
    "UZS VES VND VUV WST XAF XCD XCG XOF XPF YER ZAR ZMW ZWG ZWL RMB NTD"
).split()
ISO_CURRENCY = _rx(
    r"\b(?:" + "|".join(ISO_CURRENCIES) + r")\s?\d|\d[\d.,]*\s?(?:" + "|".join(ISO_CURRENCIES) + r")\b"
)
CODE = _rx(r"\b(?=[A-Z0-9]{5,12}\b)(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{5,12}\b", re.IGNORECASE)
FLIGHT_NUMBER = _rx(r"\b(?:[A-Z]{2}|[A-Z]\d|\d[A-Z])\s?\d{1,4}[A-Z]?\b")
SEAT = _rx(r"\b(seat|seats|stoel|zitplaats|plaats)\s*\d{1,3}\s?[A-K]?\b", re.IGNORECASE)
STREET = _rx(
    r"\b(via|viale|piazza|corso|street|st\.|road|rd\.|avenue|ave\.|lane|drive|calle|carrer|avenida|"
    r"rua|rue|boulevard|blvd\.?|straat|str\.|weg|laan|plein|gracht|kade|singel|dijk|strasse|"
    r"straße|gasse|platz)\b[^\n;]{0,30}?\b\d{1,4}[a-zA-Z]?\b"
    r"|\b\d{1,4}[a-zA-Z]?\s+(?:[A-Z][\w\x27.-]*\s+){1,4}(street|st|road|rd|avenue|ave|lane|ln|drive|dr|"
    r"boulevard|blvd|court|ct|place|pl|way|terrace|crescent|square|sq|parkway|pkwy|highway|hwy)\b"
    r"|\b\w+(straat|gracht|weg|laan|plein|kade|singel|dijk|strasse|straße|gasse|platz)\s+\d{1,4}[a-zA-Z]?\b"
    r"|\b\d{1,4}[a-zA-Z]?,?\s+(?:rue|avenue|av\.|boulevard|bd|all[ée]e|chemin|place|quai|impasse|calle|avenida|"
    r"rua|carrer|travessa|largo|pra[çc]a|plaza|paseo)\s+(?:(?:de|del|della|des|du|da|do|dos|das|di|la|le|les|"
    r"el|saint|sainte|san|santa|sant|st|ste)\b|d\x27|(?-i:[A-ZÀ-Ý]))",
    re.IGNORECASE,
)
# Shorter national phone numbers: after a phone word, or written as four pairs of digits.
PHONE_CONTEXT = _rx(
    r"\b(?:phone|telephone|tel|t[ée]l[ée]phone|telefoon|tel[ée]fono|call|bel|bellen|ring|whatsapp|mobile|"
    r"mobiel|cell|gsm|fax|sms)\b[.:]?\s*(?:(?:on|at|op|naar|nr\.?|number|nummer)\s+)?(\+?\d[\d ()./-]{4,}\d)",
    re.IGNORECASE,
)
PHONE_PAIRS = _rx(r"(?<![\w.:/-])\d{2}([ .-])\d{2}\1\d{2}\1\d{2}(?![\w]|[.:/-]\d)")
NUMBER_RUN = _rx(r"(?<![\w])\+?\d[\d ()./-]{4,}\d(?![\w])")
POSTCODE = _rx(r"\b\d{4} ?[A-Z]{2}\b|\b\d{4}-\d{3}\b|\b\d{5}\b")
# UK postcodes such as W1A 1AA or SW1A 2AA; uppercase only, so ordinary words never match.
UK_POSTCODE = _rx(r"\b(?:[A-Z]{1,2}\d[A-Z\d]?|GIR) ?\d[A-Z]{2}\b")
# Joins separately extracted texts; no rule crosses it, so neighbouring values never combine into a match.
PART_SEP = "\n|\n"
URL = _rx(r"\b(https?://|www\.)|\b(mailto|tel|sms|callto):", re.IGNORECASE)
PRECISE_COORD = _rx(r"-?\d{1,3}\.\d{3,}")


def find_leaks(text: str, allow_tokens=(), allow_flight_numbers: bool = False,
               private_values=(), source_flights=(), source_phones=(), source_seats=(),
               source_postcodes=(), full_text: str | None = None) -> list[dict]:
    """Return every suspicious match in text as a dict with a rule and a match.

    private_values are booking references read from the input (see private_values_of); they
    are matched as whole words in any case, which also catches purely alphabetic references.
    source_flights are the flight numbers of the input; while flight numbers are excluded they
    are matched in any case, so a lowercase copy in a title is caught too. source_seats and
    source_postcodes are the seat and postcode values of the input. source_phones are national
    digit tails of phone-like input values (see phone_tails); any number run containing one is caught.
    full_text is the complete decoded file (markup, hidden attributes and metadata included);
    known input values are looked for there too, while the heuristics only read text.
    """
    allowed = {t.upper().replace(" ", "") for t in allow_tokens if t}
    hits: list[dict] = []

    def add(rule: str, match: str) -> None:
        match = match.strip()
        # Known booking references are never waived by --allow-token or included flight numbers.
        if rule != "booking-reference" and match.upper().replace(" ", "") in allowed:
            return
        item = {"rule": rule, "match": match}
        if item not in hits:
            hits.append(item)

    for rule, pattern in (
        ("keyword", KEYWORDS), ("email", EMAIL), ("currency", CURRENCY), ("currency", ISO_CURRENCY),
        ("seat", SEAT),
        ("address", STREET), ("postcode", POSTCODE), ("postcode", UK_POSTCODE), ("url", URL),
        ("coordinates", PRECISE_COORD),
    ):
        for m in pattern.finditer(text):
            add(rule, m.group(0))
    for m in PHONE.finditer(text):
        if sum(ch.isdigit() for ch in m.group(0)) >= 9:
            add("phone-or-long-number", m.group(0))
    for m in PHONE_CONTEXT.finditer(text):
        if sum(ch.isdigit() for ch in m.group(1)) >= 6:
            add("phone-or-long-number", m.group(1))
    for m in PHONE_PAIRS.finditer(text):
        add("phone-or-long-number", m.group(0))
    tails = {p for p in source_phones if len(p) >= 6}
    for m in NUMBER_RUN.finditer(text) if tails else ():
        digits = re.sub(r"\D", "", m.group(0))
        if any(tail in digits for tail in tails):
            add("phone-or-long-number", m.group(0))
    for m in CODE.finditer(text):
        add("booking-code", m.group(0))
    if not allow_flight_numbers:
        for m in FLIGHT_NUMBER.finditer(text):
            add("flight-number", m.group(0))
    known = [("booking-reference", v) for v in private_values]
    known += [("seat", v) for v in source_seats] + [("postcode", v) for v in source_postcodes]
    if not allow_flight_numbers:
        known += [("flight-number", v) for v in source_flights]
    haystack = text if full_text is None else text + PART_SEP + full_text
    for rule, value in known:
        for m in re.finditer(_loose(value), haystack, re.IGNORECASE):
            add(rule, m.group(0))
    return hits


def _loose(value: str) -> str:
    """Whole-word pattern for a value that tolerates spaces or hyphens between its characters."""
    return r"(?<![A-Za-z0-9])" + r"[\s-]*".join(map(re.escape, value)) + r"(?![A-Za-z0-9])"


def flight_numbers_of(raw) -> list[str]:
    """Flight numbers of the input transports, without spaces."""
    found: set[str] = set()
    days = raw.get("days") if isinstance(raw, dict) else None
    for day in days if isinstance(days, list) else []:
        for t in (day.get("transports") or []) if isinstance(day, dict) else []:
            if isinstance(t, dict) and isinstance(t.get("number"), str):
                value = re.sub(r"[\s-]", "", t["number"]).upper()
                if 3 <= len(value) <= 10 and value.isalnum():
                    found.add(value)
    return sorted(found)


PHONE_KEY = re.compile(r"phone|telefoon|mobiel|mobile|whatsapp|(^|_)(tel|fax|gsm)($|_)", re.IGNORECASE)
PHONE_EXTENSION = re.compile(r"(?<![A-Za-z])(?:extension|ext|toestel|tst|x)(?![A-Za-z])\.?|#", re.IGNORECASE)


def phone_tails(value: str) -> set[str]:
    """The national digit tail of a phone number, which also covers its shorter national forms.

    Extensions (also compact ones such as x89) are cut off first. The tail is the last six digits,
    independent of grouping, so even six-digit national numbers are covered.
    """
    base = PHONE_EXTENSION.split(value, 1)[0]
    digits = re.sub(r"\D", "", base)
    if len(digits) < 6:
        return set()
    return {digits[-6:]}


def _values_under(raw, key_rx: re.Pattern) -> list[str]:
    """String or number values under keys that match key_rx, anywhere in the input."""
    found: list[str] = []

    def walk(node, key=None):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif key and key_rx.search(str(key)) and isinstance(node, (str, int)) and not isinstance(node, bool):
            found.append(str(node))

    walk(raw)
    return found


def phones_of(raw) -> list[str]:
    """National digit tails of values under phone-like keys anywhere in the input."""
    return sorted({t for value in _values_under(raw, PHONE_KEY) for t in phone_tails(value)})


SEAT_KEY = re.compile(r"seat|stoel|zitplaats", re.IGNORECASE)
POSTCODE_KEY = re.compile(r"post_?code|postal|zip", re.IGNORECASE)


def _short_values(raw, key_rx: re.Pattern) -> list[str]:
    """Values under key_rx keys (spaces and hyphens removed) that hold at least one digit.

    Bare numbers of up to three digits are left out: they cannot be told apart from day numbers,
    dates and generated geometry, and the seat rule still catches them after a seat word.
    """
    found = set()
    for value in _values_under(raw, key_rx):
        value = re.sub(r"[\s-]", "", value).upper()
        if value.isdigit() and len(value) <= 3:
            continue
        if 2 <= len(value) <= 40 and any(ch.isdigit() for ch in value):
            found.add(value)
    return sorted(found)


def input_checks(raw) -> dict:
    """Values from the original input that must never reach a shared file."""
    return {"private_values": private_values_of(raw), "source_flights": flight_numbers_of(raw),
            "source_phones": phones_of(raw), "source_seats": _short_values(raw, SEAT_KEY),
            "source_postcodes": _short_values(raw, POSTCODE_KEY)}


PRIVATE_KEY = re.compile(
    r"confirm|reference|booking|pnr|locator|ticket|voucher|record|reservation|loyalty|frequent|flyer|"
    r"passport|membership|member_?(id|number|no|nr|code)",
    re.IGNORECASE,
)


def private_values_of(raw) -> list[str]:
    """Values under reference-like keys anywhere in the input (spaces and hyphens removed)."""
    found: set[str] = set()

    def walk(node, key=None):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif key and PRIVATE_KEY.search(str(key)) and isinstance(node, (str, int)) and not isinstance(node, bool):
            value = re.sub(r"[\s-]", "", str(node))
            if 3 <= len(value) <= 40 and any(ch.isalnum() for ch in value):
                found.add(value.upper())

    walk(raw)
    return sorted(found)


CSS_CONTENT = re.compile(r"content\s*:\s*([^;}]+)", re.IGNORECASE)
CSS_ATTR = re.compile(r"attr\s*\(", re.IGNORECASE)
CSS_STRING = re.compile(r"\x22((?:[^\x22\\]|\\.)*)\x22|\x27((?:[^\x27\\]|\\.)*)\x27", re.DOTALL)
CSS_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\n\r\f]?|\\(.)", re.DOTALL)


def _css_unescape(text: str) -> str:
    def repl(m):
        if m.group(1):
            code = int(m.group(1), 16)
            return chr(code) if 0 < code <= 0x10FFFF else "\ufffd"
        return "" if m.group(2) == "\n" else m.group(2)
    return CSS_ESCAPE.sub(repl, text)


def css_generated_text(css: str) -> list[str]:
    """Values of CSS content declarations, which a browser shows and prints like page text.

    Each value is returned as written and as displayed: string literals decoded and joined, so a
    value split over adjacent strings or hidden behind escapes is scanned whole.
    """
    out = []
    for m in CSS_CONTENT.finditer(css):
        value = m.group(1).strip()
        shown = "".join(_css_unescape(s.group(1) if s.group(1) is not None else s.group(2))
                        for s in CSS_STRING.finditer(value))
        out.append(value)
        if shown and shown != value:
            out.append(shown)
    return out


class _VisibleText(HTMLParser):
    """Collect what a reader can see or follow: text, labels and link or resource targets.

    Text inside one block element is joined without separators, so inline markup such as
    QX<b>7Y2Z</b> cannot split a value; blocks and attribute values are kept apart.
    """

    BLOCK_TAGS = {
        "address", "article", "aside", "blockquote", "body", "br", "dd", "div", "dl", "dt", "figcaption",
        "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "hr", "html", "li",
        "main", "nav", "ol", "p", "pre", "section", "svg", "table", "td", "text", "th", "title", "tr", "ul",
    }
    # Purely structural SVG and layout attributes; every other attribute value is scanned.
    SKIP_ATTRS = {
        "class", "style", "d", "viewbox", "cx", "cy", "r", "x", "y", "x1", "y1", "x2", "y2", "width",
        "height", "fill-rule", "role", "lang", "charset", "id", "points", "transform",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        # Skipped attribute values; scanned too when CSS shows attribute text through attr().
        self.hidden: list[str] = []
        self.uses_attr = False
        self._block: list[str] = []
        self._skip = 0
        self._style = 0

    def css(self, css: str) -> None:
        values = css_generated_text(css)
        self.parts.extend(values)
        if any(CSS_ATTR.search(v) for v in values):
            self.uses_attr = True

    def flush(self) -> None:
        if self._block:
            self.parts.append("".join(self._block))
            self._block = []

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self._skip += 1
        if tag == "style":
            self._style += 1
        if tag in self.BLOCK_TAGS:
            self.flush()
        is_csp = any(n == "http-equiv" and (v or "").lower() == "content-security-policy" for n, v in attrs)
        for name, value in attrs:
            name = name.lower()
            if name == "style" and value:
                self.css(value)
            if not value:
                continue
            if name in self.SKIP_ATTRS or name.startswith("xmlns") or (name == "content" and is_csp):
                self.hidden.append(value)
                continue
            self.parts.append(value)

    def handle_endtag(self, tag):
        if tag in ("style", "script") and self._skip:
            self._skip -= 1
        if tag == "style" and self._style:
            self._style -= 1
        if tag in self.BLOCK_TAGS:
            self.flush()

    def handle_data(self, data):
        if self._style:
            self.css(data)
        elif not self._skip:
            self._block.append(data)


def html_visible_text(html: str) -> str:
    parser = _VisibleText()
    parser.feed(html)
    parser.close()
    parser.flush()
    parts = parser.parts + (parser.hidden if parser.uses_attr else [])
    return PART_SEP.join(p for p in parts if p.strip())


# Structural calendar properties whose values are generated by the helper itself.
ICS_STRUCTURAL_PROPS = {
    "BEGIN", "END", "VERSION", "PRODID", "CALSCALE", "UID", "DTSTAMP", "DTSTART", "DTEND", "TRANSP",
}


def ics_text(ics: str) -> str:
    """Every property value except the structural ones, so links and contacts are scanned too."""
    unfolded = re.sub(r"\r?\n[ \t]", "", ics)
    out = []
    for line in unfolded.splitlines():
        if ":" not in line:
            continue
        head, value = line.split(":", 1)
        if head.split(";", 1)[0].upper() in ICS_STRUCTURAL_PROPS:
            continue
        out.append(value.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";"))
    return PART_SEP.join(out)


def _is_iso_date(value) -> bool:
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


# Helper-generated fields: their value is skipped only when it has the expected structural form.
STRUCTURAL_CHECKS = {
    "schema": lambda v: v in (INPUT_SCHEMA, FAMILY_SCHEMA),
    "lang": lambda v: isinstance(v, str) and v in TEXT,
    "date": _is_iso_date, "start_date": _is_iso_date, "end_date": _is_iso_date,
    "arrive_date": _is_iso_date, "generated_on": _is_iso_date,
    "depart_time": lambda v: isinstance(v, str) and opt_time(v) == v,
    "arrive_time": lambda v: isinstance(v, str) and opt_time(v) == v,
    "depart_utc": lambda v: isinstance(v, str) and opt_utc(v) == v,
    "arrive_utc": lambda v: isinstance(v, str) and opt_utc(v) == v,
    "mode": lambda v: isinstance(v, str) and v in MODES,
    "kind": lambda v: v in ("transport", "place", "stay"),
    "allow_flight_numbers": lambda v: isinstance(v, bool),
}


def json_text(value, key: str | None = None) -> str:
    """Strings and numbers (coordinates included) of a JSON document, minus valid helper-generated fields.

    A structural key with an unexpected value (text, objects or lists) is scanned like any other field.
    """
    check = STRUCTURAL_CHECKS.get(key)
    if check and check(value):
        return ""
    if isinstance(value, dict):
        return PART_SEP.join(t for k, v in value.items() if (t := json_text(v, k)))
    if isinstance(value, list):
        return PART_SEP.join(t for v in value if (t := json_text(v, key)))
    if isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return repr(value)
    return value if isinstance(value, str) else ""


def ics_full_text(ics: str) -> str:
    """Every unfolded calendar line, structural properties included, with text escapes decoded."""
    unfolded = re.sub(r"\r?\n[ \t]", "", ics)
    return unfolded.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";")


def json_all_text(value) -> str:
    """Every decoded key and scalar of a JSON document, each kept apart, for known-value checks."""
    if isinstance(value, dict):
        return PART_SEP.join(p for k, v in value.items() for p in (str(k), json_all_text(v)) if p)
    if isinstance(value, list):
        return PART_SEP.join(p for v in value if (p := json_all_text(v)))
    if value is None or isinstance(value, bool):
        return ""
    return str(value)


def full_text_for(kind: str, content) -> str:
    """The complete decoded content of an HTML, ICS or JSON output, for known-value checks."""
    if kind == "html":
        return unescape(content)
    if kind == "ics":
        return ics_full_text(content)
    return json_all_text(content)


def full_for_scan(path: Path, content: str) -> str:
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        return full_text_for("html", content)
    if suffix == ".ics":
        return full_text_for("ics", content)
    if suffix == ".json":
        try:
            return full_text_for("json", json.loads(content))
        except json.JSONDecodeError:
            return content
    return content


def text_for_scan(path: Path, content: str) -> str:
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        return html_visible_text(content)
    if suffix == ".ics":
        return ics_text(content)
    if suffix == ".json":
        try:
            return json_text(json.loads(content))
        except json.JSONDecodeError:
            return content
    return content


# --------------------------------------------------------------------------
# Sanitize


def clean(value, max_len: int = 80) -> str | None:
    if not isinstance(value, str):
        return None
    # Control characters (newlines, tabs) become spaces, so they can never glue two words together.
    text = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in value)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    return text if len(text) <= max_len else text[: max_len - 1].rstrip() + "…"


def iso_date(value, field: str) -> str:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as exc:
        raise InputError(f"{field} must be a YYYY-MM-DD date, got {value!r}") from exc


def opt_time(value) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value) else None


def opt_utc(value) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def coord(lat, lng) -> tuple[float, float] | None:
    if isinstance(lat, bool) or isinstance(lng, bool):
        return None
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return round(float(lat), 1), round(float(lng), 1)


def city_label(obj) -> str | None:
    if not isinstance(obj, dict):
        return None
    city = clean(obj.get("city"), 40)
    if not city:
        return None
    code = obj.get("code")
    if isinstance(code, str) and re.fullmatch(r"[A-Z]{3}", code):
        return f"{city} ({code})"
    return city


def is_lodging(category: str | None) -> bool:
    return bool(category) and any(word in category.lower() for word in LODGING_WORDS)


def norm_flight_number(value) -> str | None:
    if not isinstance(value, str):
        return None
    m = re.fullmatch(r"\s*([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{1,4}[A-Z]?)\s*", value.upper())
    return f"{m.group(1)} {m.group(2)}" if m else None


def sanitize(raw: dict, opts: argparse.Namespace) -> dict:
    if not isinstance(raw, dict) or raw.get("schema") != INPUT_SCHEMA:
        raise InputError(f'input "schema" must be "{INPUT_SCHEMA}"')
    trip = raw.get("trip")
    if not isinstance(trip, dict):
        raise InputError('input needs a "trip" object')
    start = iso_date(trip.get("start_date"), "trip.start_date")
    end = iso_date(trip.get("end_date"), "trip.end_date")
    if end < start:
        raise InputError("trip.end_date is before trip.start_date")
    title = clean(opts.title, 200) or clean(trip.get("title"), 200)
    if not title:
        raise InputError("the trip needs a title (trip.title or --title)")
    days_in = raw.get("days")
    if not isinstance(days_in, list):
        raise InputError('input needs a "days" list')

    excluded = {n.lower() for name in (opts.exclude_place or []) if (n := clean(name, 60))}
    lodging = sorted({
        n for d in days_in
        if isinstance(d, dict) and isinstance(d.get("stay"), dict)
        and (n := clean(d["stay"].get("name"), 200))
    }, key=len, reverse=True)
    lodging_rx = [re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, n.split())) + r"(?!\w)", re.IGNORECASE)
                  for n in lodging]

    def redact(text: str | None, max_len: int) -> str | None:
        """Replace the name of any stay on the trip, so titles never reveal where the owner sleeps."""
        if not text:
            return text
        for pattern in lodging_rx:
            text = pattern.sub(TEXT[opts.lang]["our_stay"], text)
        return clean(text, max_len)

    title = redact(title, 80)
    flight_numbers: list[str] = []
    points: dict[tuple, dict] = {}
    legs: list[dict] = []
    days: list[dict] = []
    seen_dates: set[str] = set()

    def add_point(label: str | None, where: tuple[float, float] | None, kind: str) -> None:
        if not label or not where:
            return
        key = (label, where)
        rank = {"stay": 0, "transport": 1, "place": 2}
        if key not in points or rank[kind] < rank[points[key]["kind"]]:
            points[key] = {"label": label, "lat": where[0], "lng": where[1], "kind": kind}

    for index, day in enumerate(days_in):
        if not isinstance(day, dict):
            raise InputError(f"days[{index}] must be an object")
        day_date = iso_date(day.get("date"), f"days[{index}].date")
        if not start <= day_date <= end:
            raise InputError(f"days[{index}].date {day_date} is outside the trip")
        if day_date in seen_dates:
            raise InputError(f"days[{index}].date {day_date} appears twice")
        seen_dates.add(day_date)

        stay = day.get("stay") if isinstance(day.get("stay"), dict) else None
        staying_in = None
        if stay:
            staying_in = clean(stay.get("city"), 40)
            country = clean(stay.get("country"), 40)
            if staying_in and country and country.lower() != staying_in.lower():
                staying_in = f"{staying_in}, {country}"
            add_point(clean(stay.get("city"), 40), coord(stay.get("lat"), stay.get("lng")), "stay")

        items: list[dict] = []
        transports = day.get("transports")
        if transports is not None and not isinstance(transports, list):
            raise InputError(f"days[{index}].transports must be a list")
        for t_index, t in enumerate(transports or []):
            if not isinstance(t, dict):
                continue
            where = f"days[{index}].transports[{t_index}]"
            for side in ("from", "to"):
                if t.get(side) is not None and not isinstance(t[side], dict):
                    raise InputError(f"{where}.{side} must be an object or null")
            kind = t.get("type")
            mode = kind if isinstance(kind, str) and kind in MODES else "transport_other"
            origin, dest = city_label(t.get("from")), city_label(t.get("to"))
            if not origin and not dest:
                continue
            item = {
                "kind": "transport", "mode": mode, "from": origin, "to": dest,
                "depart_time": opt_time(t.get("depart_time")), "arrive_time": opt_time(t.get("arrive_time")),
                "arrive_date": None, "depart_utc": opt_utc(t.get("depart_utc")),
                "arrive_utc": opt_utc(t.get("arrive_utc")), "carrier": None, "number": None,
            }
            if item["depart_utc"] and item["arrive_utc"] and item["arrive_utc"] <= item["depart_utc"]:
                print(f"Warning: {where} arrives before it departs in UTC; left out of the calendar file.",
                      file=sys.stderr)
                item["depart_utc"] = item["arrive_utc"] = None
            if t.get("arrive_date"):
                arrive = iso_date(t["arrive_date"], f"days[{index}].transports.arrive_date")
                item["arrive_date"] = arrive if arrive != day_date else None
            if not opts.no_carrier:
                item["carrier"] = redact(clean(t.get("carrier"), 200), 40)
            if mode == "flight" and opts.include_flight_numbers:
                item["number"] = norm_flight_number(t.get("number"))
                if item["number"]:
                    flight_numbers.append(item["number"])
            items.append(item)
            ends = [t.get("from"), t.get("to")]
            spots = [coord(e.get("lat"), e.get("lng")) if isinstance(e, dict) else None for e in ends]
            for label, spot in zip((clean(e.get("city"), 40) if isinstance(e, dict) else None for e in ends), spots):
                add_point(label, spot, "transport")
            if spots[0] and spots[1] and spots[0] != spots[1]:
                legs.append({"mode": mode, "from": list(spots[0]), "to": list(spots[1])})

        places = day.get("places")
        if places is not None and not isinstance(places, list):
            raise InputError(f"days[{index}].places must be a list")
        if not opts.no_places:
            kept = 0
            for p in places or []:
                if not isinstance(p, dict) or kept >= opts.max_places_per_day:
                    continue
                full_name = clean(p.get("name"), 200)
                name = clean(full_name, 60)
                category = redact(clean(p.get("category"), 200), 30)
                if not name or name.lower() in excluded:
                    continue
                # Check the full name, so a long hotel name cannot slip through as a truncated prefix.
                if any(pattern.search(full_name) or full_name.lower() == n.lower()
                       for pattern, n in zip(lodging_rx, lodging)):
                    continue
                if name.lower() in PRIVATE_PLACE_NAMES or is_lodging(category):
                    continue
                items.append({"kind": "place", "name": name, "category": category})
                add_point(name, coord(p.get("lat"), p.get("lng")), "place")
                kept += 1

        days.append({"date": day_date, "title": redact(clean(day.get("title"), 200), 60),
                     "staying_in": staying_in, "items": items})

    days.sort(key=lambda d: d["date"])
    return {
        "schema": FAMILY_SCHEMA,
        "lang": opts.lang,
        "title": title,
        "subtitle": redact(clean(opts.subtitle, 200), 140),
        "start_date": start,
        "end_date": end,
        "contact_note": redact(clean(opts.contact_note, 260), 200),
        "generated_on": opts.today or date.today().isoformat(),
        "allow_flight_numbers": bool(opts.include_flight_numbers),
        "allow_tokens": sorted(set(flight_numbers) | {t.strip() for t in opts.allow_token or [] if t.strip()}),
        "days": days,
        "points": list(points.values()),
        "legs": legs,
    }


def load_family(path: Path) -> dict:
    data = load_json(path)
    if not isinstance(data, dict) or data.get("schema") != FAMILY_SCHEMA:
        raise InputError(f'{path} is not a family file ("schema" must be "{FAMILY_SCHEMA}")')
    for key in ("title", "start_date", "end_date", "days", "points", "legs"):
        if key not in data:
            raise InputError(f'{path} misses "{key}"')
    if data.get("lang") not in TEXT:
        raise InputError(f'{path} has an unknown "lang"')
    return data


def policy(family: dict, extra_tokens=()) -> dict:
    return {
        "allow_tokens": list(family.get("allow_tokens") or []) + list(extra_tokens or []),
        "allow_flight_numbers": bool(family.get("allow_flight_numbers")),
    }


# --------------------------------------------------------------------------
# Map


def _great_circle(a, b, steps: int = 48):
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = 2 * math.asin(math.sqrt(
        math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2))
    if d == 0:
        return [a]
    pts = []
    for i in range(steps + 1):
        f = i / steps
        k1, k2 = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
        x = k1 * math.cos(lat1) * math.cos(lng1) + k2 * math.cos(lat2) * math.cos(lng2)
        y = k1 * math.cos(lat1) * math.sin(lng1) + k2 * math.cos(lat2) * math.sin(lng2)
        z = k1 * math.sin(lat1) + k2 * math.sin(lat2)
        pts.append((math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))))
    return pts


def map_view(family: dict, width: int = 800):
    coords = [(p["lat"], p["lng"]) for p in family["points"]]
    for leg in family["legs"]:
        coords += [tuple(leg["from"]), tuple(leg["to"])]
        if leg["mode"] == "flight":
            coords += _great_circle(leg["from"], leg["to"], 16)
    if not coords:
        return None
    # Polar points fall outside the drawn latitude range; clamp them so the bounds stay ordered.
    lats = [max(-80.0, min(80.0, c[0])) for c in coords]
    lngs = [c[1] for c in coords]
    if max(lngs) - min(lngs) > 180:
        south, north, west, east = -58.0, 78.0, -180.0, 180.0
    else:
        south, north, west, east = min(lats), max(lats), min(lngs), max(lngs)
        lat_pad = max((north - south) * 0.15, 1.5)
        lng_pad = max((east - west) * 0.15, 1.5)
        south, north = max(south - lat_pad, -85.0), min(north + lat_pad, 85.0)
        west, east = max(west - lng_pad, -180.0), min(east + lng_pad, 180.0)
    scale_x = math.cos(math.radians((south + north) / 2))
    ratio = (north - south) / max((east - west) * scale_x, 1e-6)
    if ratio < 0.45:
        grow = ((east - west) * scale_x * 0.45 - (north - south)) / 2
        south, north = max(south - grow, -85.0), min(north + grow, 85.0)
    elif ratio > 0.8:
        grow = ((north - south) / 0.8 / scale_x - (east - west)) / 2
        west, east = max(west - grow, -180.0), min(east + grow, 180.0)
    k = width / ((east - west) * scale_x)
    height = round((north - south) * k)
    return {"south": south, "north": north, "west": west, "east": east, "k": k, "sx": scale_x,
            "width": width, "height": height}


def _xy(view, lat, lng):
    return round((lng - view["west"]) * view["sx"] * view["k"], 1), round((view["north"] - lat) * view["k"], 1)


def _path(view, pts) -> str:
    out, prev = [], None
    for lat, lng in pts:
        x, y = _xy(view, lat, lng)
        cmd = "M" if prev is None or abs(lng - prev) > 180 else "L"
        out.append(f"{cmd}{x} {y}")
        prev = lng
    return " ".join(out)


def render_map(family: dict, label: str) -> str:
    view = map_view(family)
    if not view:
        return ""
    world = load_json(WORLD)["rings"]
    land = []
    for ring in world:
        lngs, lats = ring[0::2], ring[1::2]
        if max(lngs) < view["west"] - 5 or min(lngs) > view["east"] + 5:
            continue
        if max(lats) < view["south"] - 5 or min(lats) > view["north"] + 5:
            continue
        land.append(_path(view, list(zip(lats, lngs))) + "Z")
    parts = [
        f'<svg class="map" viewBox="0 0 {view["width"]} {view["height"]}" role="img" '
        f'aria-label="{escape(label)}" xmlns="http://www.w3.org/2000/svg">',
        f'<rect class="sea" width="{view["width"]}" height="{view["height"]}"/>',
        f'<path class="land" fill-rule="evenodd" d="{" ".join(land)}"/>',
    ]
    for leg in family["legs"]:
        if leg["mode"] == "flight":
            parts.append(f'<path class="leg flight" d="{_path(view, _great_circle(leg["from"], leg["to"]))}"/>')
        else:
            (x1, y1), (x2, y2) = _xy(view, *leg["from"]), _xy(view, *leg["to"])
            parts.append(f'<path class="leg ground" d="M{x1} {y1} L{x2} {y2}"/>')
    labelled = set()
    for p in sorted(family["points"], key=lambda p: {"place": 0, "transport": 1, "stay": 2}[p["kind"]]):
        x, y = _xy(view, p["lat"], p["lng"])
        radius = {"stay": 6, "transport": 4.5, "place": 3.5}[p["kind"]]
        parts.append(f'<circle class="pt {p["kind"]}" cx="{x}" cy="{y}" r="{radius}"/>')
        if p["kind"] != "place" and p["label"] not in labelled:
            labelled.add(p["label"])
            parts.append(f'<text class="lbl" x="{round(x + 9, 1)}" y="{round(y + 4, 1)}">{escape(p["label"])}</text>')
    parts.append("</svg>")
    return "".join(parts)


# --------------------------------------------------------------------------
# Render


CSS = """
:root{--bg:#f4efe4;--surface:#fffdf7;--ink:#17332d;--muted:#65746c;--accent:#df6e4c;
--line:rgba(23,51,45,.13);--hero:linear-gradient(132deg,#164f48 0%,#257568 55%,#d69569 150%);
--hero-ink:#fffaf0;--sea:#cfe6e0;--land:#f0deae;--radius:20px;--display:Georgia,"Times New Roman",serif}
@media (prefers-color-scheme:dark){:root{--bg:#090b0e;--surface:#12161b;--ink:#eee9de;--muted:#999d9f;
--accent:#d6aa5f;--line:rgba(238,233,222,.12);--hero:linear-gradient(120deg,#101820 0%,#1e3437 50%,#6e5434 130%);
--hero-ink:#f5efe4;--sea:#172a30;--land:#3c4038}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:17px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:16px}
.hero{background:var(--hero);color:var(--hero-ink);border-radius:var(--radius);padding:28px 24px}
.hero h1{font-family:var(--display);font-size:2.1rem;line-height:1.15;margin:.2em 0}
.eyebrow{text-transform:uppercase;letter-spacing:.08em;font-size:.8rem;opacity:.85;margin:0}
.subtitle{margin:.3em 0 0;opacity:.95}
section{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);
padding:18px 20px;margin-top:16px}
h2{font-family:var(--display);font-size:1.35rem;margin:0 0 .6em}
ul{margin:0;padding-left:0;list-style:none}li{padding:.35em 0;border-bottom:1px solid var(--line)}
li:last-child{border-bottom:0}.muted{color:var(--muted)}.icon{display:inline-block;width:1.6em}
.map{width:100%;height:auto;display:block;border-radius:12px}.sea{fill:var(--sea)}
.land{fill:var(--land);stroke:var(--line);stroke-width:.6}
.leg{fill:none;stroke:var(--accent);stroke-width:2.2;stroke-linecap:round}
.leg.ground{stroke-dasharray:6 5}.pt{fill:var(--accent);stroke:var(--surface);stroke-width:2}
.pt.place{fill:var(--muted)}.lbl{font:600 14px system-ui,sans-serif;fill:var(--ink);
paint-order:stroke;stroke:var(--surface);stroke-width:3px}
.day{border-top:1px solid var(--line);padding:14px 0}.day:first-of-type{border-top:0;padding-top:0}
.day h3{margin:0;font-size:1.1rem}.day .when{color:var(--muted);font-size:.9rem;margin:0}
.day ul{margin-top:.5em}.stay{margin:.4em 0 0}
footer{color:var(--muted);font-size:.9rem;text-align:center;padding:18px 8px}
@media print{:root{--bg:#fff;--surface:#fff;--ink:#111;--muted:#555;--line:#ccc;--hero:#fff;--hero-ink:#111;
--sea:#e8f1f4;--land:#ece4cf}body{font-size:13pt}.hero{border:1px solid #ccc}
section{break-inside:avoid-page}.day{break-inside:avoid}.page-per-day .day{break-before:page}}
"""


def fmt_date(iso: str, t: dict, year: bool = True) -> str:
    d = date.fromisoformat(iso)
    text = f"{t['weekdays'][d.weekday()]} {d.day} {t['months'][d.month - 1]}"
    return f"{text} {d.year}" if year else text


def fmt_range(start: str, end: str, t: dict) -> str:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if a == b:
        return f"{a.day} {t['months'][a.month - 1]} {a.year}"
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}–{b.day} {t['months'][a.month - 1]} {a.year}"
    left = f"{a.day} {t['months'][a.month - 1]}" + ("" if a.year == b.year else f" {a.year}")
    return f"{left} – {b.day} {t['months'][b.month - 1]} {b.year}"


def transport_line(item: dict, t: dict, with_date: str | None = None) -> str:
    route = " → ".join(x for x in (item["from"], item["to"]) if x)
    when = ""
    if item["depart_time"]:
        when = item["depart_time"]
        if item["arrive_time"]:
            when += f"–{item['arrive_time']}"
            if item["arrive_date"]:
                when += f" ({t['arrives']} {fmt_date(item['arrive_date'], t, False)})"
    extra = " ".join(x for x in (item["carrier"], item["number"]) if x)
    bits = [escape(route)]
    if with_date:
        bits.insert(0, f'<span class="muted">{escape(with_date)}</span>')
    if when:
        bits.append(f'<span class="muted">{escape(when)}</span>')
    if extra:
        bits.append(f'<span class="muted">{escape(extra)}</span>')
    return f'<span class="icon" aria-hidden="true">{MODES.get(item["mode"], "➜")}</span>' + " · ".join(bits)


def stays_summary(days: list[dict], t: dict) -> list[tuple[str, str]]:
    """City and date span, such as 26–31 Aug 2026, 5 nights, per run of consecutive nights in one place."""
    runs: list[list] = []
    for day in days:
        city = day["staying_in"]
        if not city:
            continue
        if runs and runs[-1][0] == city and date.fromisoformat(runs[-1][2]) + timedelta(days=1) == date.fromisoformat(day["date"]):
            runs[-1][2] = day["date"]
        else:
            runs.append([city, day["date"], day["date"]])
    lines = []
    for city, first, last in runs:
        nights = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
        word = t["night"] if nights == 1 else t["nights"]
        checkout = (date.fromisoformat(last) + timedelta(days=1)).isoformat()
        lines.append((city, f"{fmt_range(first, checkout, t)}, {nights} {word}"))
    return lines


def render_html(family: dict, page_per_day: bool = False) -> str:
    t = TEXT[family["lang"]]
    n_days = (date.fromisoformat(family["end_date"]) - date.fromisoformat(family["start_date"])).days + 1
    title = escape(family["title"])
    out = [
        "<!doctype html>",
        f'<html lang="{family["lang"]}"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\">",
        '<meta name="referrer" content="no-referrer"><meta name="robots" content="noindex,nofollow">',
        f"<title>{title}</title><style>{CSS}</style></head>",
        f'<body class="{"page-per-day" if page_per_day else ""}"><main>',
        f'<header class="hero"><p class="eyebrow">{escape(fmt_range(family["start_date"], family["end_date"], t))}'
        f' · {n_days} {t["days"]}</p><h1>{title}</h1>',
    ]
    if family.get("subtitle"):
        out.append(f'<p class="subtitle">{escape(family["subtitle"])}</p>')
    out.append("</header>")

    svg = render_map(family, t["map"])
    if svg:
        out.append(f'<section><h2>{t["map"]}</h2>{svg}</section>')

    transports = [(d, i) for d in family["days"] for i in d["items"] if i["kind"] == "transport"]
    if transports:
        out.append(f'<section><h2>{t["travel"]}</h2><ul>')
        out += [f"<li>{transport_line(i, t, fmt_date(d['date'], t, False))}</li>" for d, i in transports]
        out.append("</ul></section>")
    stays = stays_summary(family["days"], t)
    if stays:
        out.append(f'<section><h2>{t["sleep"]}</h2><ul>')
        out += [f'<li>{escape(city)} · <span class="muted">{escape(span)}</span></li>' for city, span in stays]
        out.append("</ul></section>")

    out.append(f'<section><h2>{t["plan"]}</h2>')
    start = date.fromisoformat(family["start_date"])
    for day in family["days"]:
        number = (date.fromisoformat(day["date"]) - start).days + 1
        first_route = next((" → ".join(x for x in (i["from"], i["to"]) if x)
                            for i in day["items"] if i["kind"] == "transport"), None)
        heading = day["title"] or first_route or (day["staying_in"] if day["items"] else t["free"]) or t["free"]
        out.append(f'<article class="day"><p class="when">{t["day"]} {number} · {escape(fmt_date(day["date"], t))}</p>'
                   f"<h3>{escape(heading)}</h3>")
        if day["staying_in"]:
            out.append(f'<p class="stay muted">{t["staying"]} {escape(day["staying_in"])}</p>')
        if day["items"]:
            out.append("<ul>")
            for item in day["items"]:
                if item["kind"] == "transport":
                    out.append(f"<li>{transport_line(item, t)}</li>")
                else:
                    category = f' <span class="muted">· {escape(item["category"])}</span>' if item["category"] else ""
                    out.append(f'<li><span class="icon" aria-hidden="true">•</span>{escape(item["name"])}{category}</li>')
            out.append("</ul>")
        out.append("</article>")
    out.append("</section><footer>")
    if family.get("contact_note"):
        out.append(f"<p>{escape(family['contact_note'])}</p>")
    out.append(f'<p>{t["made"]} {escape(fmt_date(family["generated_on"], t))}</p></footer></main></body></html>')
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# ICS


def _ics_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Fold to 75 octets per physical line; continuation lines start with a space, so carry 74."""
    data, out, limit = line.encode("utf-8"), [], 75
    while len(data) > limit:
        cut = limit
        while cut and (data[cut] & 0xC0) == 0x80:
            cut -= 1
        out.append(data[:cut].decode("utf-8"))
        data = data[cut:]
        limit = 74
    out.append(data.decode("utf-8"))
    return "\r\n ".join(out)


def render_ics(family: dict) -> str:
    t = TEXT[family["lang"]]
    stamp = family["generated_on"].replace("-", "") + "T000000Z"
    seed = hashlib.sha256(f'{family["title"]}|{family["start_date"]}'.encode()).hexdigest()[:16]
    end_excl = (date.fromisoformat(family["end_date"]) + timedelta(days=1)).isoformat().replace("-", "")
    stays = [f"{city}: {span}" for city, span in stays_summary(family["days"], t)]
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ai-toolkit//trek-family-share//EN", "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_ics_escape(family['title'])}",
        "BEGIN:VEVENT", f"UID:trip-{seed}@trek-family-share", f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{family['start_date'].replace('-', '')}", f"DTEND;VALUE=DATE:{end_excl}",
        f"SUMMARY:{_ics_escape(family['title'])}",
    ]
    if stays:
        description = t["sleep"] + ":\n" + "\n".join(stays)
        lines.append(f"DESCRIPTION:{_ics_escape(description)}")
    lines += ["TRANSP:TRANSPARENT", "END:VEVENT"]
    count = 0
    for day in family["days"]:
        for item in day["items"]:
            if item["kind"] != "transport" or not (item["depart_utc"] and item["arrive_utc"]):
                continue
            count += 1
            route = " → ".join(x for x in (item["from"], item["to"]) if x)
            extra = " ".join(x for x in (item["carrier"], item["number"]) if x)
            summary = f"{MODES.get(item['mode'], '➜')} {route}" + (f" ({extra})" if extra else "")
            lines += [
                "BEGIN:VEVENT", f"UID:leg-{seed}-{count}@trek-family-share", f"DTSTAMP:{stamp}",
                f"DTSTART:{item['depart_utc'].replace('-', '').replace(':', '')}",
                f"DTEND:{item['arrive_utc'].replace('-', '').replace(':', '')}",
                f"SUMMARY:{_ics_escape(summary)}", "END:VEVENT",
            ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


# --------------------------------------------------------------------------
# PDF


def find_browser(explicit: str | None) -> str | None:
    if explicit:
        return explicit if Path(explicit).is_file() else None
    candidates = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates += [Path(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                           Path(base, "Google", "Chrome", "Application", "chrome.exe")]
    candidates += [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                   Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def print_pdf(html_path: Path, pdf_path: Path, browser: str) -> None:
    with tempfile.TemporaryDirectory(prefix="family-share-") as profile:
        cmd = [
            browser, "--headless=new", "--disable-gpu", "--disable-extensions", "--no-first-run",
            "--no-default-browser-check", "--no-pdf-header-footer", f"--user-data-dir={profile}",
            f"--print-to-pdf={pdf_path.resolve()}", html_path.resolve().as_uri(),
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        subprocess.run(cmd, check=True, timeout=120, capture_output=True, creationflags=flags)


# --------------------------------------------------------------------------
# CLI


def load_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InputError(f"{path} does not exist") from exc
    except json.JSONDecodeError as exc:
        raise InputError(f"{path} is not valid JSON: {exc}") from exc


def report_leaks(where: str, hits: list[dict]) -> int:
    print(json.dumps({"blocked": where, "findings": hits}, ensure_ascii=False, indent=2), file=sys.stderr)
    print(f"Blocked: {len(hits)} possible private detail(s) in {where}. Fix the trip text, drop the item "
          "with --exclude-place, or allow one reviewed token with --allow-token.", file=sys.stderr)
    return EXIT_LEAK


def write_text(path: Path, text: str, newline: str = "\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline=newline) as fh:
        fh.write(text)


def do_sanitize(args) -> tuple[int, dict | None, dict]:
    raw = load_json(args.input)
    family = sanitize(raw, args)
    checks = input_checks(raw)
    hits = find_leaks(json_text(family), family["allow_tokens"], family["allow_flight_numbers"], **checks,
                      full_text=full_text_for("json", family))
    if hits:
        return report_leaks("family.json", hits), None, checks
    return EXIT_OK, family, checks


def cmd_sanitize(args) -> int:
    code, family, _ = do_sanitize(args)
    if family is not None:
        write_text(args.output, json.dumps(family, ensure_ascii=False, indent=2) + "\n")
        print(f"Wrote {args.output}", file=sys.stderr)
    return code


def safe_render(family: dict, out: Path, page_per_day: bool, extra_tokens) -> int:
    html = render_html(family, page_per_day)
    hits = find_leaks(html_visible_text(html), **policy(family, extra_tokens), full_text=full_text_for("html", html))
    if hits:
        return report_leaks(out.name, hits)
    write_text(out, html)
    print(f"Wrote {out}", file=sys.stderr)
    return EXIT_OK


def safe_ics(family: dict, out: Path, extra_tokens) -> int:
    ics = render_ics(family)
    hits = find_leaks(ics_text(ics), **policy(family, extra_tokens), full_text=full_text_for("ics", ics))
    if hits:
        return report_leaks(out.name, hits)
    write_text(out, ics, newline="")
    print(f"Wrote {out}", file=sys.stderr)
    return EXIT_OK


def safe_pdf(html_path: Path, pdf_path: Path, browser_arg: str | None, tokens, allow_flights: bool,
             checks=None) -> int:
    page = html_path.read_text(encoding="utf-8")
    hits = find_leaks(html_visible_text(page), tokens, allow_flights, **(checks or {}),
                      full_text=full_text_for("html", page))
    if hits:
        return report_leaks(html_path.name, hits)
    browser = find_browser(browser_arg)
    if not browser:
        print("No Edge or Chrome found; pass --browser PATH, or open the HTML and print it to PDF.", file=sys.stderr)
        return EXIT_TOOL
    # Print to a fresh file next to the target and replace the target only when it holds a new PDF.
    fresh: Path | None = None
    code = EXIT_OK
    try:
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=f".{pdf_path.stem}-", suffix=".pdf", dir=pdf_path.parent)
        os.close(fd)
        fresh = Path(name)
        fresh.unlink()
        print_pdf(html_path, fresh, browser)
        if not fresh.is_file() or fresh.read_bytes()[:5] != b"%PDF-":
            print("PDF printing produced no PDF.", file=sys.stderr)
            code = EXIT_TOOL
        else:
            os.replace(fresh, pdf_path)
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"PDF printing failed: {exc}", file=sys.stderr)
        code = EXIT_TOOL
    if fresh is not None:
        try:
            fresh.unlink(missing_ok=True)
        except OSError as exc:
            print(f"Could not remove the temporary file {fresh}: {exc}", file=sys.stderr)
    if code == EXIT_OK:
        print(f"Wrote {pdf_path}", file=sys.stderr)
    return code


def cmd_render(args) -> int:
    return safe_render(load_family(args.family), args.output, args.page_per_day, args.allow_token)


def cmd_ics(args) -> int:
    return safe_ics(load_family(args.family), args.output, args.allow_token)


def checks_from(path: Path | None) -> dict:
    """Booking references, flight and phone numbers of the original local input, for checking edited files."""
    return input_checks(load_json(path)) if path else {}


def cmd_scan(args) -> int:
    if args.file.suffix.lower() == ".pdf":
        raise InputError("scan reads HTML, ICS, JSON and text files; scan the HTML the PDF was printed from "
                         "and open the PDF itself to check it")
    try:
        content = args.file.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read {args.file}: {exc}") from exc
    hits = find_leaks(text_for_scan(args.file, content), args.allow_token or [], args.allow_flight_numbers,
                      **checks_from(args.input), full_text=full_for_scan(args.file, content))
    print(json.dumps({"file": str(args.file), "clean": not hits, "findings": hits}, ensure_ascii=False, indent=2))
    return EXIT_LEAK if hits else EXIT_OK


def cmd_pdf(args) -> int:
    if not args.html.is_file():
        raise InputError(f"{args.html} does not exist")
    return safe_pdf(args.html, args.output, args.browser, args.allow_token or [], args.allow_flight_numbers,
                    checks_from(args.input))


def cmd_build(args) -> int:
    code, family, checks = do_sanitize(args)
    if family is None:
        return code
    # Render and scan every requested text output first; write nothing unless all are clean.
    rules = policy(family)
    outputs = {"family.json": (json.dumps(family, ensure_ascii=False, indent=2) + "\n", "\n")}
    html = render_html(family, args.page_per_day)
    hits = find_leaks(html_visible_text(html), **rules, **checks, full_text=full_text_for("html", html))
    if hits:
        return report_leaks("family.html", hits)
    outputs["family.html"] = (html, "\n")
    if args.ics:
        ics = render_ics(family)
        hits = find_leaks(ics_text(ics), **rules, **checks, full_text=full_text_for("ics", ics))
        if hits:
            return report_leaks("family.ics", hits)
        outputs["family.ics"] = (ics, "")
    out = args.out_dir
    for name, (text, newline) in outputs.items():
        write_text(out / name, text, newline=newline)
        print(f"Wrote {out / name}", file=sys.stderr)
    if args.pdf:
        return safe_pdf(out / "family.html", out / "family.pdf", args.browser,
                        rules["allow_tokens"], rules["allow_flight_numbers"], checks)
    return EXIT_OK


def sanitize_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--lang", choices=sorted(TEXT), default="en", help="page language (default en)")
    parser.add_argument("--title", help="title to show instead of the Trek trip title")
    parser.add_argument("--subtitle", help="one line under the title, written by the owner")
    parser.add_argument("--contact-note", help="a short line for the footer, e.g. how to reach us")
    parser.add_argument("--include-flight-numbers", action="store_true",
                        help="show flight numbers so family can track flights (off by default)")
    parser.add_argument("--no-carrier", action="store_true", help="leave out airline and operator names")
    parser.add_argument("--no-places", action="store_true", help="show travel and stays only")
    parser.add_argument("--max-places-per-day", type=int, default=6, help="places listed per day (default 6)")
    parser.add_argument("--exclude-place", action="append", metavar="NAME", help="leave out this place (repeatable)")
    parser.add_argument("--allow-token", action="append", metavar="TOKEN",
                        help="allow one reviewed token the scanner flags (repeatable)")
    parser.add_argument("--today", help=argparse.SUPPRESS)


class Parser(argparse.ArgumentParser):
    """Usage errors exit with 1, so exit code 2 always means a blocked leak."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_INPUT, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)

    p = sub.add_parser("sanitize", help="input JSON -> privacy-filtered family.json")
    p.add_argument("input", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    sanitize_options(p)
    p.set_defaults(func=cmd_sanitize)

    p = sub.add_parser("render", help="family.json -> self-contained HTML")
    p.add_argument("family", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--page-per-day", action="store_true", help="start each day on a new printed page")
    p.add_argument("--allow-token", action="append", metavar="TOKEN")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("ics", help="family.json -> calendar file (trip span and timed transports)")
    p.add_argument("family", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--allow-token", action="append", metavar="TOKEN")
    p.set_defaults(func=cmd_ics)

    p = sub.add_parser("scan", help="check an HTML, ICS, JSON or text file for private details")
    p.add_argument("file", type=Path)
    p.add_argument("--input", type=Path, help="the original input.json, to also block its booking references")
    p.add_argument("--allow-flight-numbers", action="store_true")
    p.add_argument("--allow-token", action="append", metavar="TOKEN")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("pdf", help="print a scanned HTML file to PDF with headless Edge or Chrome")
    p.add_argument("html", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--input", type=Path, help="the original input.json, to also block its booking references")
    p.add_argument("--browser", help="path to msedge, chrome or chromium")
    p.add_argument("--allow-flight-numbers", action="store_true")
    p.add_argument("--allow-token", action="append", metavar="TOKEN")
    p.set_defaults(func=cmd_pdf)

    p = sub.add_parser("build", help="sanitize + render (+ ics, + pdf) into one folder")
    p.add_argument("input", type=Path)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--page-per-day", action="store_true")
    p.add_argument("--ics", action="store_true", help="also write family.ics")
    p.add_argument("--pdf", action="store_true", help="also print family.pdf")
    p.add_argument("--browser", help="path to msedge, chrome or chromium")
    sanitize_options(p)
    p.set_defaults(func=cmd_build)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "max_places_per_day", 1) < 0:
        print("--max-places-per-day must be 0 or more", file=sys.stderr)
        return EXIT_INPUT
    if getattr(args, "today", None):
        try:
            args.today = date.fromisoformat(args.today).isoformat()
        except ValueError:
            print("--today must be YYYY-MM-DD", file=sys.stderr)
            return EXIT_INPUT
    try:
        return args.func(args)
    except InputError as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return EXIT_INPUT


if __name__ == "__main__":
    sys.exit(main())
