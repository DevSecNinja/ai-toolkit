#!/usr/bin/env python3
"""Build a local Untappd check-in export plus manifest (standard library only).

Two modes, both writing ``untappd-export-<date>.json`` and
``untappd-export-<date>.manifest.json`` into ``--out-dir``:

* ``official``: validate the JSON file from the Untappd Insiders export and
  copy it byte for byte, so the loader receives the official file unchanged.
* ``fallback``: parse the profile feed pages the browser step saved (the
  owner's own ``/user/<name>`` page and ``/profile/more_feed/...`` fragments)
  and normalize each check-in to the official export's field names. Fields the
  feed does not show are ``null``.

The helper never prints check-in rows; it prints only a JSON summary. It refuses
to write into a git work tree, because the export holds personal data.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import parse_qs, urlsplit

BASE_URL = "https://untappd.com"

# The official Insiders export: a JSON array of flat objects with these keys.
OFFICIAL_FIELDS = (
    "beer_name",
    "brewery_name",
    "beer_type",
    "beer_abv",
    "beer_ibu",
    "comment",
    "venue_name",
    "venue_city",
    "venue_state",
    "venue_country",
    "venue_lat",
    "venue_lng",
    "rating_score",
    "created_at",
    "checkin_url",
    "beer_url",
    "brewery_url",
    "brewery_country",
    "brewery_city",
    "brewery_state",
    "flavor_profiles",
    "purchase_venue",
    "serving_type",
    "checkin_id",
    "bid",
    "brewery_id",
    "photo_url",
    "global_rating_score",
    "global_weighted_rating_score",
    "tagged_friends",
    "total_toasts",
    "total_comments",
)

# Not shown in the profile feed; always null in fallback mode.
FALLBACK_UNAVAILABLE = (
    "beer_type",
    "beer_abv",
    "beer_ibu",
    "venue_city",
    "venue_state",
    "venue_country",
    "venue_lat",
    "venue_lng",
    "brewery_country",
    "brewery_city",
    "brewery_state",
    "flavor_profiles",
    "global_rating_score",
    "global_weighted_rating_score",
)

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "source", "track", "wbr",
}

EXIT_OK = 0
EXIT_INVALID = 2
EXIT_REFUSED = 3


class RefusedError(Exception):
    pass


class InvalidInputError(Exception):
    pass


class Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag, attrs=None):
        self.tag = tag
        self.attrs = dict(attrs or {})
        self.children = []

    def has_class(self, name):
        return name in (self.attrs.get("class") or "").split()

    def iter(self):
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.iter()

    def find_all(self, tag=None, cls=None, attr=None):
        for node in self.iter():
            if tag and node.tag != tag:
                continue
            if cls and not node.has_class(cls):
                continue
            if attr and attr not in node.attrs:
                continue
            yield node

    def find(self, tag=None, cls=None, attr=None):
        return next(self.find_all(tag, cls, attr), None)

    def text(self):
        if self.tag == "br":
            return "\n"
        return "".join(c.text() if isinstance(c, Node) else c for c in self.children)


class TreeBuilder(HTMLParser):
    """Lenient HTML to Node tree; tolerates unclosed and stray end tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, [(k, v or "") for k, v in attrs])
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, [(k, v or "") for k, v in attrs]))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        # Source line breaks render as spaces; only <br> is a real line break.
        self.stack[-1].children.append(re.sub(r"[\r\n]+", " ", data))


def parse_html(html):
    builder = TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def clean_multiline(value):
    """Collapse whitespace within lines but keep ``<br>`` line breaks."""
    lines = (re.sub(r"[^\S\n]+", " ", line).strip() for line in (value or "").split("\n"))
    return "\n".join(lines).strip()


def site_path(href):
    """Strip the site origin so absolute and relative links compare alike."""
    href = href or ""
    return href[len(BASE_URL):] if href.startswith(BASE_URL) else href


def path_id(href, prefix):
    """Return the numeric id from ``/<prefix>/<slug>/<id>`` links."""
    match = re.match(rf"^/{prefix}/[^/?#]+/(\d+)/?(?:[?#].*)?$", site_path(href))
    return int(match.group(1)) if match else None


def user_from_href(href):
    match = re.match(r"^/user/([^/?#]+)/?$", site_path(href))
    return match.group(1) if match else None


def unwrap_photo(src):
    """The feed serves photos through a resizing proxy with ``url=<original>``."""
    if not src:
        return None
    query = parse_qs(urlsplit(src).query)
    return query["url"][0] if query.get("url") else src


def to_int(value):
    digits = re.sub(r"[^\d]", "", value or "")
    return int(digits) if digits else None


def parse_feed_time(value):
    """``Thu, 17 Dec 2026 07:59:50 +0000`` -> ``2026-12-17T07:59:50+00:00``."""
    try:
        parsed = parsedate_to_datetime(clean_text(value))
    except (TypeError, ValueError, IndexError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def text_links(text):
    """Split the "<user> is drinking a <beer> by <brewery> at <venue>" links."""
    owner = beer = brewery = venue = None
    for link in text.find_all("a"):
        href = site_path(link.attrs.get("href", ""))
        name = clean_text(link.text())
        if user_from_href(href):
            if owner is None and link.has_class("user"):
                owner = user_from_href(href)
        elif path_id(href, "b") is not None:
            beer = beer or (name, path_id(href, "b"))
        elif path_id(href, "v") is not None:
            venue = venue or name
        elif href.startswith("/") and brewery is None:
            brewery = (name, path_id(href, "w"), href)
    return owner, beer, brewery, venue


def comment_fields(block):
    fields = {"comment": "", "purchase_venue": "", "serving_type": "", "rating_score": None, "tagged_friends": []}
    if block is None:
        return fields
    comment = block.find("p", "comment-text")
    if comment is not None:
        fields["comment"] = clean_multiline(comment.text())
    purchased = block.find("p", "purchased")
    link = purchased.find("a") if purchased is not None else None
    if link is not None:
        fields["purchase_venue"] = clean_text(link.text())
    serving = block.find("p", "serving")
    span = serving.find("span") if serving is not None else None
    if span is not None:
        fields["serving_type"] = clean_text(span.text())
    caps = block.find(cls="caps", attr="data-rating")
    if caps is not None:
        try:
            fields["rating_score"] = float(caps.attrs["data-rating"])
        except ValueError:
            pass
    friends = block.find("div", "tagged-friends")
    if friends is not None:
        for friend in friends.find_all("a"):
            name = user_from_href(friend.attrs.get("href", ""))
            if name and name not in fields["tagged_friends"]:
                fields["tagged_friends"].append(name)
    return fields


def parse_item(item):
    """Normalize one ``div.item[data-checkin-id]`` to the official field set.

    Returns ``(owner, record)``; ``record`` is None when the item is unusable.
    """
    try:
        checkin_id = int(item.attrs.get("data-checkin-id", ""))
    except ValueError:
        return None, None
    text = item.find("p", "text")
    if text is None:
        return None, None
    owner, beer, brewery, venue = text_links(text)
    if beer is None:
        return owner, None

    photo = None
    photo_block = item.find("p", "photo")
    img = photo_block.find("img") if photo_block is not None else None
    if img is not None:
        photo = unwrap_photo(img.attrs.get("data-original") or img.attrs.get("src"))

    time_node = item.find("a", "time")
    cheers = item.find(cls="cheers")
    count = cheers.find(cls="count") if cheers is not None else None
    container = item.find("div", "comments-container")

    brewery_name, brewery_id, brewery_href = brewery or (None, None, None)
    if brewery_id is not None:
        brewery_url = f"{BASE_URL}/brewery/{brewery_id}"
    else:
        brewery_url = f"{BASE_URL}{brewery_href}" if brewery_href else None

    record = dict.fromkeys(OFFICIAL_FIELDS)
    record.update(comment_fields(item.find("div", "checkin-comment")))
    record.update(
        beer_name=beer[0],
        brewery_name=brewery_name,
        venue_name=venue or "",
        created_at=parse_feed_time(time_node.text()) if time_node is not None else None,
        checkin_url=f"{BASE_URL}/c/{checkin_id}",
        beer_url=f"{BASE_URL}/beer/{beer[1]}",
        brewery_url=brewery_url,
        checkin_id=checkin_id,
        bid=beer[1],
        brewery_id=brewery_id,
        photo_url=photo,
        total_toasts=(to_int(count.text()) or 0) if count is not None else 0,
        total_comments=sum(1 for _ in container.find_all(cls="comment")) if container is not None else None,
    )
    return owner, record


def parse_feed_html(html):
    """Yield ``(owner, record)`` for every check-in item in a feed page."""
    for item in parse_html(html).find_all("div", cls="item", attr="data-checkin-id"):
        yield parse_item(item)


def created_sort_key(value):
    """Order both official created_at forms; naive values are treated as UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
    if parsed is None:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def date_range(records):
    dated = [(created_sort_key(r.get("created_at")), r.get("created_at")) for r in records]
    dated = sorted((pair for pair in dated if pair[0] is not None), key=lambda pair: pair[0])
    if not dated:
        return None, None
    return dated[-1][1], dated[0][1]


def git_work_tree(path):
    for candidate in [path, *path.parents]:
        if (candidate / ".git").exists():
            return candidate
    return None


def resolve_out_dir(out_dir):
    target = Path(out_dir).expanduser().resolve()
    repo = git_work_tree(target)
    if repo is not None:
        raise RefusedError(
            f"refusing to write the export inside the git work tree at {repo}; "
            "choose a private folder outside any repository"
        )
    target.mkdir(parents=True, exist_ok=True)
    return target


def output_paths(out_dir, day, force):
    export = out_dir / f"untappd-export-{day}.json"
    manifest = out_dir / f"untappd-export-{day}.manifest.json"
    for path in (export, manifest):
        if path.is_symlink():
            raise RefusedError(f"{path.name} is a symlink; remove it so the export can't be redirected")
        if not force and path.exists():
            raise RefusedError(f"{path.name} already exists; pass --force to replace it")
    return export, manifest


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(path, export_path, mode, records, extra=None):
    newest, oldest = date_range(records)
    manifest = {
        "source": "untappd",
        "mode": mode,
        "file": export_path.name,
        "count": len(records),
        "newest_created_at": newest,
        "oldest_created_at": oldest,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "sha256": sha256_file(export_path),
    }
    manifest.update(extra or {})
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def contract_problem(rows):
    """Describe the first row the warehouse loader would reject, or return None.

    The loader keys rows by ``checkin_id`` and requires ``beer_name``,
    ``brewery_name`` and a parseable ``created_at``; other fields stay optional.
    Only the row number and field names are reported, never values.
    """
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            return f"check-in #{index} is not an object"
        checkin_id = row.get("checkin_id")
        valid_id = (isinstance(checkin_id, int) and not isinstance(checkin_id, bool)) or (
            isinstance(checkin_id, str) and checkin_id.strip().isdigit()
        )
        missing = [] if valid_id else ["checkin_id"]
        missing += [f for f in ("beer_name", "brewery_name") if not (isinstance(row.get(f), str) and row[f].strip())]
        if created_sort_key(row.get("created_at")) is None:
            missing.append("created_at")
        if missing:
            return f"check-in #{index} lacks a valid {', '.join(missing)}"
    return None


def load_official(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise InvalidInputError(f"cannot read the official export as JSON: {error}") from error
    if not isinstance(data, list):
        raise InvalidInputError("the official export must be a JSON array of check-ins")
    problem = contract_problem(data)
    if problem:
        raise InvalidInputError(f"{problem}; is this the check-in export?")
    return data


def build_official(args):
    records = load_official(args.input)
    export, manifest_path = output_paths(resolve_out_dir(args.out_dir), args.date, args.force)
    shutil.copyfile(args.input, export)
    manifest = write_manifest(manifest_path, export, "official", records)
    return {
        "mode": "official",
        "count": manifest["count"],
        "newest_created_at": manifest["newest_created_at"],
        "oldest_created_at": manifest["oldest_created_at"],
        "fields_missing_from_some_rows": sorted({f for row in records for f in OFFICIAL_FIELDS if f not in row}),
        "export": str(export),
        "manifest": str(manifest_path),
    }


def page_files(pages_dir):
    directory = Path(pages_dir)
    if not directory.is_dir():
        raise InvalidInputError(f"{directory} is not a directory of saved feed pages")
    files = sorted(directory.glob("*.html"))
    if not files:
        raise InvalidInputError(f"no saved feed pages (*.html) in {directory}")
    return files


def build_fallback(args):
    username = args.username.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", username):
        raise InvalidInputError("--username must be the signed-in Untappd user name")
    files = page_files(args.pages)
    records = {}
    counts = {"duplicates": 0, "skipped_other_user": 0, "skipped_unparsed": 0}
    for file in files:
        for owner, record in parse_feed_html(file.read_text(encoding="utf-8")):
            if record is None:
                counts["skipped_unparsed"] += 1
            elif owner is None or owner.lower() != username.lower():
                counts["skipped_other_user"] += 1
            elif record["checkin_id"] in records:
                counts["duplicates"] += 1
            else:
                records[record["checkin_id"]] = record
    rows = sorted(records.values(), key=lambda r: r["checkin_id"], reverse=True)
    problem = contract_problem(rows)
    if problem:
        raise InvalidInputError(f"{problem} (newest first); the feed markup may have changed, nothing was written")
    export, manifest_path = output_paths(resolve_out_dir(args.out_dir), args.date, args.force)
    export.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    manifest = write_manifest(
        manifest_path,
        export,
        "fallback",
        rows,
        {"unavailable_fields": list(FALLBACK_UNAVAILABLE), "pages": len(files)},
    )
    return {
        "mode": "fallback",
        "count": manifest["count"],
        "newest_created_at": manifest["newest_created_at"],
        "oldest_created_at": manifest["oldest_created_at"],
        "pages": len(files),
        **counts,
        "export": str(export),
        "manifest": str(manifest_path),
    }


def iso_day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise argparse.ArgumentTypeError("use YYYY-MM-DD") from error


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def common(command):
        command.add_argument("--out-dir", required=True, help="private folder outside any git repository")
        command.add_argument("--date", type=iso_day, default=date.today().isoformat(), help="file date (default: today)")
        command.add_argument("--force", action="store_true", help="replace an existing export for that date")

    official = sub.add_parser("official", help="validate and copy the Insiders JSON export")
    official.add_argument("--input", required=True, help="the JSON file from the Untappd export email")
    common(official)

    fallback = sub.add_parser("fallback", help="normalize saved profile feed pages")
    fallback.add_argument("--pages", required=True, help="folder of saved feed pages (*.html)")
    fallback.add_argument("--username", required=True, help="the signed-in Untappd user name")
    common(fallback)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        summary = build_official(args) if args.command == "official" else build_fallback(args)
    except RefusedError as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    except InvalidInputError as error:
        print(f"invalid input: {error}", file=sys.stderr)
        return EXIT_INVALID
    print(json.dumps(summary, indent=2))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
