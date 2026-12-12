#!/usr/bin/env python3
"""Read-only: list version updates Renovate brought in, with embedded release notes.

Finds merged (and optionally open) Renovate pull requests in explicitly scoped
github.com repositories, parses each PR's update table into package from->to
ranges, skips digest/pin/lock-file-only updates, collapses consecutive bumps of
the same package into one range and extracts the release notes Renovate
embedded in the PR body. It never writes to GitHub. Fetched text is untrusted
data; keyword hints are not a classification of the change.
"""

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys


HOST = "github.com"
SCHEMA = 1
DEFAULT_AUTHORS = ["renovate[bot]"]
SEARCH_CAP = 1000
DEFAULT_NOTES_CHARS = 6000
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
LINKED_HEADING_RE = re.compile(
    r"^#{2,4}\s+\[`?(?P<version>[^`\]\n]*\d[^`\]\n]*?)`?\]\((?P<url>[^)\s]+)\)", re.M
)
BARE_HEADING_RE = re.compile(r"^#{2,4}\s+`?(?P<version>v?\d[\w.+-]*)`?\s*$", re.M)
COMPARE_RE = re.compile(r"\[Compare Source\]\(([^)\s]+)\)")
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


def version_key(value):
    value = (value or "").split("@", 1)[0].strip().lower()
    return value[1:] if value.startswith("v") and value[1:2].isdigit() else value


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


def version_headings(content):
    """Renovate's linked release headings; bare version headings only as a fallback."""
    linked = [
        {"version": strip_code(m.group("version")),
         "url": m.group("url") if m.group("url").startswith("https://") else None}
        for m in LINKED_HEADING_RE.finditer(content)
    ]
    if linked:
        return linked
    return [{"version": m.group("version"), "url": None} for m in BARE_HEADING_RE.finditer(content)]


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
        compare = COMPARE_RE.search(content)
        block = {
            "summary": strip_code(re.sub(r"<[^>]+>", "", match.group(1))),
            "versions": version_headings(content),
            "compare_url": compare.group(1) if compare else None,
            "signals": signals(content),
            "chars": len(content),
            "truncated": max_chars >= 0 and len(content) > max_chars,
        }
        if max_chars != 0:
            block["text"] = content if max_chars < 0 else content[:max_chars]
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
        entry = {
            "package": package, "source_url": source,
            "datasource": strip_code(row.get("Type", "")) or None,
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
        ranges.append({
            "repo": repo,
            "package": items[-1]["package"],
            "datasource": items[-1]["datasource"],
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
            "notes": [{"pr": i["pr"]["number"], **block} for i in items for block in i["notes"]],
            "prs_without_notes": [i["pr"]["number"] for i in items if not i["notes_embedded"]],
        })
    ranges.sort(key=lambda r: (r["repo"].lower(), r["state"] != "merged",
                               -RANK.get((r["highest_update"] or "").lower(), 0), r["package"].lower()))
    return ranges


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
        since = until - timedelta(days=args.days)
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
    counts.update({"ranges": len(ranges), "skipped": len(skipped)})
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
    run.add_argument("--days", type=int, default=30, help="window length ending at --until (default 30)")
    run.add_argument("--since", help="window start, YYYY-MM-DD (overrides --days)")
    run.add_argument("--until", help="window end, YYYY-MM-DD (default today, UTC)")
    run.add_argument("--include-open", action="store_true",
                     help="also list currently open Renovate PRs (pending, not yet merged)")
    run.add_argument("--author", action="append",
                     help="allowed Renovate login (repeatable; replaces the default renovate[bot])")
    run.add_argument("--max-notes-chars", type=int, default=DEFAULT_NOTES_CHARS,
                     help="release-note text kept per block; 0 omits text, -1 keeps all (default %(default)s)")
    run.add_argument("--no-files", action="store_true", help="skip the per-PR changed-files lookup")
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
