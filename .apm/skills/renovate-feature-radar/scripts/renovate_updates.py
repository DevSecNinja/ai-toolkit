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
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
LOGIN_RE = re.compile(r"^[A-Za-z0-9-]+(\[bot\])?$")
LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
SEPARATOR_RE = re.compile(r"^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*(:?-{3,}:?\s*)?$")
NOTES_BLOCK_RE = re.compile(r"^<details>\s*\n?<summary>(.*?)</summary>", re.M | re.S)
# Renovate's own release heading: ### [`v1.2.3`](url) with an optional ": title".
LINKED_HEADING_RE = re.compile(r"^#{2,4}\s+\[`(?P<version>[^`\n]*\d[^`\n]*)`\]\((?P<url>[^)\s]+)\)", re.M)
BARE_HEADING_RE = re.compile(r"^#{2,4}\s+`?(?P<version>v?\d[\w.+-]*)`?\s*$", re.M)
COMPARE_RE = re.compile(r"\[Compare Source\]\(([^)\s]+)\)")
VERSION_NUM_RE = re.compile(r"\d+(?:\.\d+)*")
PRERELEASE_RE = re.compile(r"[-.+_]?(alpha|beta|rc|pre|dev|nightly|canary|snapshot)\b", re.I)
CREDIT_SECTION_RE = re.compile(
    r"^#{1,6}\s*(?:thanks|new contributors|contributors)\b[^\n]*\n.*?(?=^#{1,6}\s|\Z)", re.M | re.S | re.I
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
    r"|\[@[\w-]+(?:\[bot\])?\](?!\()\s*(?:-\s*)?"
    r"|\s*" + BOT_MENTION,
    re.I,
)
COMMENT_LINE_RE = re.compile(r"^\s*(#|//|--|;|<!--)")
POINTER_RE = re.compile(r"change ?log|release[ -]?notes", re.I)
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


class Refusal(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Refusal(message)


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
    """Best-effort dependency kind when Renovate's table has no Type column for it."""
    if REGISTRY_RE.match(package or ""):
        return "container-image"
    if (dep_type or "").lower() == "action":
        return "github-action"
    title = (title or "").lower()
    if re.search(r"\b(image|container|docker)\b", title):
        return "container-image"
    if re.search(r"\b(action|github-action)\b", title):
        return "github-action"
    if re.search(r"\b(tool|mise)\b", title):
        return "tool"
    return None


def version_key(value):
    value = (value or "").split("@", 1)[0].strip().lower()
    return value[1:] if value.startswith("v") and value[1:2].isdigit() else value


def version_tuple(value):
    """Leading numeric version as a comparable tuple (trailing zeros dropped), or None."""
    match = VERSION_NUM_RE.search((value or "").split("@", 1)[0])
    if not match:
        return None
    parts = [int(part) for part in match.group(0).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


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


def strip_boilerplate(text):
    """Drop compare links, contributor credits and HTML comments; keep the changes."""
    text = CREDIT_SECTION_RE.sub("", text)
    for pattern in BOILERPLATE_RES:
        text = pattern.sub("", text)
    text = ATTRIBUTION_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def classify_content(text):
    """'empty', 'links-only' (points to a changelog elsewhere) or 'text'."""
    if not WORD_RE.search(LINK_RE.sub(r"\1", text)):
        return "empty"
    pointers = [m for m in LINK_RE.finditer(text) if POINTER_RE.search(m.group(1)) or POINTER_RE.search(m.group(2))]
    if not pointers and not re.search(r"https?://\S*change ?log", text, re.I):
        return "text"
    substantive = 0
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if any(POINTER_RE.search(t) or POINTER_RE.search(u) for t, u in LINK_RE.findall(line)):
            continue
        if len(WORD_RE.findall(LINK_RE.sub("", line))) >= 6:
            substantive += 1
    return "links-only" if substantive <= 1 else "text"


def clip(entry, text, max_chars):
    entry["chars"] = len(text)
    entry["truncated"] = max_chars >= 0 and len(text) > max_chars
    if max_chars != 0:
        entry["text"] = text if max_chars < 0 else text[:max_chars]
    return entry


def split_versions(content, max_chars):
    """Split one package's notes into per-release sections (Renovate headings first)."""
    heads = list(LINKED_HEADING_RE.finditer(content))
    linked = bool(heads)
    if not heads:
        heads = list(BARE_HEADING_RE.finditer(content))
    preamble = strip_boilerplate(content[:heads[0].start()] if heads else content)
    versions = []
    for index, match in enumerate(heads):
        line_end = content.find("\n", match.end())
        line_end = len(content) if line_end < 0 else line_end
        stop = heads[index + 1].start() if index + 1 < len(heads) else len(content)
        raw = content[line_end:stop]
        compare = COMPARE_RE.search(raw)
        url = match.group("url") if linked else None
        body = strip_boilerplate(raw)
        versions.append(clip({
            "version": strip_code(match.group("version")),
            "url": url if (url or "").startswith("https://") else None,
            "title": content[match.end():line_end].strip().lstrip(":").strip() if linked else "",
            "compare_url": compare.group(1) if compare else None,
            "content": classify_content(body),
            "signals": signals(body),
        }, body, max_chars))
    return preamble, versions


def parse_notes(body, max_chars):
    """Split Renovate's '### Release Notes' section into per-package blocks, or None."""
    text = clean_text(body)
    start = re.search(r"^### Release Notes\s*$", text, re.M)
    if not start:
        return None
    section = text[start.end():]
    end = re.search(r"^### Configuration\b", section, re.M)
    if end:
        section = section[:end.start()]
    matches = list(NOTES_BLOCK_RE.finditer(section))
    blocks = []
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(section)
        content = section[match.end():stop].strip()
        content = re.sub(r"(\s*(</details>|---))+\s*$", "", content).strip()
        preamble, versions = split_versions(content, max_chars)
        block = {
            "summary": strip_code(re.sub(r"<[^>]+>", "", match.group(1))),
            "compare_url": next((v["compare_url"] for v in versions if v["compare_url"]), None),
            "signals": sorted({s for v in versions for s in v["signals"]} | set(signals(preamble))),
            "versions": versions,
        }
        if preamble:
            block["preamble"] = clip({}, preamble, max_chars)
        blocks.append(block)
    return blocks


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


def parse_pr(pr, max_chars):
    """Return (kept_rows, skipped, unassigned_notes, warnings) for one PR."""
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
    notes = parse_notes(pr.get("body"), max_chars) if kept else None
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


def embedded_versions(notes):
    seen, out = set(), []
    for block in notes:
        for entry in block["versions"]:
            key = version_key(entry["version"])
            if key not in seen:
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


def collapse(entries):
    """Collapse merged bumps of one package into one range; keep open PRs separate."""
    groups = {}
    for entry in sorted(entries, key=lambda e: (e["pr"]["time"] or "", e["pr"]["number"])):
        if entry["state"] == "open":
            key = (entry["repo"], "open", entry["package"].lower(), entry["pr"]["number"])
        else:
            key = (entry["repo"], "merged", entry["package"].lower())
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
        notes = [{"pr": i["pr"]["number"], **block} for i in items for block in i["notes"]]
        embedded = embedded_versions(notes)
        ranges.append({
            "repo": repo,
            "package": items[-1]["package"],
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
            "prs_without_notes": [i["pr"]["number"] for i in items if not i["notes_embedded"]],
            "embedded_versions": embedded,
            "to_in_notes": to_in_notes(items[-1]["to_versions"], embedded),
            "thin_versions": [
                {"version": v["version"], "content": v["content"]}
                for block in notes for v in block["versions"] if v["content"] != "text"
            ],
            "notes_coverage": {"status": "none" if not notes else "unverified",
                               "reason": "release check not run"},
            "large_range": len(embedded) > LARGE_RANGE,
        })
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


def stable_releases(rows):
    return [r for r in rows if not r.get("draft") and version_tuple(r["tag_name"]) is not None
            and not (r.get("prerelease") or is_prerelease(r["tag_name"]))]


def track_reached(rows, to_t, lowest):
    """True once a stable release at the lower bound exists on the target's own tag track."""
    stable = stable_releases(rows)
    tracks = {tag_prefix(r["tag_name"]) for r in stable if version_tuple(r["tag_name"]) == to_t}
    return any(version_tuple(r["tag_name"]) == lowest and tag_prefix(r["tag_name"]) in tracks for r in stable)


class ReleaseLists:
    """Per-repository GitHub release lists, fetched lazily (newest first)."""

    def __init__(self, gh):
        self.gh, self.cache = gh, {}

    def get(self, repo, to_t, lowest):
        state = self.cache.setdefault(repo, {"rows": [], "page": 0, "done": False, "error": None})
        while not state["done"] and not track_reached(state["rows"], to_t, lowest):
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


def release_coverage(rng, repo, state):
    """Compare embedded notes with upstream stable releases in (from, to] on the target's tag track."""
    def result(status, reason, **extra):
        return {"status": status, "reason": reason, "source_repo": repo, **extra}

    if state["error"]:
        return result("unverified", f"release list unavailable: {state['error']}")
    to_t = version_tuple(rng["to"])
    lows = [version_tuple(v) for v in rng["from_versions"]]
    if to_t is None or None in lows:
        return result("unverified", "versions are not numeric")
    if len({version_tuple(v) for v in rng["to_versions"]}) > 1:
        return result("unverified", "several target versions (parallel tracks); check each track")
    if any(is_prerelease(v) for v in [*rng["to_versions"], *rng["from_versions"]]):
        return result("unverified", "pre-release range; numeric coverage can't tell previews apart")
    rows = stable_releases(state["rows"])
    targets = [r for r in rows if version_tuple(r["tag_name"]) == to_t]
    prefixes = {tag_prefix(r["tag_name"]) for r in targets}
    if not targets:
        return result("unverified", f"no {repo} release matches {rng['to']} (tag scheme may differ)")
    if len(prefixes) > 1:
        return result("unverified", f"several {repo} release tracks match {rng['to']}")
    prefix, target = prefixes.pop(), targets[0]
    lowest = min(lows)
    reached = state["done"] or track_reached(state["rows"], to_t, lowest)
    cutoff = target.get("published_at")
    in_range = sorted(
        (r for r in rows if tag_prefix(r["tag_name"]) == prefix
         and lowest < version_tuple(r["tag_name"]) <= to_t
         # Releases published after the target are later backports, not part of this upgrade.
         and not (cutoff and r.get("published_at") and r["published_at"] > cutoff)),
        key=lambda r: version_tuple(r["tag_name"]),
    )
    have = {version_tuple(v) for v in rng["embedded_versions"] if not is_prerelease(v)}
    missing = [r["tag_name"] for r in in_range if version_tuple(r["tag_name"]) not in have]
    extra = {"releases_in_range": len(in_range), "missing_count": len(missing), "missing_versions": missing[:50]}
    if not reached:
        return result("unverified", f"release list longer than {MAX_RELEASE_PAGES * 100}; from-version not reached", **extra)
    if not rng["notes"]:
        return result("none", "no embedded notes", **extra)
    if missing:
        return result("partial", "embedded notes leave out releases in the range", **extra)
    return result("complete", None, **extra)


def check_coverage(ranges, gh):
    lists = ReleaseLists(gh)
    for rng in ranges:
        repo = range_source(rng)
        if not repo:
            rng["notes_coverage"]["reason"] = "no GitHub source repository"
            continue
        lows = [version_tuple(v) for v in rng["from_versions"]]
        if version_tuple(rng["to"]) is None or not lows or None in lows:
            rng["notes_coverage"] = {"status": "none" if not rng["notes"] else "unverified",
                                     "reason": "versions are not numeric", "source_repo": repo}
            continue
        rng["notes_coverage"] = release_coverage(rng, repo, lists.get(repo, version_tuple(rng["to"]), min(lows)))
        if rng["notes_coverage"].get("releases_in_range", 0) > LARGE_RANGE:
            rng["large_range"] = True


def pinned_version(line, package):
    """The version a line pins for the package: its tag, or the version comment after a digest."""
    match = re.search(re.escape(package) + r"""[\s:@="']*(?P<token>(?:sha256:)?[\w.+-]+)""", line, re.I)
    if not match:
        return None
    token = match.group("token")
    digest = token.lower().startswith("sha256:") or (
        re.fullmatch(r"[0-9a-f]{7,64}", token, re.I) and re.search(r"[a-f]", token, re.I))
    if digest:
        comment = re.search(r"#\s*(v?\d[\w.+-]*)", line[match.end():])
        token = comment.group(1) if comment else None
    return token if token and re.match(r"v?\d", token) else None


def check_pins(ranges, gh):
    """Compare each merged range's target with the default branch's current files."""
    cache = {}
    for rng in ranges:
        if rng["state"] != "merged":
            continue
        paths = [p for p in rng["files"] if not SECRETISH_RE.search(p)][:MAX_PIN_FILES]
        targets = {version_key(t) for t in rng["to_versions"] if t}
        lines, errors = [], []
        for path in paths:
            key = (rng["repo"], path)
            if key not in cache:
                try:
                    cache[key] = (gh.file_text(rng["repo"], path), None)
                except Refusal as exc:
                    cache[key] = (None, f"{path}: {exc}")
            text, error = cache[key]
            if error:
                errors.append(error)
            for number, line in enumerate((text or "").splitlines(), 1):
                # Pins only: skip comments and mentions without a version after the name.
                version = None if COMMENT_LINE_RE.match(line) else pinned_version(line, rng["package"])
                if version is None:
                    continue
                lines.append({"path": path, "line": number, "text": line.strip()[:200],
                              "version": version, "has_to": version_key(version) in targets})
        if lines:
            status = "matches" if all(item["has_to"] for item in lines) else "differs"
        else:
            status = "error" if errors else "not_found"
        rng["pin_check"] = {"status": status, "lines": lines[:5], "errors": errors,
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


def collect(args, gh=None, today=None):
    for repo in args.repo:
        require(REPO_RE.match(repo), f"invalid repository {repo!r}; use owner/name")
    authors = args.author or DEFAULT_AUTHORS
    for login in authors:
        require(LOGIN_RE.match(login), f"invalid author login {login!r}")
    since, until = resolve_window(args, today or datetime.now(timezone.utc).date())
    errors, warnings, complete = [], [], True
    if args.from_json:
        prs, gh = load_records(args.from_json), None
    else:
        prs, gh = [], gh or GitHub()
        for repo in args.repo:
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
    scoped = {repo.lower() for repo in args.repo}
    allowed = set(authors)
    entries, skipped, unassigned, seen = [], [], [], set()
    counts = {"prs_seen": 0, "prs_with_updates": 0}
    for pr in prs:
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
            rows, skips, notes, notes_warnings = parse_pr(pr, args.max_notes_chars)
        except Exception as exc:  # untrusted text must never abort the whole run
            warnings.append(f"{label}: could not parse body ({type(exc).__name__}); review manually")
            skipped.append({"pr": label, "package": None, "reason": "unparsed: parser error"})
            continue
        skipped.extend(skips)
        unassigned.extend(notes)
        warnings.extend(notes_warnings)
        if not rows:
            continue
        counts["prs_with_updates"] += 1
        files = pr.get("files")
        if files is None and gh is not None and not args.no_files:
            try:
                files = gh.files(pr["repo"], pr["number"])
            except Refusal as exc:
                warnings.append(f"{label}: changed files unavailable: {exc}")
        record = {"number": pr["number"], "url": pr.get("url"), "title": pr.get("title"),
                  "time": pr_time(pr), "files": files or []}
        for row in rows:
            entries.append({"repo": pr["repo"], "state": pr["state"], "pr": record, **row})
    ranges = collapse(entries)
    if gh is not None and not args.no_release_check:
        check_coverage(ranges, gh)
    if gh is not None and args.check_pins:
        check_pins(ranges, gh)
    counts.update({
        "ranges": len(ranges),
        "skipped": len(skipped),
        "coverage": {status: sum(r["notes_coverage"]["status"] == status for r in ranges)
                     for status in ("complete", "partial", "none", "unverified")},
    })
    return {
        "tool": "renovate-feature-radar",
        "schema": SCHEMA,
        "read_only": True,
        "complete": complete and not errors,
        "errors": errors,
        "warnings": warnings,
        "window": {"since": since.isoformat(), "until": until.isoformat()},
        "repos": args.repo,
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
