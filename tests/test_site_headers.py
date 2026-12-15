"""Keep each site/ page's Cloudflare `_headers` CSP in step with the page.

The pages are self-contained HTML with inline scripts. Their Content Security
Policy allows those scripts by SHA-256 hash, so editing a <script> without
updating `_headers` silently breaks the page in production (the browser blocks
the script). This test fails until the hashes match, and checks that the local
files a page references (favicon, social preview image) are deployed with it.
Standard library only.
"""

import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


class PageParser(HTMLParser):
    """Collect inline script bodies, local references and social image URLs."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.scripts = []
        self.local_refs = []
        self.social_images = []
        self._script = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            self._script = [] if "src" not in attrs else None
            if "src" in attrs:
                self.local_refs.append(attrs["src"])
        if tag in ("link", "img") and (attrs.get("href") or attrs.get("src")):
            self.local_refs.append(attrs.get("href") or attrs.get("src"))
        if tag == "meta" and (attrs.get("property") or attrs.get("name")) in ("og:image", "twitter:image"):
            self.social_images.append(attrs.get("content", ""))

    def handle_data(self, data):
        if self._script is not None:
            self._script.append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")

    def handle_endtag(self, tag):
        if tag == "script" and self._script is not None:
            self.scripts.append("".join(self._script))
            self._script = None


def csp_directives(headers_text):
    """Return the CSP directives of the `/*` rule in a Cloudflare _headers file."""
    match = re.search(r"(?mi)^[ \t]+Content-Security-Policy:[ \t]*(.+)$", headers_text)
    if not match:
        return {}
    directives = {}
    for part in match.group(1).split(";"):
        tokens = part.split()
        if tokens:
            directives[tokens[0].lower()] = tokens[1:]
    return directives


def script_hash(body):
    return "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'"


def csp_problems(html, headers_text):
    """Inline scripts the CSP doesn't allow, and unsafe script sources."""
    parser = PageParser()
    parser.feed(html)
    directives = csp_directives(headers_text)
    if not directives:
        return ["_headers has no Content-Security-Policy"]
    sources = directives.get("script-src", directives.get("default-src", []))
    problems = [f"script-src allows {s}" for s in sources if s in ("'unsafe-inline'", "'unsafe-eval'", "*")]
    for body in parser.scripts:
        if script_hash(body) not in sources:
            problems.append(f"inline script {script_hash(body)} is not in script-src")
    return problems


def missing_local_files(page_dir, html):
    """Local files the page references that don't exist in its folder."""
    parser = PageParser()
    parser.feed(html)
    paths = []
    for ref in parser.local_refs:
        parts = urlsplit(ref)
        if not parts.scheme and not parts.netloc and parts.path:
            paths.append(parts.path.lstrip("/"))
    for url in parser.social_images:
        paths.append(urlsplit(url).path.lstrip("/"))
    return [p for p in paths if not (page_dir / p).is_file()]


class DetectorTests(unittest.TestCase):
    HTML = "<html><head><link rel=icon href=favicon.svg></head><body><script>run(1 && 2)</script></body></html>"

    def headers(self, sources):
        return f"/*\n  Content-Security-Policy: default-src 'none'; script-src {sources}\n"

    def test_hash_of_the_raw_script_text_passes(self):
        self.assertEqual(csp_problems(self.HTML, self.headers(script_hash("run(1 && 2)"))), [])

    def test_changed_script_is_reported(self):
        stale = self.headers(script_hash("run(1)"))
        self.assertEqual(len(csp_problems(self.HTML, stale)), 1)

    def test_unsafe_inline_is_reported(self):
        sources = "'unsafe-inline' " + script_hash("run(1 && 2)")
        self.assertIn("script-src allows 'unsafe-inline'", csp_problems(self.HTML, self.headers(sources)))

    def test_missing_csp_is_reported(self):
        self.assertTrue(csp_problems(self.HTML, "/*\n  X-Content-Type-Options: nosniff\n"))


class SiteTests(unittest.TestCase):
    def pages(self):
        pages = sorted(p.parent for p in SITE.glob("*/_headers"))
        self.assertTrue(pages, "no site/<page>/_headers found")
        return pages

    def test_csp_allows_every_inline_script(self):
        for page in self.pages():
            with self.subTest(page=page.name):
                html = (page / "index.html").read_text(encoding="utf-8")
                headers = (page / "_headers").read_text(encoding="utf-8")
                self.assertEqual(
                    csp_problems(html, headers),
                    [],
                    f"Update script-src in site/{page.name}/_headers with the new hash(es).",
                )

    def test_referenced_local_files_exist(self):
        for page in self.pages():
            with self.subTest(page=page.name):
                html = (page / "index.html").read_text(encoding="utf-8")
                self.assertEqual(missing_local_files(page, html), [])


if __name__ == "__main__":
    unittest.main()
