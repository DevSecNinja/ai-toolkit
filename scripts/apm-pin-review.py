#!/usr/bin/env python3
"""Summarise an apm.yml pin bump for review as one sticky pull request comment.

A Renovate bump only moves a hash in apm.yml. This compares the upstream files
of every moved pin, file by file, so the reviewer sees what the bump pulls in.

  render  compare the apm.yml pins at --base and --head (revisions of --root),
          fetch both upstream sides with git (scripts/apm-pins.py) and write the
          comment Markdown to --output; --full also writes it without size caps.
          Prints and writes `changed=true|false` to $GITHUB_OUTPUT.
  post    create or update the sticky comment on a pull request with `gh api`;
          --clear deletes it once the PR no longer moves a pin.

Usage: apm-pin-review.py render --base REV --head REV --output FILE [--full FILE]
       apm-pin-review.py post --repo OWNER/REPO --pr N (--body-file FILE | --clear)

Upstream ages (review information; Renovate enforces the soak) come from the
GitHub API (`gh api`, GH_TOKEN). Standard library, git and gh only.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import difflib
import hashlib
import importlib.util
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote


SCRIPTS = Path(__file__).resolve().parent
MARKER = "<!-- apm-pin-review -->"
WEB_BASE = "https://github.com"
COMMENT_LIMIT = 60000
DIFF_LINES = 400
DIFF_CHARS = 12000
# GitHub's compare view lists at most this many files, so larger compares get no per-file diff anchor.
COMPARE_FILES = 300
NOTES_SHOWN = 25
TABLE_ROWS = 100
ENTRY_SUFFIXES = (".agent.md", ".prompt.md", ".instructions.md", ".chatmode.md")
# Frontmatter keys that change what an agent or skill may do.
WATCHED_KEYS = ("tools", "allowed-tools", "model", "mcp-servers")
EXECUTABLE_SUFFIXES = (".js", ".cjs", ".mjs", ".ts", ".cts", ".mts", ".py", ".sh", ".bash", ".zsh", ".ps1",
                       ".psm1", ".bat", ".cmd", ".rb", ".pl", ".exe", ".dll", ".so", ".jar", ".wasm")


def load_script(filename: str):
    spec = importlib.util.spec_from_file_location(filename.removesuffix(".py").replace("-", "_"), SCRIPTS / filename)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve string annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pins = load_script("apm-pins.py")
report = load_script("skillspector-report.py")
cell = report.cell


@dataclass
class FileChange:
    name: str
    path: str
    status: str
    old: tuple[str, str] | None
    new: tuple[str, str] | None
    additions: int = 0
    deletions: int = 0
    diff: str | None = None
    binary: bool = False
    notes: list[str] = field(default_factory=list)


@dataclass
class PinChange:
    old: object | None
    new: object | None
    old_commit: str | None = None
    new_commit: str | None = None
    files: list[FileChange] = field(default_factory=list)
    unchanged: int = 0
    compare_files: int | None = None
    error: str | None = None
    changed_at: datetime | None = None
    age_error: str | None = None

    @property
    def dependency(self):
        return self.new or self.old

    @property
    def changed(self) -> list[FileChange]:
        return [item for item in self.files if item.status != "unchanged"]


def manifest_at(root: Path, revision: str) -> str:
    """Return apm.yml at `revision` of the repository at `root`; empty when the revision has none."""
    result = subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{revision}:{pins.MANIFEST}"],
                            env=pins.git_env(), capture_output=True, check=False)
    if result.returncode:
        subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", f"{revision}^{{commit}}"],
                       env=pins.git_env(), capture_output=True, check=False).check_returncode()
        return ""
    return subprocess.run(["git", "-C", str(root), "show", f"{revision}:{pins.MANIFEST}"], env=pins.git_env(),
                          capture_output=True, check=True).stdout.decode("utf-8")


def pin_changes(base: list, head: list) -> list[PinChange]:
    old, new = {item.key: item for item in base}, {item.key: item for item in head}
    return [PinChange(old.get(key), new.get(key)) for key in sorted(old.keys() | new.keys())
            if old.get(key) is None or new.get(key) is None or old[key].ref != new[key].ref]


def frontmatter(text: str) -> dict[str, str]:
    """Return the raw text of each top-level frontmatter key, so any change in its value shows."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = next((index for index in range(1, len(lines)) if lines[index].strip() in ("---", "...")), None)
    keys, current = {}, None
    for line in lines[1:end]:
        match = re.match(r"([A-Za-z0-9_-]+)\s*:(.*)", line)
        if match and not line[0].isspace():
            current = match.group(1)
            keys[current] = match.group(2).strip()
        elif current and line.strip() and not line.lstrip().startswith("#"):
            keys[current] = f"{keys[current]} {line.strip()}".strip()
    return keys


def executable(name: str, mode: str | None) -> bool:
    return mode == "100755" or PurePosixPath(name).suffix.lower() in EXECUTABLE_SUFFIXES


def decode(data: bytes | None) -> str | None:
    if data is None:
        return ""
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def compare_file(change: FileChange, old: bytes | None, new: bytes | None) -> None:
    old_text, new_text = decode(old), decode(new)
    if old_text is None or new_text is None:
        change.binary = True
    else:
        lines = list(difflib.unified_diff(old_text.splitlines(), new_text.splitlines(),
                                          f"a/{change.name}" if old is not None else "/dev/null",
                                          f"b/{change.name}" if new is not None else "/dev/null", lineterm=""))
        # The first two lines are the ---/+++ file headers; content lines may start with ++ or -- too.
        change.additions = sum(line.startswith("+") for line in lines[2:])
        change.deletions = sum(line.startswith("-") for line in lines[2:])
        change.diff = "\n".join(lines)
        if change.name.endswith(".md"):
            before, after = frontmatter(old_text), frontmatter(new_text)
            for key in WATCHED_KEYS:
                if before.get(key) != after.get(key):
                    change.notes.append(f"`{key}`: {describe(before.get(key))} → {describe(after.get(key))}")
    old_mode, new_mode = (change.old or (None,))[0], (change.new or (None,))[0]
    if change.status == "added" and executable(change.name, new_mode):
        change.notes.append("new executable file")
    elif change.status == "modified":
        if old_mode != new_mode:
            change.notes.append(f"file mode {old_mode} → {new_mode} "
                                f"({'executable bit set' if new_mode == '100755' else 'executable bit removed'})")
        if change.old[1] != change.new[1] and executable(change.name, new_mode):
            change.notes.append("executable file changed")


def describe(value: str | None) -> str:
    return "(not set)" if value is None else (cell(value, 160) or "(empty)")


def resolve(change: PinChange, upstream) -> None:
    dependency = change.dependency
    if dependency.path is None:
        raise pins.PinError("whole-package dependency; review the upstream repository by hand")
    entries = {}
    for side in ("old", "new"):
        pin = getattr(change, side)
        if pin is None:
            entries[side] = {}
            continue
        commit = upstream.fetch(pin.ref or "HEAD")
        setattr(change, f"{side}_commit", commit)
        # Name files relative to the pinned folder; a single-file pin keeps its file name.
        entries[side] = {name[len(dependency.path):].lstrip("/") or PurePosixPath(name).name: (name, value)
                         for name, value in upstream.entries(commit, dependency.path).items()}
    if change.old_commit and change.new_commit:
        listing = upstream.git("diff", "--name-only", "--no-renames", "-z", change.old_commit, change.new_commit)
        change.compare_files = len([name for name in listing.split(b"\0") if name])
    wanted = set()
    for name in sorted(entries["old"].keys() | entries["new"].keys()):
        old_path, old = entries["old"].get(name, (None, None))
        new_path, new = entries["new"].get(name, (None, None))
        if old == new:
            change.unchanged += 1
            continue
        status = "added" if old is None else "removed" if new is None else "modified"
        change.files.append(FileChange(name, new_path or old_path, status, old, new))
        wanted.update(side[1] for side in (old, new) if side)
    blobs = upstream.blobs(wanted)
    for item in change.files:
        compare_file(item, blobs[item.old[1]] if item.old else None, blobs[item.new[1]] if item.new else None)


def last_change(repository: str, commit: str, path: str) -> datetime:
    """Return the committer date of the newest commit at `commit` that touched `path` (GitHub API)."""
    output = gh("api", "--method", "GET", f"repos/{repository}/commits", "-f", f"sha={commit}", "-f", f"path={path}",
                "-f", "per_page=1", "--jq", ".[0].commit.committer.date // empty").strip()
    if not output:
        raise ValueError(f"GitHub lists no commit touching {path} at {commit[:12]}")
    changed = datetime.fromisoformat(output.replace("Z", "+00:00"))
    if changed.tzinfo is None:
        raise ValueError(f"GitHub returned a date without a time zone: {output}")
    return changed


def brings_content(change: PinChange) -> bool:
    """True for an added dependency or one whose pinned files changed."""
    return change.new is not None and not change.error and (change.old is None or bool(change.changed))


def review(root: Path, base: str, head: str, git_base: str = pins.GIT_BASE, ages=None) -> list[PinChange]:
    changes = pin_changes(pins.manifest_dependencies(manifest_at(root, base)),
                          pins.manifest_dependencies(manifest_at(root, head)))
    with tempfile.TemporaryDirectory(prefix="apm-pin-review-") as temporary:
        mirrors = {}
        for change in changes:
            repository = change.dependency.repository
            try:
                if repository not in mirrors:
                    mirrors[repository] = pins.Upstream(git_base, repository,
                                                        Path(temporary) / f"{len(mirrors):03d}.git")
                resolve(change, mirrors[repository])
            except pins.PinError as error:
                change.error = str(error)
    for change in changes:
        if brings_content(change):
            try:
                change.changed_at = (ages or last_change)(change.dependency.repository, change.new_commit,
                                                           change.dependency.path)
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                change.age_error = str(getattr(error, "stderr", None) or error).strip()
    return changes


def web_url(repository: str, *parts: str) -> str:
    return "/".join((WEB_BASE, repository, *parts))


def commit_link(repository: str, pin, commit: str | None) -> str:
    if pin is None:
        return "(none)"
    label = commit[:12] if commit else cell(pin.ref or "HEAD", 64)
    if pin.ref and commit and pin.ref != commit:
        label = f"{cell(pin.ref, 64)} ({commit[:12]})"
    return f"[`{label}`]({web_url(repository, 'commit', commit)})" if commit else f"`{label}`"


def file_links(change: PinChange, item: FileChange) -> str:
    repository, path = change.dependency.repository, quote(item.path, safe="/")
    links = []
    if item.old:
        links.append(f"[old]({web_url(repository, 'blob', change.old_commit, path)})")
    if item.new:
        links.append(f"[new]({web_url(repository, 'blob', change.new_commit, path)})")
    if change.old_commit and change.new_commit:
        if change.compare_files is not None and change.compare_files <= COMPARE_FILES:
            # GitHub anchors each file in a compare view at the SHA-256 of its path.
            anchor = hashlib.sha256(item.path.encode("utf-8")).hexdigest()
            compare = web_url(repository, "compare", f"{change.old_commit}...{change.new_commit}")
            links.append(f"[diff]({compare}#diff-{anchor})")
        links.append(f"[history]({web_url(repository, 'commits', change.new_commit, path)})")
    return " · ".join(links)

def fence(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def diff_block(item: FileChange, truncate: bool) -> str:
    text = item.diff or ""
    lines = text.split("\n")
    note = ""
    if truncate and (len(lines) > DIFF_LINES or len(text) > DIFF_CHARS):
        kept = []
        size = 0
        for line in lines[:DIFF_LINES]:
            if size + len(line) + 1 > DIFF_CHARS:
                break
            kept.append(line)
            size += len(line) + 1
        note = f"\n_Truncated: showing {len(kept)} of {len(lines)} diff lines; see the links above or the full report._\n"
        text = "\n".join(kept)
    marks = fence(text)
    return (f"<details><summary>Diff: {cell(item.name, 200)} (+{item.additions} −{item.deletions})</summary>\n\n"
            f"{marks}diff\n{text}\n{marks}\n{note}\n</details>")


def day(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d")


def age(change: PinChange, now: datetime) -> str:
    days = (now - change.changed_at).days
    return f"{day(change.changed_at)} ({days} day{'s' if days != 1 else ''} ago)"


def section(change: PinChange, included: list | None, rows: int | None, now: datetime) -> list[str]:
    dependency = change.dependency
    repository = dependency.repository
    old_link = commit_link(repository, change.old, change.old_commit)
    new_link = commit_link(repository, change.new, change.new_commit)
    title = "added" if change.old is None else "removed" if change.new is None else "moved"
    lines = [f"### {cell(dependency.path or '(whole repository)', 200)} ({cell(repository, 120)})", "",
             f"Pin {title}: {old_link} → {new_link}"]
    if change.error:
        return [*lines, "", f"⚠️ Could not compare this pin: {cell(change.error, 600)}"]
    if change.age_error:
        lines.append(f"⚠️ Upstream age unknown: {cell(change.age_error, 300)}")
    elif change.changed_at:
        lines.append(f"Last upstream change to this path: {age(change, now)}")
    counts = {status: sum(item.status == status for item in change.files) for status in ("modified", "added", "removed")}
    summary = ", ".join(f"{count} {status}" for status, count in counts.items() if count)
    summary += f"{', ' if summary else ''}{change.unchanged} unchanged"
    if change.old_commit and change.new_commit:
        summary += (f" · [upstream commits]({web_url(repository, 'compare', f'{change.old_commit}...{change.new_commit}')})")
        if change.compare_files is not None and change.compare_files > COMPARE_FILES:
            summary += f" ({change.compare_files} files changed repository-wide, too many for per-file compare links)"
    lines.extend([summary, "", "| File | Change | Links |", "| --- | --- | --- |"])
    for item in change.files[:rows]:
        delta = "binary" if item.binary else f"+{item.additions} −{item.deletions}"
        status = f"{item.status} ({delta})"
        if item.notes:
            status += " ⚠️"
        lines.append(f"| {cell(item.name, 200)} | {status} | {file_links(change, item)} |")
    if rows is not None and len(change.files) > rows:
        lines.append(f"\n_Showing {rows} of {len(change.files)} changed files; the full report lists them all._")
    omitted = 0
    for item in change.files:
        if item.binary or not item.diff:
            continue
        if included is None or id(item) in included:
            lines.extend(["", diff_block(item, included is not None)])
        else:
            omitted += 1
    if omitted:
        lines.extend(["", f"_{omitted} diff{'s' if omitted != 1 else ''} omitted to keep this comment under "
                      "GitHub's size limit; use the links above or the full report._"])
    return lines


def priority(item: FileChange) -> tuple[int, int]:
    """Diff budget order: changed permissions, entry points, other instructions, other changes, new code.

    Smaller diffs first within a tier, so more of them fit.
    """
    name = PurePosixPath(item.name).name
    if any("executable" not in note for note in item.notes):
        tier = 0
    elif item.status != "removed" and (name == "SKILL.md" or name.endswith(ENTRY_SUFFIXES)):
        tier = 1
    elif item.status == "modified":
        tier = 2 if name.endswith(".md") else 3
    else:
        tier = 4 if item.notes else 5
    return tier, len(item.diff or "")


def render(changes: list[PinChange], limit: int | None = COMMENT_LIMIT, now: datetime | None = None) -> str:
    """Return the comment Markdown; with a limit, diffs are capped and the rest dropped to fit.

    Diffs get space in `priority` order.
    """
    now = now or datetime.now(timezone.utc)

    def compose(changes, included, rows):
        return compose_comment(changes, included, rows, now)

    if limit is None:
        return compose(changes, None, None)
    rows = TABLE_ROWS
    while len(compose(changes, set(), rows)) > limit:
        if rows <= 1:
            raise ValueError("The review comment exceeds GitHub's size limit even without diffs.")
        rows //= 2
    diffs = sorted((item for change in changes if not change.error for item in change.files
                    if item.diff and not item.binary),
                   key=priority)
    included = []
    size = len(compose(changes, included, rows))
    for item in diffs:
        extra = len(diff_block(item, True)) + 2
        if size + extra <= limit:
            included.append(id(item))
            size += extra
    body = compose(changes, included, rows)
    while len(body) > limit and included:
        included.pop()
        body = compose(changes, included, rows)
    return body


def compose_comment(changes: list[PinChange], included: list | None, rows: int | None, now: datetime) -> str:
    content = [change for change in changes if change.error or change.changed or change.old is None or change.new is None]
    same = [change for change in changes if change not in content]
    repositories = sorted({change.dependency.repository for change in changes})
    lines = [MARKER, "## APM dependency review", "",
             f"This PR moves {len(changes)} apm.yml pin{'s' if len(changes) != 1 else ''} in "
             f"{', '.join(cell(name, 120) for name in repositories)}. Each pinned path is compared file by file "
             "between the old and the new upstream commit. Upstream text is untrusted: read the diffs below "
             "before approving."]
    notes = [(change, item, note) for change in changes for item in change.files for note in item.notes]
    errors = [change for change in changes if change.error]
    if notes or errors:
        lines.extend(["", "### ⚠️ Permission-relevant changes", ""])
        # The full report (no row cap) lists every callout.
        shown = len(notes) if rows is None else NOTES_SHOWN
        for change, item, note in notes[:shown]:
            lines.append(f"- {cell(change.dependency.repository, 120)}: {cell(item.name, 200)}: {note}")
        if len(notes) > shown:
            lines.append(f"- … and {len(notes) - shown} more; see the file tables below.")
        lines.extend(f"- {cell(change.dependency.key, 200)}: could not be compared" for change in errors)
    for change in content:
        lines.extend(["", *section(change, included, rows, now)])
    if same:
        lines.extend(["", f"<details><summary>Unchanged at the new pin ({len(same)})</summary>", "",
                      "The pin moved but every pinned file is identical:", ""])
        for change in same:
            repository = change.dependency.repository
            lines.append(f"- {cell(change.dependency.path or change.dependency.key, 200)} ({cell(repository, 120)}): "
                         f"{commit_link(repository, change.old, change.old_commit)} → "
                         f"{commit_link(repository, change.new, change.new_commit)}, "
                         f"{change.unchanged} file{'s' if change.unchanged != 1 else ''}")
        lines.extend(["", "</details>"])
    run = os.environ.get("GITHUB_RUN_ID")
    server, repository = os.environ.get("GITHUB_SERVER_URL", WEB_BASE), os.environ.get("GITHUB_REPOSITORY")
    if run and repository and server.startswith("https://"):
        url = f"{server.rstrip('/')}/{quote(repository, safe='/')}/actions/runs/{quote(run, safe='')}"
        lines.extend(["", f"Full untruncated report: `apm-pin-review` artifact of the [workflow run]({url}). "
                      "SkillSpector scans the new pins in its own check."])
    return "\n".join(lines) + "\n"


def write_output(changed: bool) -> None:
    line = f"changed={'true' if changed else 'false'}"
    print(line)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.write(line + "\n")


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, check=True, text=True, encoding="utf-8").stdout


def post(repository: str, number: int, body_file: Path | None, author: str) -> str:
    """Update the sticky comment, or create it; without a body, delete it.

    Returns 'updated', 'created', 'deleted' or 'none'.
    """
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) or number < 1:
        raise ValueError("Expected --repo OWNER/REPO and a positive --pr.")
    if body_file is not None and not body_file.read_text(encoding="utf-8").startswith(MARKER):
        raise ValueError(f"{body_file} is not an apm-pin-review comment.")
    query = (f'.[] | select(.user.login == "{author}" and (.body | startswith("{MARKER}"))) | .id')
    existing = gh("api", "--paginate", f"repos/{repository}/issues/{number}/comments", "--jq", query).split()
    if body_file is None:
        # The PR no longer moves a pin (e.g. a later push reverted it): drop the stale review.
        for comment in existing:
            gh("api", "--method", "DELETE", f"repos/{repository}/issues/comments/{comment}")
        return "deleted" if existing else "none"
    if existing:
        gh("api", "--method", "PATCH", f"repos/{repository}/issues/comments/{existing[0]}",
           "-F", f"body=@{body_file}")
        return "updated"
    gh("api", "--method", "POST", f"repos/{repository}/issues/{number}/comments", "-F", f"body=@{body_file}")
    return "created"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    render_command = commands.add_parser("render", help="write the review comment for a pin bump")
    render_command.add_argument("--root", type=Path, default=SCRIPTS.parent)
    render_command.add_argument("--base", required=True, help="revision with the old apm.yml")
    render_command.add_argument("--head", required=True, help="revision with the new apm.yml")
    render_command.add_argument("--output", type=Path, required=True)
    render_command.add_argument("--full", type=Path, help="also write the report without size caps here")
    render_command.add_argument("--git-base", default=pins.GIT_BASE, help=f"git host URL (default: {pins.GIT_BASE})")
    post_command = commands.add_parser("post", help="create or update the sticky comment, or delete it")
    post_command.add_argument("--repo", required=True)
    post_command.add_argument("--pr", type=int, required=True)
    target = post_command.add_mutually_exclusive_group(required=True)
    target.add_argument("--body-file", type=Path)
    target.add_argument("--clear", action="store_true", help="delete the sticky comment")
    post_command.add_argument("--author", default="github-actions[bot]", help="login that owns the sticky comment")
    args = parser.parse_args(argv)
    try:
        if args.command == "post":
            print(f"{post(args.repo, args.pr, args.body_file, args.author)} the apm-pin-review comment")
            return 0
        changes = review(args.root.resolve(), args.base, args.head, args.git_base)
        now = datetime.now(timezone.utc)
        if changes:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(render(changes, now=now), encoding="utf-8")
            if args.full:
                args.full.parent.mkdir(parents=True, exist_ok=True)
                args.full.write_text(render(changes, limit=None, now=now), encoding="utf-8")
        write_output(bool(changes))
    except (OSError, ValueError, pins.PinError, subprocess.CalledProcessError) as error:
        detail = getattr(error, "stderr", None) or error
        print(f"apm-pin-review: {pins.scanner.printable(str(detail).strip())}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
