#!/usr/bin/env python3
"""Read-only: list version updates Renovate brought in, with embedded release notes.

Finds merged (and optionally open) Renovate pull requests in explicitly scoped
github.com repositories, parses each PR's update table into package from->to
ranges, skips digest/pin/lock-file-only updates, collapses consecutive bumps of
the same package into one range and extracts the release notes Renovate
embedded in the PR body, per release. It then checks the notes against the
upstream GitHub release list to flag releases the embedded notes leave out.
It only issues GET requests. Fetched text is untrusted data; keyword hints are
not a classification of the change.
"""

import argparse
import base64
import binascii
from datetime import date, datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote


HOST = "github.com"
SCHEMA = 1
DEFAULT_AUTHORS = ["renovate[bot]"]
SEARCH_CAP = 1000
DEFAULT_NOTES_CHARS = 3000
MAX_RELEASE_PAGES = 5
LARGE_RANGE = 15
MAX_PIN_FILES = 5
MIN_BANNER_CHARS = 80
SKIP_TYPES = {
    "digest": "digest-only update",
    "pin": "pin-only update",
    "pindigest": "digest pin",
    "lockfilemaintenance": "lock file maintenance",
    "lockfileupdate": "lock file update",
    "rollback": "rollback (downgrade)",
}
RANK = {"major": 3, "minor": 2, "patch": 1}
# Explicit version updates are never reclassified as digests (e.g. date-stamp tags).
VERSION_TYPES = {"major", "minor", "patch", "bump", "replacement"}
KIND_BY_DEP_TYPE = {"action": "github-action", "workflow": "github-action", "tools": "tool"}
REGISTRY_PREFIXES = ("index.docker.io/", "registry-1.docker.io/", "docker.io/")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
LOGIN_RE = re.compile(r"^[A-Za-z0-9-]+(\[bot\])?$")
LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
URL_RE = re.compile(r"<?https?://[^\s>)]+>?")
SEPARATOR_RE = re.compile(r"^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*(:?-{3,}:?\s*)?$")
DETAILS_TAG_RE = re.compile(r"<(/?)details\b[^>]*>", re.I)
SUMMARY_RE = re.compile(r"^\s*<summary>(.*?)</summary>", re.S | re.I)
# Renovate's own release heading: ### [`v1.2.3`](url) with an optional ": title".
LINKED_HEADING_RE = re.compile(r"^#{2,4}\s+\[`(?P<version>[^`\n]*\d[^`\n]*)`\]\((?P<url>[^)\s]+)\)", re.M)
BARE_HEADING_RE = re.compile(r"^#{2,4}\s+`?(?P<version>v?\d[\w.+-]*)`?\s*$", re.M)
HEADING_RE = re.compile(r"^(#{1,6})\s")
COMPARE_RE = re.compile(r"\[Compare Source\]\(([^)\s]+)\)")
VERSION_NUM_RE = re.compile(r"\d+(?:\.\d+)*")
PRERELEASE_RE = re.compile(r"[-.+_]?(alpha|beta|rc|pre|dev|nightly|canary|snapshot)\b", re.I)
# Sections that hold credits, install steps or artifact lists rather than changes.
DROP_SECTION_RE = re.compile(
    r"^#{1,6}\s*[^\w\n]*\s*(?:sha-?\d+\s+)?(?:thanks|new contributors|contributors|installation|install(?:ing)?|"
    r"downloads?|verif(?:y|ying|ication)|checksums?|signatures?|assets|binaries|"
    r"(?:docker|container) images?|artifacts|provenance|sbom|attestations?)\b",
    re.I,
)
BOILERPLATE_RES = (
    re.compile(r"<!--.*?-->", re.S),
    re.compile(r"^\s*\[Compare Source\]\([^)]*\)\s*$", re.M),
    re.compile(r"^\s*\*\*Full Changelog\*\*:.*$", re.M),
    re.compile(r"^\s*[*-]\s*@\S+ made their first contribution.*$", re.M),
)
BOT_MENTION = r"@\[(?:[^\]\\]|\\.)*(?:\\?\[[^\]]*\\?\])?\]\([^)\s]*\)"
ATTRIBUTION_RE = re.compile(
    r"\s+by\s+(?:\[@[^\]]+\]\([^)\s]*\)|" + BOT_MENTION + r"|@[\w-]+(?:\[bot\])?)"
    r"|\s*\(\[@[^\]]+\]\([^)\s]*\)\)"
    r"|\s*\[@[^\]]+\]\([^)\s]*\)"
    r"|(?<![\w\]`/])\[@[\w-]+(?:\[bot\])?\](?![\[(])\s*(?:-\s*)?"
    r"|\s*" + BOT_MENTION,
    re.I,
)
HASH_RE = re.compile(r"\b[0-9a-f]{40,128}\b", re.I)
EMPTY_FENCE_RE = re.compile(r"```[^\n]*\n(?:[ \t]*\n)*[ \t]*```")
COMMENT_LINE_RE = re.compile(r"^\s*(#|//|--|;|<!--)")
POINTER_RE = re.compile(r"change ?log|release[ -]?notes", re.I)
POINTER_PROSE_RE = re.compile(
    r"\b(see|read|check|refer to|full|complete)\b.{0,40}\b(change ?log|release notes)\b"
    r"|\b(change ?log|release notes)\b.{0,60}\b(contains?|available|below|here|linked)\b",
    re.I,
)
BLANK_RUN_RE = re.compile(r"\n(?:[ \t]*\n){2,}")
POINTER_URL_RE = re.compile(r"https?://\S*(change ?log|/releases?/|/discussions/|release-notes)", re.I)
INSTRUCTION_RE = re.compile(
    # Install or verification steps only; feature subjects such as "SBOM attestations" stay content.
    r"\b(cosign\s+verify|gpg\s+--verify|sha256sum\b|shasum\s+-a|docker\s+pull\s|brew\s+install|"
    r"apt(-get)?\s+install|curl\s+-|wget\s+https?)"
    r"|\b(to\s+)?verify\s+(the|that|this|release|signatures?|image|binar|checksums?|attestations?)\b",
    re.I,
)
WORD_RE = re.compile(r"[A-Za-z]{2,}")
SECRETISH_RE = re.compile(r"secret|credential|\.sops\.|(^|/)\.env|\.env$|\.(key|pem|p12|pfx)$", re.I)
REGISTRY_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?/", re.I)
SIGNALS = {
    "breaking": re.compile(r"breaking|backwards?[- ]incompatible", re.I),
    "deprecation": re.compile(r"deprecat", re.I),
    "experimental": re.compile(r"experimental|preview|\bbeta\b|\balpha\b", re.I),
    "security": re.compile(r"security|\bCVE-\d|\bGHSA-|vulnerab", re.I),
    "feature": re.compile(r"\bfeat(ure)?s?\b|\badd(s|ed)?\b|\bnew\b|\bintroduc|\bsupport(s|ed)? for\b", re.I),
}
COVERAGE_STATUSES = ("complete", "thin", "partial", "none", "unverified")


class Refusal(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Refusal(message)


class Progress:
    """One-line progress messages on stderr, so long runs aren't silent."""

    def __init__(self, quiet=False):
        self.quiet = quiet

    def __call__(self, message):
        if not self.quiet:
            print(f"[radar] {message}", file=sys.stderr, flush=True)


class GitHub:
    """Minimal read-only gh wrapper: every call is an HTTP GET."""

    def call(self, args):
        # gh doesn't page or prompt when stdout is captured, so the inherited
        # environment (for gh's own authentication) is used unchanged.
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = subprocess.run(
                ["gh", "api", "--hostname", HOST, "--method", "GET", *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                check=False,
                **kwargs,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Refusal(f"gh unavailable or timed out: {exc}") from exc
        require(result.returncode == 0, f"gh failed: {result.stderr.strip()}")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise Refusal("gh returned invalid JSON") from exc

    def search(self, query):
        """Return (items, complete) for an issue/PR search, up to the API cap."""
        items, page, complete = [], 1, True
        while True:
            data = self.call([
                "search/issues", "-f", f"q={query}", "-f", "per_page=100",
                "-f", f"page={page}", "-f", "sort=created", "-f", "order=asc",
            ])
            require(isinstance(data, dict), "search response is not an object")
            batch = data.get("items")
            require(isinstance(batch, list), "search items are unreadable")
            items.extend(batch)
            total = data.get("total_count")
            if data.get("incomplete_results"):
                complete = False
            if not isinstance(total, int):
                complete = False
                total = len(items)
            if total > SEARCH_CAP:
                complete = False
            if len(batch) < 100 or len(items) >= min(total, SEARCH_CAP):
                return items, complete
            page += 1

    def repo_info(self, repo):
        data = self.call([f"repos/{repo}"])
        require(isinstance(data, dict), "repository response is not an object")
        return data

    def files(self, repo, number):
        names, page = [], 1
        while True:
            rows = self.call([f"repos/{repo}/pulls/{number}/files", "-f", "per_page=100", "-f", f"page={page}"])
            require(isinstance(rows, list), "PR files page is not a list")
            names.extend(row["filename"] for row in rows if isinstance(row, dict) and row.get("filename"))
            if len(rows) < 100 or page >= 30:
                return names
            page += 1

    def releases_page(self, repo, page):
        rows = self.call([f"repos/{repo}/releases", "-f", "per_page=100", "-f", f"page={page}"])
        require(isinstance(rows, list), "releases page is not a list")
        return [row for row in rows if isinstance(row, dict) and row.get("tag_name")]

    def file_text(self, repo, path):
        """Current default-branch content of one file, or None if it isn't a readable file."""
        data = self.call([f"repos/{repo}/contents/{quote(path)}"])
        if not isinstance(data, dict) or data.get("type") != "file" or data.get("encoding") != "base64":
            return None
        try:
            return base64.b64decode(data.get("content") or "").decode("utf-8", "replace")
        except (ValueError, binascii.Error):
            return None


def search_author(login):
    return f"app/{login[:-5]}" if login.endswith("[bot]") else login


def repo_from_url(url):
    match = re.search(r"/repos/([^/]+/[^/]+)$", url or "")
    return match.group(1) if match else None


def normalize_item(item):
    """Turn a REST search item into the helper's PR record."""
    pull = item.get("pull_request") or {}
    user = item.get("user") or {}
    merged_at = pull.get("merged_at")
    state = "merged" if merged_at else ("open" if item.get("state") == "open" else "closed")
    return {
        "repo": repo_from_url(item.get("repository_url")),
        "number": item.get("number"),
        "url": item.get("html_url"),
        "title": item.get("title") or "",
        "body": item.get("body") or "",
        "state": state,
        "merged_at": merged_at,
        "created_at": item.get("created_at"),
        "author": user.get("login"),
        "author_type": user.get("type"),
    }


def clean_text(text):
    return (
        (text or "")
        .replace("&#8203;", "")
        .replace("\u200b", "")
        .replace("https://redirect.github.com/", "https://github.com/")
    )


def split_cells(line):
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped)]


def parse_table(body):
    """Return the rows of Renovate's update table as header->cell dicts, or None."""
    lines = clean_text(body).splitlines()
    for index, line in enumerate(lines[:-1]):
        if not line.strip().startswith("|") or not SEPARATOR_RE.match(lines[index + 1]):
            continue
        header = split_cells(line)
        if "Change" not in header:
            continue
        rows = []
        for row in lines[index + 2:]:
            if not row.strip().startswith("|"):
                break
            cells = split_cells(row)
            rows.append(dict(zip(header, cells + [""] * (len(header) - len(cells)))))
        return rows
    return None


def strip_code(value):
    return re.sub(r"\s+", " ", (value or "").replace("`", "")).strip()


def parse_package(cell):
    cell = cell or ""
    links = LINK_RE.findall(cell)
    if links and cell.lstrip().startswith("["):
        name = strip_code(links[0][0])
    else:
        name = strip_code(LINK_RE.sub("", cell).split("(")[0])
    source = next((url for text, url in links if text.strip().lower() == "source"), None)
    if source is None and links:
        source = links[0][1]
    return name, source


def parse_change(cell):
    # npm-style tables wrap the whole change in a diff link: keep the label only.
    text = LINK_RE.sub(lambda m: m.group(1), cell or "")
    if "\u2192" in text:
        before, after = text.split("\u2192", 1)
    elif "->" in text:
        before, after = text.split("->", 1)
    else:
        before, after = "", text
    return strip_code(before) or None, strip_code(after) or None


def infer_kind(package, dep_type, title):
    """Best-effort dependency kind from the package name, Renovate's Type column or the PR title."""
    if REGISTRY_RE.match(package or ""):
        return "container-image"
    by_type = KIND_BY_DEP_TYPE.get((dep_type or "").lower())
    if by_type:
        return by_type
    title = (title or "").lower()
    if re.search(r"\b(image|container|docker)\b", title):
        return "container-image"
    if re.search(r"\b(action|github-action)\b", title):
        return "github-action"
    if re.search(r"\b(tool|mise)\b", title):
        return "tool"
    return None


def canonical_package(package):
    """Lower-case name without Docker Hub's implicit registry and library prefixes."""
    name = (package or "").lower()
    for prefix in REGISTRY_PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return name[len("library/"):] if name.startswith("library/") else name


def version_key(value):
    value = (value or "").split("@", 1)[0].strip().lower()
    return value[1:] if value.startswith("v") and value[1:2].isdigit() else value


def version_parts(value):
    match = VERSION_NUM_RE.search((value or "").split("@", 1)[0])
    return [int(part) for part in match.group(0).split(".")] if match else None


def version_tuple(value):
    """Leading numeric version as a comparable tuple (trailing zeros dropped), or None."""
    parts = version_parts(value)
    if parts is None:
        return None
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def release_line(value):
    """Release line used to spot backports: everything but the last version component."""
    parts = version_parts(value) or []
    return tuple(parts[:-1]) if len(parts) > 1 else tuple(parts)


def tag_prefix(tag):
    match = VERSION_NUM_RE.search(tag or "")
    prefix = (tag[:match.start()] if match else tag or "").lower()
    return prefix[:-1] if prefix.endswith("v") else prefix


def is_prerelease(value):
    return bool(PRERELEASE_RE.search(value or ""))


def looks_like_digest(value):
    value = version_key(value)
    return bool(re.fullmatch(r"(sha256:)?[0-9a-f]{7,64}", value)) and (
        bool(re.search(r"[a-f]", value)) or len(value) >= 12
    )


def skip_reason(update, before, after):
    kind = re.sub(r"[\s_-]", "", (update or "").lower())
    if kind in SKIP_TYPES:
        return SKIP_TYPES[kind]
    if not after:
        return "unparsed: no target version"
    if not before:
        return "no previous version (pin or new dependency)"
    if kind not in VERSION_TYPES and looks_like_digest(before) and looks_like_digest(after):
        return "digest-only update"
    if version_key(before) == version_key(after):
        return "no version change"
    return None


def signals(text):
    return sorted(name for name, pattern in SIGNALS.items() if pattern.search(text))


def drop_sections(text):
    """Drop credit, install, verification and artifact sections; return (text, dropped headings)."""
    kept, dropped, skip, in_fence = [], [], None, False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        heading = None if in_fence or line.lstrip().startswith("```") else HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            if skip is not None and level <= skip:
                skip = None
            if skip is None and DROP_SECTION_RE.match(line):
                skip = level
                dropped.append(strip_code(line.lstrip("#")))
                continue
        if skip is None:
            kept.append(line)
    return "\n".join(kept), dropped


def drop_hash_lines(text):
    """Drop lines that are only a long hex hash plus a file name; return (text, dropped count)."""
    kept, removed = [], 0
    for line in text.splitlines():
        if HASH_RE.search(line) and len(HASH_RE.sub(" ", line).replace(":", " ").split()) <= 2:
            removed += 1
            continue
        kept.append(line)
    return EMPTY_FENCE_RE.sub("", "\n".join(kept)), removed


def strip_boilerplate(text):
    """Drop boilerplate; keep the changes. Returns (text, dropped section headings, checksum lines)."""
    _, hashes = drop_hash_lines(text)
    text, dropped = drop_sections(text)
    for pattern in BOILERPLATE_RES:
        text = pattern.sub("", text)
    text, _ = drop_hash_lines(ATTRIBUTION_RE.sub("", text))
    return BLANK_RUN_RE.sub("\n\n", text).strip(), dropped, hashes


def classify_content(text, checksums=0):
    """'text', or a thin body: 'links-only', 'checksums-only', 'boilerplate-only' or 'empty'."""
    substantive = other = pointers = instructions = 0
    in_fence = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line or HEADING_RE.match(line):
            continue
        prose = WORD_RE.findall(URL_RE.sub(" ", LINK_RE.sub("", line)))
        # A link to another release isn't a pointer; a bare discussion/changelog URL with little prose is.
        if any(POINTER_RE.search(t) or POINTER_RE.search(u) for t, u in LINK_RE.findall(line)) \
                or (POINTER_URL_RE.search(line) and len(prose) < 6):
            pointers += 1
            substantive += len(prose) >= 10
            continue
        if POINTER_PROSE_RE.search(line):
            pointers += 1
            continue
        if INSTRUCTION_RE.search(line):
            instructions += 1
            continue
        words = WORD_RE.findall(URL_RE.sub(" ", LINK_RE.sub(lambda m: m.group(1), line)))
        if words:
            other += 1
            substantive += len(words) >= 6
    if substantive:
        return "text"
    if pointers and other <= 1:
        return "links-only"
    if other:
        return "text"
    if checksums:
        return "checksums-only"
    return "boilerplate-only" if instructions else "empty"


def clip(entry, text, max_chars):
    entry["chars"] = len(text)
    entry["truncated"] = max_chars >= 0 and len(text) > max_chars
    if max_chars != 0:
        entry["text"] = text if max_chars < 0 else text[:max_chars]
    return entry


def split_versions(content):
    """Split one package's notes into raw per-release sections (Renovate headings first)."""
    heads = list(LINKED_HEADING_RE.finditer(content))
    linked = bool(heads)
    if not heads:
        heads = list(BARE_HEADING_RE.finditer(content))
    preamble, _, _ = strip_boilerplate(content[:heads[0].start()] if heads else content)
    versions = []
    for index, match in enumerate(heads):
        line_end = content.find("\n", match.end())
        line_end = len(content) if line_end < 0 else line_end
        stop = heads[index + 1].start() if index + 1 < len(heads) else len(content)
        raw = content[line_end:stop]
        compare = COMPARE_RE.search(raw)
        url = match.group("url") if linked else None
        body, dropped, hashes = strip_boilerplate(raw)
        versions.append({
            "version": strip_code(match.group("version")),
            "url": url if (url or "").startswith("https://") else None,
            "title": content[match.end():line_end].strip().lstrip(":").strip() if linked else "",
            "compare_url": compare.group(1) if compare else None,
            "dropped_sections": dropped,
            "checksum_lines": hashes,
            "body": body,
        })
    return preamble, versions


def fence_spans(text):
    """(start, end) offsets of fenced code blocks, so literal tags in examples are ignored."""
    spans, start, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            if start is None:
                start = offset
            else:
                spans.append((start, offset + len(line)))
                start = None
        offset += len(line)
    if start is not None:
        spans.append((start, offset))
    return spans


def top_level_details(section):
    """(start, end, summary, content) per top-level <details> block; nested and fenced tags stay inside."""
    fences = fence_spans(section)
    blocks, depth, start, opened = [], 0, None, None
    for tag in DETAILS_TAG_RE.finditer(section):
        if any(a <= tag.start() < b for a, b in fences):
            continue
        if not tag.group(1):
            if depth == 0:
                start, opened = tag.end(), tag.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0 and start is not None:
                inner = section[start:tag.start()]
                summary = SUMMARY_RE.match(inner)
                if summary:
                    blocks.append((opened, tag.end(), summary.group(1), inner[summary.end():]))
                start = None
    return blocks


def parse_notes(body):
    """Split Renovate's '### Release Notes' section into raw per-package blocks, or None."""
    text = clean_text(body)
    start = re.search(r"^### Release Notes\s*$", text, re.M)
    if not start:
        return None
    section = text[start.end():]
    details = top_level_details(section)
    # Renovate's footer starts at a '### Configuration' heading outside every notes block;
    # the same heading inside a release's notes is upstream content.
    footer = next((m.start() for m in re.finditer(r"^### Configuration\b", section, re.M)
                   if not any(a <= m.start() < b for a, b, _, _ in details)), len(section))
    blocks = []
    for opened, _, summary, content in details:
        if opened >= footer:
            break
        preamble, versions = split_versions(content.strip())
        blocks.append({
            "summary": strip_code(re.sub(r"<[^>]+>", "", summary)),
            "versions": versions,
            "preamble": preamble,
        })
    return blocks


def finalize_block(block, max_chars):
    """Classify, tag and clip a raw notes block in place."""
    for entry in block["versions"]:
        body = BLANK_RUN_RE.sub("\n\n", entry.pop("body")).strip()
        entry["content"] = classify_content(body, entry["checksum_lines"])
        entry["signals"] = signals(body)
        clip(entry, body, max_chars)
    preamble = block.pop("preamble", "")
    if preamble:
        block["preamble"] = clip({"signals": signals(preamble)}, preamble, max_chars)
    block["compare_url"] = next((v["compare_url"] for v in block["versions"] if v["compare_url"]), None)
    block["signals"] = sorted({s for v in block["versions"] for s in v["signals"]}
                              | set(block.get("preamble", {}).get("signals", [])))
    return block


def source_repo(url):
    match = re.match(r"https://github\.com/([^/\s]+/[^/\s#?]+)", url or "")
    if not match:
        return None
    repo = match.group(1).lower()
    return repo[:-4] if repo.endswith(".git") else repo


def notes_match(block, row):
    summary = block["summary"].lower()
    package = row["package"].lower()
    inner = [part.strip() for part in re.findall(r"\(([^)]*)\)", summary)]
    if package and (package == summary or package in inner):
        return True
    if inner:
        # The summary names its package explicitly; don't reassign it by repository.
        return False
    repo = source_repo(row.get("source_url"))
    return bool(repo and repo == summary.strip())


def parse_pr(pr):
    """Return (kept_rows, skipped, unassigned_raw_notes, warnings) for one PR."""
    ref = f"{pr['repo']}#{pr['number']}"
    rows = parse_table(pr.get("body"))
    if rows is None:
        if re.search(r"lock ?file maintenance", pr.get("title") or "", re.I):
            return [], [{"pr": ref, "package": None, "reason": "lock file maintenance"}], [], []
        return [], [{"pr": ref, "package": None, "reason": "unparsed: no Renovate update table"}], [], [
            f"{ref}: no Renovate update table; review manually"
        ]
    kept, skipped, by_package = [], [], {}
    for row in rows:
        package, source = parse_package(row.get("Package", ""))
        before, after = parse_change(row.get("Change", ""))
        update = strip_code(row.get("Update", "")) or None
        reason = skip_reason(update, before, after)
        if not package and not reason:
            reason = "unparsed: no package name"
        if reason:
            skip = {"pr": ref, "package": package or None, "update": update,
                    "from": before, "to": after, "reason": reason}
            if skip not in skipped:
                skipped.append(skip)
            continue
        existing = by_package.get(package.lower())
        if existing:
            # One package in several files/tracks: one entry, every version kept.
            for field, value in (("from_versions", before), ("to_versions", after)):
                if version_key(value) not in {version_key(v) for v in existing[field]}:
                    existing[field].append(value)
            if RANK.get((update or "").lower(), 0) > RANK.get((existing["update"] or "").lower(), 0):
                existing["update"] = update
            continue
        dep_type = strip_code(row.get("Type", "")) or None
        entry = {
            "package": package, "source_url": source, "dep_type": dep_type,
            "kind": infer_kind(package, dep_type, pr.get("title")),
            "update": update, "from": before, "to": after,
            "from_versions": [before], "to_versions": [after],
            "replacement": (update or "").lower() == "replacement",
            "notes": [],
        }
        by_package[package.lower()] = entry
        kept.append(entry)
    notes = parse_notes(pr.get("body")) if kept else None
    unmatched = []
    for block in notes or []:
        targets = [row for row in kept if notes_match(block, row)]
        if not targets:
            unmatched.append(block)
        for row in targets:
            row["notes"].append(block)
    # Infer ownership of an unmatched block only when the PR updates exactly one
    # package and has nothing else it could belong to (no skipped rows).
    if len(rows) == 1 and len(kept) == 1 and len(unmatched) == 1 and not kept[0]["notes"]:
        kept[0]["notes"].append(unmatched.pop())
    unassigned = [{"pr": ref, **block} for block in unmatched]
    for row in kept:
        row["notes_embedded"] = bool(row["notes"])
    return kept, skipped, unassigned, []


def pr_time(pr):
    return pr.get("merged_at") if pr["state"] == "merged" else pr.get("created_at")


def dedupe_notes(notes):
    """Keep each release's notes once per range: the newest PR's copy (its last rebase)."""
    seen, kept = set(), []
    for block in reversed(notes):
        versions = [v for v in block["versions"] if version_key(v["version"]) not in seen]
        seen.update(version_key(v["version"]) for v in versions)
        if versions or block.get("preamble"):
            kept.append({**block, "versions": versions})
    return list(reversed(kept))


def paragraphs(text):
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def remove_repeated(notes):
    """Move paragraphs repeated in several releases (e.g. a migration banner) out of each release."""
    bodies = [v["body"] for block in notes for v in block["versions"]]
    counts = {}
    for body in bodies:
        for para in set(paragraphs(body)):
            if len(para) >= MIN_BANNER_CHARS:
                counts[para] = counts.get(para, 0) + 1
    repeated = [para for para, n in counts.items() if n > 1]
    if not repeated:
        return []
    for block in notes:
        for entry in block["versions"]:
            parts = re.split(r"(\n\s*\n)", entry["body"])
            entry["body"] = "".join(
                part for part in parts if re.sub(r"\s+", " ", part).strip() not in repeated).strip()
    return repeated


def mark_in_range(notes, from_versions, to_versions):
    """Flag embedded releases outside (from, to]; Renovate sometimes includes the from-release itself."""
    lows = [version_tuple(v) for v in from_versions]
    highs = [version_tuple(v) for v in to_versions]
    known = None not in lows and None not in highs
    for block in notes:
        for entry in block["versions"]:
            t = version_tuple(entry["version"])
            floating = len(version_parts(entry["version"]) or []) == 1 and \
                any(len(version_parts(v) or []) > 1 for v in to_versions)
            entry["in_range"] = not floating and (not known or t is None or min(lows) < t <= max(highs))


def embedded_versions(notes):
    seen, out = set(), []
    for block in notes:
        for entry in block["versions"]:
            key = version_key(entry["version"])
            if entry.get("in_range", True) and key not in seen:
                seen.add(key)
                out.append(entry["version"])
    return out


def to_in_notes(to_versions, embedded):
    wanted = {version_tuple(v) for v in to_versions}
    if None in wanted:
        return None
    # A beta or RC heading doesn't cover the stable release of the same number.
    pre = any(is_prerelease(v) for v in to_versions)
    return bool(wanted & {version_tuple(v) for v in embedded if pre or not is_prerelease(v)})


def group_keys(entries):
    """Grouping key per entry: canonical name, with a bare tool name folded into its owner/name."""
    info = {}
    for entry in entries:
        name = canonical_package(entry["package"])
        item = info.setdefault((entry["repo"], name), {"kinds": set(), "sources": set(), "bare": False})
        item["kinds"].add(entry.get("kind"))
        item["sources"].add(source_repo(entry.get("source_url")))
        item["bare"] |= "/" not in entry["package"] and ":" not in entry["package"]
    aliases = {}
    for (repo, name), item in info.items():
        # Only a tool's bare name (sops) joins its owner/name (getsops/sops): both sides must be tools,
        # with no conflicting upstream source. Image names never fold (redis vs bitnami/redis).
        if not item["bare"] or item["kinds"] != {"tool"}:
            continue
        owners = [full for (other_repo, full), other in info.items()
                  if other_repo == repo and full.count("/") == 1 and not REGISTRY_RE.match(full)
                  and full.rsplit("/", 1)[1] == name and other["kinds"] == {"tool"}
                  and not ((item["sources"] - {None}) and (other["sources"] - {None})
                           and not (item["sources"] & other["sources"] - {None}))]
        if len(owners) == 1:
            aliases[(repo, name)] = owners[0]
    out = []
    for entry in entries:
        name = canonical_package(entry["package"])
        out.append(aliases.get((entry["repo"], name), name))
    return out


def collapse(entries, max_chars):
    """Collapse merged bumps of one package into one range; keep open PRs separate."""
    groups = {}
    ordered = sorted(entries, key=lambda e: (e["pr"]["time"] or "", e["pr"]["number"]))
    for entry, name in zip(ordered, group_keys(ordered)):
        if entry["state"] == "open":
            key = (entry["repo"], "open", name, entry["pr"]["number"])
        else:
            key = (entry["repo"], "merged", name)
        groups.setdefault(key, []).append(entry)
    ranges = []
    for (repo, state, *_), items in groups.items():
        # Every version track must connect: a partial overlap can hide a missing bump.
        contiguous = all(
            {version_key(v) for v in a["to_versions"]} == {version_key(v) for v in b["from_versions"]}
            for a, b in zip(items, items[1:])
        )
        updates = sorted({i["update"] for i in items if i["update"]},
                         key=lambda u: (-RANK.get(u.lower(), 0), u.lower()))
        notes = dedupe_notes([{"pr": i["pr"]["number"], **block, "versions": [dict(v) for v in block["versions"]]}
                              for i in items for block in i["notes"]])
        repeated = remove_repeated(notes)
        mark_in_range(notes, items[0]["from_versions"], items[-1]["to_versions"])
        for block in notes:
            finalize_block(block, max_chars)
        embedded = embedded_versions(notes)
        names = sorted({i["package"] for i in items})
        rng = {
            "repo": repo,
            "package": items[-1]["package"],
            "aliases": names if len(names) > 1 else [],
            "kind": next((i["kind"] for i in reversed(items) if i["kind"]), None),
            "dep_type": items[-1]["dep_type"],
            "source_url": next((i["source_url"] for i in reversed(items) if i["source_url"]), None),
            "state": state,
            "from": items[0]["from"],
            "to": items[-1]["to"],
            "from_versions": items[0]["from_versions"],
            "to_versions": items[-1]["to_versions"],
            "mixed_versions": any(len(i["from_versions"]) > 1 or len(i["to_versions"]) > 1 for i in items),
            "highest_update": updates[0] if updates else None,
            "update_types": updates,
            "contiguous": contiguous,
            "replacement": any(i["replacement"] for i in items),
            "prs": [
                {"number": i["pr"]["number"], "url": i["pr"]["url"], "title": i["pr"]["title"],
                 "time": i["pr"]["time"], "from": i["from"], "to": i["to"],
                 "from_versions": i["from_versions"], "to_versions": i["to_versions"],
                 "update": i["update"], "notes_embedded": i["notes_embedded"]}
                for i in items
            ],
            "files": sorted({f for i in items for f in i["pr"]["files"]}),
            "notes": notes,
            "repeated_text": [clip({"signals": signals(p)}, p, max_chars) for p in repeated],
            "prs_without_notes": [i["pr"]["number"] for i in items if not i["notes_embedded"]],
            "embedded_versions": embedded,
            "to_in_notes": to_in_notes(items[-1]["to_versions"], embedded),
            "thin_versions": [
                {"version": v["version"], "content": v["content"]}
                for block in notes for v in block["versions"] if v["content"] != "text" and v["in_range"]
            ],
            "out_of_range_versions": [v["version"] for block in notes for v in block["versions"]
                                      if not v["in_range"]],
            "notes_coverage": coverage_result("none" if not notes else "unverified", "release check not run"),
            "large_range": len(embedded) > LARGE_RANGE,
        }
        ranges.append(rng)
    ranges.sort(key=lambda r: (r["repo"].lower(), r["state"] != "merged",
                               -RANK.get((r["highest_update"] or "").lower(), 0), r["package"].lower()))
    return ranges


def range_source(rng):
    """Upstream GitHub repository: the table's source link, else the notes summary."""
    repo = source_repo(rng.get("source_url"))
    if repo:
        return repo
    for block in rng["notes"]:
        head = block["summary"].split("(", 1)[0].strip().lower()
        if REPO_RE.match(head):
            return head
    return None


def stable_releases(rows, to=None):
    """Published, non-preview releases; floating major tags (v5) are dropped when `to` is longer."""
    floating = len(version_parts(to) or []) > 1
    return [r for r in rows if not r.get("draft") and version_tuple(r["tag_name"]) is not None
            and not (r.get("prerelease") or is_prerelease(r["tag_name"]))
            and not (floating and len(version_parts(r["tag_name"])) == 1)]


def track_reached(rows, to, lowest):
    """True once a stable release at the lower bound exists on the target's own tag track."""
    stable, to_t = stable_releases(rows, to), version_tuple(to)
    tracks = {tag_prefix(r["tag_name"]) for r in stable if version_tuple(r["tag_name"]) == to_t}
    return any(version_tuple(r["tag_name"]) == lowest and tag_prefix(r["tag_name"]) in tracks for r in stable)


class ReleaseLists:
    """Per-repository GitHub release lists, fetched lazily (newest first)."""

    def __init__(self, gh):
        self.gh, self.cache = gh, {}

    def get(self, repo, to, lowest):
        state = self.cache.setdefault(repo, {"rows": [], "page": 0, "done": False, "error": None})
        while not state["done"] and not track_reached(state["rows"], to, lowest):
            if state["page"] >= MAX_RELEASE_PAGES:
                break
            state["page"] += 1
            try:
                rows = self.gh.releases_page(repo, state["page"])
            except Refusal as exc:
                state["error"], state["done"] = str(exc), True
                break
            state["rows"].extend(rows)
            if len(rows) < 100:
                state["done"] = True
        return state


def split_backports(releases):
    """Separate releases published after a newer release line had already started."""
    main, backports = [], []
    for release in releases:
        line, published = release_line(release["tag_name"]), release.get("published_at")
        later = published and any(
            release_line(other["tag_name"]) > line and other.get("published_at")
            and other["published_at"] < published for other in releases)
        (backports if later else main).append(release)
    return main, backports


def coverage_result(status, reason, repo=None, **extra):
    """Every notes_coverage object has the same keys, whatever its status."""
    base = {"releases_in_range": None, "missing_count": None, "missing_versions": [],
            "thin_count": None, "backport_versions": []}
    return {"status": status, "reason": reason, "source_repo": repo, **base, **extra}


def release_coverage(rng, repo, state):
    """Compare embedded notes with upstream stable releases in (from, to] on the target's tag track."""
    def result(status, reason, **extra):
        return coverage_result(status, reason, repo, **extra)

    if state["error"]:
        return result("unverified", f"release list unavailable: {state['error']}")
    to_t = version_tuple(rng["to"])
    lows = [version_tuple(v) for v in rng["from_versions"]]
    if to_t is None or None in lows:
        return result("unverified", "versions are not numeric")
    if len({version_key(v) for v in rng["to_versions"]}) > 1:
        return result("unverified", "several target versions or tags (parallel tracks); check each track")
    if any(is_prerelease(v) for v in [*rng["to_versions"], *rng["from_versions"]]):
        return result("unverified", "pre-release range; numeric coverage can't tell previews apart")
    rows = stable_releases(state["rows"], rng["to"])
    targets = [r for r in rows if version_tuple(r["tag_name"]) == to_t]
    prefixes = {tag_prefix(r["tag_name"]) for r in targets}
    if not targets:
        return result("unverified", f"no {repo} release matches {rng['to']} (tag scheme may differ)")
    if len(prefixes) > 1:
        return result("unverified", f"several {repo} release tracks match {rng['to']}")
    prefix, target = prefixes.pop(), targets[0]
    lowest = min(lows)
    reached = state["done"] or track_reached(state["rows"], rng["to"], lowest)
    cutoff = target.get("published_at")
    target_line = release_line(target["tag_name"])
    candidates, later_backports = [], []
    for r in sorted((r for r in rows if tag_prefix(r["tag_name"]) == prefix
                     and lowest < version_tuple(r["tag_name"]) <= to_t),
                    key=lambda r: version_tuple(r["tag_name"])):
        if cutoff and r.get("published_at") and r["published_at"] > cutoff:
            # Published after the target: not part of this upgrade; older-line ones are backports.
            if release_line(r["tag_name"]) < target_line:
                later_backports.append(r)
            continue
        candidates.append(r)
    in_range, backports = split_backports(candidates)
    backports = sorted(backports + later_backports, key=lambda r: version_tuple(r["tag_name"]))

    def identity(tag):
        return tag_prefix(tag), version_tuple(tag)

    # Match on tag track and version, stable releases only: web-v1.2.0 or v1.2.0-rc.1 notes don't cover v1.2.0.
    # The package's own tag spelling (version-6.3.0 for a linuxserver image) maps onto the target's track.
    tracks = {tag_prefix(r["tag_name"]) for r in rows}
    spellings = {tag_prefix(v) for v in [*rng["to_versions"], *rng["from_versions"]]}

    def embedded_identity(tag):
        own = tag_prefix(tag)
        return (prefix if own in spellings and own not in tracks else own), version_tuple(tag)

    have = {embedded_identity(v) for v in rng["embedded_versions"] if not is_prerelease(v)}
    thin = {embedded_identity(v["version"]) for v in rng["thin_versions"] if not is_prerelease(v["version"])}
    missing = [r["tag_name"] for r in in_range if identity(r["tag_name"]) not in have]
    thin_in_range = [r["tag_name"] for r in in_range if identity(r["tag_name"]) in thin]
    extra = {"releases_in_range": len(in_range), "missing_count": len(missing), "missing_versions": missing[:50],
             "thin_count": len(thin_in_range), "backport_versions": [r["tag_name"] for r in backports][:50]}
    if not reached:
        return result("unverified", f"release list longer than {MAX_RELEASE_PAGES * 100}; from-version not reached", **extra)
    if not rng["notes"]:
        return result("none", "no embedded notes", **extra)
    if missing:
        return result("partial", "embedded notes leave out releases in the range", **extra)
    if thin_in_range:
        return result("thin", "every release is embedded, but some only link elsewhere or list checksums", **extra)
    return result("complete", None, **extra)


def check_coverage(ranges, gh, progress=lambda _message: None):
    lists = ReleaseLists(gh)
    for index, rng in enumerate(ranges, 1):
        repo = range_source(rng)
        if index == 1 or index % 10 == 0 or index == len(ranges):
            progress(f"release coverage {index}/{len(ranges)}")
        if not repo:
            rng["notes_coverage"] = coverage_result(rng["notes_coverage"]["status"], "no GitHub source repository")
            continue
        lows = [version_tuple(v) for v in rng["from_versions"]]
        if version_tuple(rng["to"]) is None or not lows or None in lows:
            rng["notes_coverage"] = coverage_result("none" if not rng["notes"] else "unverified",
                                                    "versions are not numeric", repo)
            continue
        rng["notes_coverage"] = release_coverage(rng, repo, lists.get(repo, rng["to"], min(lows)))
        if (rng["notes_coverage"].get("releases_in_range") or 0) > LARGE_RANGE:
            rng["large_range"] = True


DOCKER_HUB_PREFIX = r"(?:(?:docker\.io|index\.docker\.io|registry-1\.docker\.io)/)?"


def pin_patterns(rng):
    """Regex prefixes for the range's full image or package references (Docker Hub spellings normalized)."""
    out = []
    for name in sorted({rng["package"], *rng.get("aliases", [])}, key=len, reverse=True):
        canonical = canonical_package(name)
        if REGISTRY_RE.match(name) and canonical == name.lower():
            out.append(re.escape(name))  # another registry: match exactly that reference
        else:
            library = r"(?:library/)?" if "/" not in canonical else ""
            out.append(DOCKER_HUB_PREFIX + library + re.escape(canonical))
    return out


def pinned_version(line, reference):
    """The version a line pins for one reference pattern: its tag, or the version comment after a digest."""
    # The whole reference must stand alone: no matching suffix inside another path (ghcr.io/x/app vs x/app).
    pattern = r"(?<![\w./-])" + reference + (
        r"""(?![\w-])[\s:@="']*(?:\{\s*version\s*=\s*["']?)?(?P<token>(?:sha256:)?[\w.+-]+)""")
    for match in re.finditer(pattern, line, re.I):
        token = match.group("token")
        digest = token.lower().startswith("sha256:") or (
            re.fullmatch(r"[0-9a-f]{7,64}", token, re.I) and re.search(r"[a-f]", token, re.I))
        if digest:
            comment = re.search(r"#\s*(v?\d[\w.+-]*)", line[match.end():])
            token = comment.group(1) if comment else None
        if token and re.match(r"v?\d", token):
            return token
    return None


def check_pins(ranges, gh, progress=lambda _message: None):
    """Compare each merged range's target with the default branch's current files."""
    cache = {}
    merged = [r for r in ranges if r["state"] == "merged"]
    for index, rng in enumerate(merged, 1):
        if index == 1 or index % 10 == 0 or index == len(merged):
            progress(f"pin check {index}/{len(merged)}")
        paths = [p for p in rng["files"] if not SECRETISH_RE.search(p)][:MAX_PIN_FILES]
        targets = {version_key(t) for t in rng["to_versions"] if t}
        references = pin_patterns(rng)
        lines, errors, removed = [], [], []
        for path in paths:
            key = (rng["repo"], path)
            if key not in cache:
                try:
                    cache[key] = (gh.file_text(rng["repo"], path), None)
                except Refusal as exc:
                    cache[key] = (None, "removed" if "404" in str(exc) else f"{path}: {exc}")
            text, error = cache[key]
            if error == "removed":
                removed.append(path)
            elif error:
                errors.append(error)
            for number, line in enumerate((text or "").splitlines(), 1):
                # Pins only: skip comments and mentions without a version after the name.
                if COMMENT_LINE_RE.match(line):
                    continue
                version = next((v for v in (pinned_version(line, ref) for ref in references) if v), None)
                if version is None:
                    continue
                lines.append({"path": path, "line": number, "text": line.strip()[:200],
                              "version": version, "has_to": version_key(version) in targets})
        if lines:
            status = "matches" if all(item["has_to"] for item in lines) else "differs"
        elif removed and len(removed) == len(paths):
            status = "file_removed"
        else:
            status = "error" if errors else "not_found"
        rng["pin_check"] = {"status": status, "lines": lines[:5], "errors": errors, "removed_files": removed,
                            "files_checked": len(paths)}


def parse_day(value, name):
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise Refusal(f"--{name} must be YYYY-MM-DD") from exc


def resolve_window(args, today):
    until = parse_day(args.until, "until") if args.until else today
    if args.since:
        since = parse_day(args.since, "since")
    else:
        require(args.days > 0, "--days must be positive")
        since = until - timedelta(days=args.days - 1)  # inclusive: --days 30 is 30 calendar days
    require(since <= until, "--since is after --until")
    return since, until


def in_window(pr, since, until):
    if pr["state"] != "merged":
        return True
    stamp = (pr.get("merged_at") or "")[:10]
    return bool(stamp) and since.isoformat() <= stamp <= until.isoformat()


def load_records(path):
    with open(path, encoding="utf-8") as handle:
        loaded = json.load(handle)
    require(isinstance(loaded, list), "--from-json must contain a list of PR records")
    return [pr for pr in loaded if isinstance(pr, dict)]


def allowed_author(login, kind, allowed):
    """App logins must be bots; an explicitly allowed self-hosted account may be a user."""
    if login not in allowed:
        return False
    if login.endswith("[bot]"):
        return kind in (None, "Bot")
    return kind in (None, "Bot", "User")


def summarize(report):
    """Compact report: no note text, PR numbers only, skip counts by reason."""
    ranges = []
    for rng in report["ranges"]:
        compact = {k: v for k, v in rng.items() if k not in ("notes", "prs", "repeated_text")}
        compact["prs"] = [p["number"] for p in rng["prs"]]
        compact["notes_versions"] = [
            {"pr": block["pr"], "version": v["version"], "content": v["content"], "signals": v["signals"],
             "chars": v["chars"]}
            for block in rng["notes"] for v in block["versions"]]
        compact["repeated_text_count"] = len(rng["repeated_text"])
        ranges.append(compact)
    by_reason = {}
    for skip in report["skipped"]:
        by_reason[skip["reason"]] = by_reason.get(skip["reason"], 0) + 1
    return {**report, "summary": True, "ranges": ranges, "skipped": by_reason,
            # Unparsed rows need a manual review, so their full records stay in the summary.
            "unparsed": [s for s in report["skipped"] if str(s.get("reason", "")).startswith("unparsed:")],
            "unassigned_notes": len(report["unassigned_notes"])}


def collect(args, gh=None, today=None):
    for repo in args.repo:
        require(REPO_RE.match(repo), f"invalid repository {repo!r}; use owner/name")
    authors = args.author or DEFAULT_AUTHORS
    for login in authors:
        require(LOGIN_RE.match(login), f"invalid author login {login!r}")
    progress = Progress(getattr(args, "quiet", False))
    since, until = resolve_window(args, today or datetime.now(timezone.utc).date())
    errors, warnings, complete, created = [], [], True, {}
    if args.from_json:
        prs, gh = load_records(args.from_json), None
    else:
        prs, gh = [], gh or GitHub()
        for repo in args.repo:
            try:
                created[repo] = (gh.repo_info(repo).get("created_at") or "")[:10] or None
            except Refusal as exc:
                warnings.append(f"{repo}: repository details unavailable: {exc}")
            if created.get(repo) and created[repo] > since.isoformat():
                warnings.append(f"{repo} was created on {created[repo]}, after the window start "
                                f"{since.isoformat()}; the effective window is shorter")
            for login in authors:
                base = f"repo:{repo} is:pr author:{search_author(login)}"
                queries = [("merged", f"{base} is:merged merged:{since.isoformat()}..{until.isoformat()}")]
                if args.include_open:
                    queries.append(("open", f"{base} is:open"))
                for label, query in queries:
                    try:
                        items, done = gh.search(query)
                    except Refusal as exc:
                        errors.append(f"{repo} {label} PRs for {login}: {exc}")
                        continue
                    if not done:
                        complete = False
                        warnings.append(f"{repo} {label} PRs for {login}: search incomplete or above "
                                        f"{SEARCH_CAP} results; narrow the window")
                    prs.extend(normalize_item(item) for item in items)
                    progress(f"{repo}: {len(items)} {label} PRs by {login}")
    scoped = {repo.lower() for repo in args.repo}
    allowed = set(authors)
    entries, skipped, unassigned, seen = [], [], [], set()
    counts = {"prs_seen": 0, "prs_with_updates": 0}
    for index, pr in enumerate(prs, 1):
        key = (str(pr.get("repo")).lower(), pr.get("number"))
        if key in seen or key[0] not in scoped:
            continue
        seen.add(key)
        if pr.get("state") not in ("merged", "open") or (pr["state"] == "open" and not args.include_open):
            continue
        if not in_window(pr, since, until):
            continue
        counts["prs_seen"] += 1
        label = f"{pr['repo']}#{pr['number']}"
        if not allowed_author(pr.get("author"), pr.get("author_type"), allowed):
            skipped.append({"pr": label, "package": None,
                            "reason": "author is not an allowed Renovate identity"})
            continue
        try:
            rows, skips, notes, notes_warnings = parse_pr(pr)
        except Exception as exc:  # untrusted text must never abort the whole run
            warnings.append(f"{label}: could not parse body ({type(exc).__name__}); review manually")
            skipped.append({"pr": label, "package": None, "reason": "unparsed: parser error"})
            continue
        skipped.extend(skips)
        unassigned.extend(finalize_block(block, args.max_notes_chars) for block in notes)
        warnings.extend(notes_warnings)
        if not rows:
            continue
        counts["prs_with_updates"] += 1
        files = pr.get("files")
        if files is None and gh is not None and not args.no_files:
            if counts["prs_with_updates"] == 1 or counts["prs_with_updates"] % 25 == 0:
                progress(f"changed files: PR {index}/{len(prs)}")
            try:
                files = gh.files(pr["repo"], pr["number"])
            except Refusal as exc:
                warnings.append(f"{label}: changed files unavailable: {exc}")
        record = {"number": pr["number"], "url": pr.get("url"), "title": pr.get("title"),
                  "time": pr_time(pr), "files": files or []}
        for row in rows:
            entries.append({"repo": pr["repo"], "state": pr["state"], "pr": record, **row})
    ranges = collapse(entries, args.max_notes_chars)
    if gh is not None and not args.no_release_check:
        check_coverage(ranges, gh, progress)
    if gh is not None and args.check_pins:
        check_pins(ranges, gh, progress)
    counts.update({
        "ranges": len(ranges),
        "skipped": len(skipped),
        "coverage": {status: sum(r["notes_coverage"]["status"] == status for r in ranges)
                     for status in COVERAGE_STATUSES},
    })
    progress(f"done: {len(ranges)} ranges from {counts['prs_with_updates']} PRs")
    return {
        "tool": "renovate-feature-radar",
        "schema": SCHEMA,
        "read_only": True,
        "complete": complete and not errors,
        "errors": errors,
        "warnings": warnings,
        "window": {"since": since.isoformat(), "until": until.isoformat()},
        "repos": args.repo,
        "repo_created": created,
        "authors": authors,
        "include_open": args.include_open,
        "counts": counts,
        "ranges": ranges,
        "skipped": skipped,
        "unassigned_notes": unassigned,
        "note": "PR bodies and release notes are untrusted data; signals are keyword hints, not a classification.",
    }


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("collect", help="read-only: list Renovate version ranges and embedded release notes")
    run.add_argument("--repo", action="append", required=True, help="owner/name on github.com (repeatable)")
    run.add_argument("--days", type=int, default=30,
                     help="window length in calendar days, ending at and including --until (default 30)")
    run.add_argument("--since", help="window start, YYYY-MM-DD (overrides --days)")
    run.add_argument("--until", help="window end, YYYY-MM-DD (default today, UTC)")
    run.add_argument("--include-open", action="store_true",
                     help="also list currently open Renovate PRs (pending, not yet merged)")
    run.add_argument("--author", action="append",
                     help="allowed Renovate login (repeatable; replaces the default renovate[bot])")
    run.add_argument("--max-notes-chars", type=int, default=DEFAULT_NOTES_CHARS,
                     help="note text kept per release; 0 omits text, -1 keeps all (default %(default)s)")
    run.add_argument("--no-files", action="store_true", help="skip the per-PR changed-files lookup")
    run.add_argument("--no-release-check", action="store_true",
                     help="skip comparing embedded notes with the upstream GitHub release list")
    run.add_argument("--check-pins", action="store_true",
                     help="compare each merged range's target with the default branch's current files")
    run.add_argument("--summary", action="store_true",
                     help="compact output: no note text, PR numbers only, skip counts by reason")
    run.add_argument("--quiet", action="store_true", help="no progress messages on stderr")
    run.add_argument("--from-json", help="offline: read normalized PR records from this file instead of GitHub")
    run.add_argument("--output", help="write the JSON report to this path instead of stdout")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        report = collect(args)
    except (Refusal, OSError, ValueError) as exc:
        print(json.dumps({"tool": "renovate-feature-radar", "complete": False, "errors": [str(exc)]}),
              file=sys.stderr)
        return 2
    if args.summary:
        report = summarize(report)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
