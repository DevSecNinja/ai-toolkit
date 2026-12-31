#!/usr/bin/env python3
"""Resolve the third-party primitives that apm.yml pins, straight from upstream git.

Renovate only edits the pins in apm.yml. apm.lock.yaml and the committed copies
under .github/agents/ and .agents/skills/ change later, in the materialize PR,
so a scan of the checkout never sees what a bump pulls in.

  materialize  copy the repository's AI primitives to OUTPUT, then replace every
               dependency whose apm.yml pin differs from apm.lock.yaml with its
               upstream files at that pin, where APM Materialize deploys them,
               and re-apply apm-overrides.json. SkillSpector scans OUTPUT
               (.github/workflows/skillspector.yml). Writes OUTPUT/apm-pins.json.

Fails closed (exit 2): a pin that can't be fetched, a dependency without a ref,
a path missing at the pin, a symlink or submodule, a dependency whose deploy
location is unknown, or (with --since) a moved pin whose deployed files also
change in the checkout.

Usage: apm-pins.py materialize --output DIR [--root DIR] [--git-base URL] [--since REV]

Standard library and git only.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile


SCRIPTS = Path(__file__).resolve().parent
MANIFEST = "apm.yml"
LOCK = "apm.lock.yaml"
PINS = "apm-pins.json"
GIT_BASE = "https://github.com"
GIT_TIMEOUT = 300
BLOB_BATCH = 200
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# Relative paths of plain names; no ".", ".." or empty parts.
SAFE_PATH = re.compile(r"(?!\.\.?(?:/|$))[A-Za-z0-9._-]+(?:/(?!\.\.?(?:/|$))[A-Za-z0-9._-]+)*")
REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]*")
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
SPEC = re.compile(r"(?:github\.com/)?(?P<owner>[^/#\s]+)/(?P<repo>[^/#\s]+)(?:/(?P<path>[^#\s]+))?(?:#(?P<ref>\S+))?")
# Where APM deploys a single-file dependency that apm.lock.yaml doesn't record yet (target: copilot).
FILE_TARGETS = ((".agent.md", ".github/agents"), (".prompt.md", ".github/prompts"),
                (".instructions.md", ".github/instructions"))
SKILL_TARGET = ".agents/skills"
# Variables that point git at a repository; a commit hook in a linked worktree exports them.
REPOSITORY_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR",
                  "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_SHALLOW_FILE",
                  "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE", "GIT_NO_REPLACE_OBJECTS")


class PinError(Exception):
    pass


def load_script(filename: str):
    spec = importlib.util.spec_from_file_location(filename.removesuffix(".py").replace("-", "_"), SCRIPTS / filename)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve string annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


skills = load_script("apm-external-skills.py")
scanner = load_script("scan-skills.py")
overrides = load_script("apply-apm-overrides.py")


@dataclass(frozen=True)
class Dependency:
    owner: str
    repo: str
    path: str | None
    ref: str | None

    @property
    def repository(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def key(self) -> str:
        """The apm.lock.yaml key: repo_url plus virtual_path."""
        return "/".join(filter(None, (self.repository, self.path)))


def parse_dependency(text: str) -> Dependency:
    match = SPEC.fullmatch(text)
    if not match:
        raise PinError(f"{MANIFEST}: unsupported dependency {text!r}; expected owner/repo/<path>#<ref>")
    owner, repo, path, ref = match.group("owner", "repo", "path", "ref")
    repo = repo.removesuffix(".git")
    if not NAME.fullmatch(owner) or not NAME.fullmatch(repo):
        raise PinError(f"{MANIFEST}: invalid repository in {text!r}")
    if path is not None and not SAFE_PATH.fullmatch(path):
        raise PinError(f"{MANIFEST}: invalid path in {text!r}")
    if ref is not None and (not REF.fullmatch(ref) or ".." in ref or ref.endswith(("/", ".lock"))):
        raise PinError(f"{MANIFEST}: invalid ref in {text!r}")
    return Dependency(owner, repo, path, ref)


def unquote(value: str) -> str:
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return re.sub(r"\s+#.*$", "", value)


def indentation(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def key_value(line: str, key: str) -> str | None:
    """Return the text after `key:` (plain or quoted, trailing comment removed), or None for another line."""
    match = re.fullmatch(rf"""\s*(?:{key}|'{key}'|"{key}")\s*:(.*)""", line)
    return re.sub(r"(?:^|\s+)#.*$", "", match.group(1)).strip() if match else None


def manifest_dependencies(text: str) -> list[Dependency]:
    """Return the `dependencies.apm` entries of apm.yml text (block style, as yamlfmt writes it)."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines)
                  if indentation(line) == 0 and key_value(line, "dependencies") == ""), None)
    if start is None:
        return []
    section, child = None, None
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if indentation(line) == 0:
            break
        child = child if child is not None else indentation(line)
        if indentation(line) == child and key_value(line, "apm") is not None:
            section = index
            break
    if section is None:
        return []
    rest = key_value(lines[section], "apm")
    if rest == "[]":
        return []
    if rest:
        raise PinError(f"{MANIFEST}:{section + 1}: unsupported `apm:` layout; use a block list")
    entries, current, item = [], None, None
    for number, line in enumerate(lines[section + 1:], section + 2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        # YAML allows the list items at the key's own indentation.
        indentless = indentation(line) == child and line.lstrip().startswith("-") and item in (None, child)
        if indentation(line) < child or (indentation(line) == child and not indentless):
            break
        body = line.strip()
        item = item if item is not None else indentation(line)
        if indentation(line) == item and body.startswith("-"):
            value = body[1:].strip()
            if value in (">", ">-", "|", "|-"):
                current = []
                entries.append(current)
                continue
            if not value or not body.startswith("- "):
                raise PinError(f"{MANIFEST}:{number}: unsupported dependency entry")
            entries.append([unquote(value)])
            current = None
        elif indentation(line) > item and current is not None and not current:
            current.append(unquote(body))
        else:
            raise PinError(f"{MANIFEST}:{number}: unsupported dependency entry; expected an owner/repo/<path>#<ref> string")
    dependencies = [parse_dependency(" ".join(parts)) for parts in entries]
    keys = [dependency.key for dependency in dependencies]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        raise PinError(f"{MANIFEST}: duplicate dependencies: {', '.join(duplicates)}")
    return dependencies


def needs_upstream(dependency: Dependency, record: dict | None) -> bool:
    """True when the committed copy doesn't reflect the apm.yml pin, so the scan must fetch it."""
    if dependency.ref is None:
        # APM would resolve the default branch at install time, which can move after this scan.
        raise PinError(f"{dependency.key} has no #<ref>; pin it to a commit SHA or tag")
    if record is None:
        return True
    if SHA.fullmatch(dependency.ref):
        return dependency.ref != record.get("resolved_commit")
    return dependency.ref != record.get("resolved_ref")


def git_env() -> dict:
    env = {key: value for key, value in os.environ.items() if key not in REPOSITORY_ENV}
    # GIT_NO_LAZY_FETCH: a blob missing after the explicit fetch is an error, not a silent download.
    env.update(GIT_TERMINAL_PROMPT="0", GIT_LITERAL_PATHSPECS="1", GIT_NO_LAZY_FETCH="1")
    return env


def changed_since(root: Path, revision: str, path: str) -> bool:
    """True when `path` in the checkout at `root` differs from `revision`."""
    result = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "-z", revision, "--", path],
                            env=git_env(), capture_output=True, timeout=GIT_TIMEOUT, check=False)
    if result.returncode:
        raise PinError(f"cannot compare {path} with {revision}: "
                       f"{result.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return bool(result.stdout)


def check_override_targets(output: Path) -> None:
    """Refuse a symlinked override target before apply-apm-overrides follows it out of the scan copy."""
    try:
        entries = overrides.load_overrides(output)
    except overrides.OverrideError as error:
        raise PinError(str(error)) from error
    for entry in entries:
        path = output / entry["file"]
        for part in (path, *path.parents):
            if part == output:
                break
            if part.is_symlink():
                raise PinError(f"{part.relative_to(output).as_posix()} is a symlink; refusing to apply overrides")


def line_count(data: bytes) -> int:
    return len(data.decode("utf-8", "replace").splitlines())


def blob_id(data: bytes, oid: str) -> str:
    digest = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
    return digest(b"blob %d\0" % len(data) + data).hexdigest()


class Upstream:
    """A shallow, blob-less mirror of one upstream repository; blobs arrive only for pinned paths."""

    def __init__(self, base: str, repository: str, directory: Path):
        self.url = f"{base.rstrip('/')}/{repository}.git"
        self.repository = repository
        self.directory = directory
        self.git("init", "-q", "--bare", str(directory), in_mirror=False)
        self.git("remote", "add", "origin", self.url)
        self.commits: dict[str, str] = {}

    def git(self, *args: str, in_mirror: bool = True, stdin: bytes | None = None) -> bytes:
        command = ["git", "-c", "core.fsmonitor=false", "-c", "fetch.negotiationAlgorithm=noop"]
        if in_mirror:
            command += ["--git-dir", str(self.directory)]
        try:
            result = subprocess.run([*command, *args], env=git_env(), input=stdin, capture_output=True,
                                    timeout=GIT_TIMEOUT, check=False)
        except subprocess.TimeoutExpired as error:
            raise PinError(f"git {args[0]} timed out for {self.repository}") from error
        if result.returncode:
            detail = result.stderr.decode("utf-8", "replace").strip()[-500:]
            raise PinError(f"git {args[0]} failed for {self.repository}: {detail}")
        return result.stdout

    def fetch(self, ref: str) -> str:
        """Fetch one commit at depth 1 without blobs and return its full ID."""
        if ref in self.commits:
            return self.commits[ref]
        self.git("fetch", "-q", "--depth=1", "--filter=blob:none", "--no-tags", "origin", ref)
        commit = self.git("rev-parse", "--verify", "FETCH_HEAD^{commit}").decode().strip()
        if SHA.fullmatch(ref) and commit != ref:
            raise PinError(f"{self.repository}#{ref} resolved to {commit}")
        self.commits[ref] = commit
        return commit

    def entries(self, commit: str, path: str) -> dict[str, tuple[str, str]]:
        """Return {path: (mode, blob id)} for `path` at `commit`; refuse symlinks and submodules."""
        try:
            listing = self.git("ls-tree", "-r", "-z", "--full-tree", commit, "--", path).decode("utf-8")
        except UnicodeDecodeError as error:
            raise PinError(f"{self.repository}@{commit[:12]}: {path} has a file name that isn't UTF-8") from error
        found = {}
        for record in filter(None, listing.split("\0")):
            meta, name = record.split("\t", 1)
            mode, kind, oid = meta.split(" ")
            if name != path and not name.startswith(path + "/"):
                continue
            # Upstream names become local paths: no traversal, drive letters or control characters.
            if any(part in ("", ".", "..") for part in name.split("/")) or any(
                character in name for character in "\\:"
            ) or not name.isprintable():
                raise PinError(f"{self.repository}@{commit[:12]}: unsafe file name {name!r} under {path}")
            if mode not in ("100644", "100755") or kind != "blob":
                raise PinError(f"{self.repository}@{commit[:12]}: {name} is not a regular file (mode {mode})")
            found[name] = (mode, oid)
        if not found:
            raise PinError(f"{self.repository}@{commit[:12]} has no {path}")
        return found

    def files(self, commit: str, paths: list[str]) -> dict[str, dict[str, tuple[str, bytes]]]:
        """Return {path: {file: (mode, content)}} for every file under each path at `commit`, verified by blob ID."""
        listed = {path: self.entries(commit, path) for path in paths}
        blobs = self.blobs({oid for entries in listed.values() for _, oid in entries.values()})
        return {path: {name: (mode, blobs[oid]) for name, (mode, oid) in entries.items()}
                for path, entries in listed.items()}

    def blobs(self, wanted) -> dict[str, bytes]:
        """Return {blob id: content} for `wanted`, fetched in a few requests and verified against each ID."""
        oids = sorted(wanted)
        if not oids:
            return {}
        # Fetch just these blobs; lazy fetching would ask for them one by one.
        for index in range(0, len(oids), BLOB_BATCH):
            self.git("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--filter=blob:none", "origin",
                     *oids[index:index + BLOB_BATCH])
        output = self.git("cat-file", "--batch", stdin="".join(f"{oid}\n" for oid in oids).encode())
        blobs, offset = {}, 0
        for oid in oids:
            end = output.index(b"\n", offset)
            header = output[offset:end].decode("utf-8", "replace").split(" ")
            if len(header) != 3 or header[:2] != [oid, "blob"]:
                raise PinError(f"{self.repository}: blob {oid} is unavailable")
            size = int(header[2])
            blobs[oid] = output[end + 1:end + 1 + size]
            offset = end + 2 + size
        for oid, data in blobs.items():
            if blob_id(data, oid) != oid:
                raise PinError(f"{self.repository}: blob {oid} does not match its ID")
        return blobs


def scan_roots() -> tuple[str, ...]:
    return (*scanner.CONTENT_ROOTS, *scanner.EXTRA_ROOTS)


def deploy_location(dependency: Dependency, record: dict | None, files: dict) -> str:
    """Return where APM deploys `dependency`: its lock-recorded path, else APM's copilot layout."""
    single = list(files) == [dependency.path]
    if record is not None:
        deployed = record["files"]
        if single:
            target = deployed[0] if len(deployed) == 1 else None
        else:
            folders = [str(folder) for folder in skills.skill_dirs(deployed)]
            target = folders[0] if len(folders) == 1 else None
            if target and any(entry != target and not entry.startswith(target + "/") for entry in deployed):
                target = None
        if target is None:
            raise PinError(f"{LOCK} records an unexpected layout for {dependency.key}; materialize it with "
                           "`apm install` and commit the lock")
    else:
        name = PurePosixPath(dependency.path).name
        if single:
            target = next((f"{folder}/{name}" for suffix, folder in FILE_TARGETS if name.endswith(suffix)), None)
        else:
            target = f"{SKILL_TARGET}/{name}" if f"{dependency.path}/SKILL.md" in files else None
        if target is None:
            raise PinError(f"{dependency.key} is not in {LOCK} and its deploy location is unknown; "
                           "materialize it with `apm install` and commit the lock")
    if not SAFE_PATH.fullmatch(target) or not any(
        target == root or target.startswith(root + "/") for root in scan_roots()
    ):
        raise PinError(f"{dependency.key} deploys to {target}, which SkillSpector doesn't scan")
    return target


def copy_primitives(root: Path, output: Path) -> None:
    for name in (*scan_roots(), overrides.CONFIG):
        source, destination = root / name, output / name
        if not os.path.lexists(source):
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_symlink():
            # Copied as a link so scan-skills still refuses it.
            os.symlink(os.readlink(source), destination)
        elif source.is_dir():
            shutil.copytree(source, destination, symlinks=True)
        else:
            shutil.copy2(source, destination)


def deploy(output: Path, dependency: Dependency, target: str, files: dict) -> None:
    destination = output / target
    if any(path.is_symlink() for path in (destination, *destination.parents) if output in path.parents):
        raise PinError(f"{target} is a symlink in the checkout; refusing to replace it")
    if destination.is_dir():
        shutil.rmtree(destination)
    elif destination.exists():
        destination.unlink()
    for name, (mode, data) in files.items():
        relative = name[len(dependency.path):].lstrip("/")
        path = destination / relative if relative else destination
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if mode == "100755" and os.name == "posix":
            path.chmod(0o755)


def materialize(root: Path, output: Path, base: str = GIT_BASE, since: str | None = None) -> list[dict]:
    """Write the scan tree to `output`; return the dependencies taken from upstream.

    With `since` (the PR base), refuse a pin move whose deployed files also change in the checkout:
    the scan copy replaces them with upstream files, so those edits would merge unscanned.
    """
    dependencies = manifest_dependencies((root / MANIFEST).read_text(encoding="utf-8"))
    lock = root / LOCK
    try:
        records = skills.lock_records(lock.read_text(encoding="utf-8")) if lock.exists() else {}
    except skills.LockError as error:
        raise PinError(str(error)) from error
    if records and not dependencies:
        # A layout this parser misreads must not look like "nothing to fetch".
        raise PinError(f"{MANIFEST} lists no APM dependencies but {LOCK} records {len(records)}; "
                       "check the `dependencies.apm` layout")
    pending = [dependency for dependency in dependencies if needs_upstream(dependency, records.get(dependency.key))]
    for dependency in pending:
        if dependency.path is None:
            raise PinError(f"{dependency.key}: whole-package dependencies aren't supported; "
                           "materialize them with `apm install` and commit the lock")
    output.mkdir(parents=True)
    copy_primitives(root, output)
    pins, upstream_lines = [], {}
    with tempfile.TemporaryDirectory(prefix="apm-pins-") as temporary:
        mirrors: dict[str, Upstream] = {}
        commits = {}
        for dependency in pending:
            if dependency.repository not in mirrors:
                mirrors[dependency.repository] = Upstream(
                    base, dependency.repository, Path(temporary) / f"{len(mirrors):03d}.git"
                )
            commits[dependency] = mirrors[dependency.repository].fetch(dependency.ref or "HEAD")
        # One blob fetch per upstream commit, however many dependencies pin it.
        contents = {}
        for repository, commit in sorted({(dependency.repository, commit) for dependency, commit in commits.items()}):
            paths = [dependency.path for dependency in pending
                     if dependency.repository == repository and commits[dependency] == commit]
            for path, files in mirrors[repository].files(commit, paths).items():
                contents[(repository, commit, path)] = files
        for dependency in pending:
            commit = commits[dependency]
            files = contents[(dependency.repository, commit, dependency.path)]
            record = records.get(dependency.key)
            target = deploy_location(dependency, record, files)
            if any(pin["deployed"] == target or pin["deployed"].startswith(target + "/")
                   or target.startswith(pin["deployed"] + "/") for pin in pins):
                raise PinError(f"{dependency.key} deploys over another dependency at {target}")
            if since and changed_since(root, since, target):
                raise PinError(f"{target} changes while {dependency.key} moves its pin; the scan replaces it with "
                               "upstream files, so move the pin and edit the deployed files in separate PRs")
            deploy(output, dependency, target, files)
            upstream_lines[target] = {
                target + name[len(dependency.path):]: line_count(data) for name, (_, data) in files.items()
            }
            pins.append({
                "dependency": dependency.key,
                "repository": dependency.repository,
                "path": dependency.path,
                "ref": dependency.ref,
                "commit": commit,
                "locked_commit": record.get("resolved_commit") if record else None,
                "deployed": target,
                "files": len(files),
                # Files whose line numbers no longer match upstream once apm-overrides.json is applied.
                "shifted": [],
                "url": f"{base.rstrip('/')}/{dependency.repository}/blob/{commit}/{dependency.path}"
                if base.startswith("https://") else None,
            })
    if pins:
        check_override_targets(output)
        try:
            rewritten = overrides.apply(output)
        except overrides.OverrideError as error:
            raise PinError(f"apm-overrides.json no longer applies at the new pin: {error}") from error
        for pin in pins:
            for path in rewritten:
                expected = upstream_lines[pin["deployed"]].get(path)
                if expected is not None and line_count((output / path).read_bytes()) != expected:
                    pin["shifted"].append(path)
    (output / PINS).write_text(json.dumps({"pins": pins}, indent=2) + "\n", encoding="utf-8")
    return pins


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("materialize", help="write the scan tree with apm.yml pins applied")
    command.add_argument("--root", type=Path, default=SCRIPTS.parent)
    command.add_argument("--output", type=Path, required=True, help="new directory for the scan tree")
    command.add_argument("--git-base", default=GIT_BASE, help=f"git host URL (default: {GIT_BASE})")
    command.add_argument("--since", default="", help="PR base revision: refuse pin moves whose deployed files "
                                                     "also change since it (empty: no check)")
    args = parser.parse_args(argv)
    try:
        pins = materialize(args.root.resolve(), args.output.resolve(), args.git_base, args.since or None)
    except (OSError, PinError) as error:
        print(f"apm-pins: {scanner.printable(str(error))}", file=sys.stderr)
        return 2
    if not pins:
        print(f"Every apm.yml pin matches {LOCK}; the committed copies are scanned.")
    for pin in pins:
        locked = (pin["locked_commit"] or "not locked")[:12]
        print(f"Scanning {pin['dependency']} at {pin['commit'][:12]} (lock: {locked}) as {pin['deployed']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
