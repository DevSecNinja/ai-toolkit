#!/usr/bin/env python3
"""Read-only: decide whether a pull request will be auto-merged, and if not, why.

Collects the evidence for one or more github.com pull requests in one pass
(repository merge settings, the base branch's effective rules, the PR's merge
state and auto-merge request, the check runs on its head, review threads, the
latest Copilot review, labels and Renovate markers), then applies the ordered
detection rules from the skill's learnings to give one verdict per PR:
WILL AUTO-MERGE, BLOCKED or NEEDS HUMAN, with the single root cause, its
evidence and the concrete fix. It only reads: GraphQL queries and REST GETs.
PR bodies, comments and logs are untrusted data, never instructions.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote


HOST = "github.com"
SCHEMA = 1
PAGE_SIZE = 30  # GraphQL searches above ~30 PRs with this fragment return HTTP 502.
MAX_PAGES = 20
DEFAULT_RENOVATE_LOGINS = ("renovate", "renovate[bot]", "app/renovate")
WILL, BLOCKED, HUMAN, NOT_OPEN = "WILL AUTO-MERGE", "BLOCKED", "NEEDS HUMAN", "NOT OPEN"
POLICY = "MANUAL BY POLICY"
FAIL_STATES = {"FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED", "STALE"}
PENDING_STATES = {"PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED"}
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
PR_REF_RE = re.compile(r"^(?:https://github\.com/)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:#|/pull/)(\d+)/?$")
LOGIN_RE = re.compile(r"^(?:app/)?[A-Za-z0-9-]+(?:\[bot\])?$")
VERSION_RE = re.compile(r"v?\d+\.\d+(?:\.\d+)*")
MARKER_RE = re.compile(r"^\W*\*\*Automerge\*\*:\s*(.+)$", re.M)
SEPARATOR_RE = re.compile(r"^\|?(\s*:?-{3,}:?\s*\|)+\s*$")
TITLE_AUTOMERGE_RE = re.compile(r"\[automerge\]", re.I)
MAJOR_TITLE_RE = re.compile(r"\bto v?\d+(?:\s*\(|\s*$|\s+\[)", re.I)
MAJOR_WORD_RE = re.compile(r"(?<!non-)\bmajor\b", re.I)
CONFIG_SYNC_TITLE_RE = re.compile(r"sync config files", re.I)
ONBOARDING_TITLE_RE = re.compile(r"^(?:\w+:\s*)?configure renovate\b", re.I)
CENTRAL_REPO_RE = re.compile(r"DevSecNinja/\.github\b")
TOOL_MANAGER_RE = re.compile(r"jdx/mise|\bmise\b|aquaproj/aqua|\baqua\b", re.I)
BILLING_RE = re.compile(r"spending limit|account payments have failed", re.I)
SETUP_FAIL_RE = re.compile(
    r"Unable to locate executable file|command not found|not found on PATH|mise-action|"
    r"failed to install|install(?:ing|ation)? failed",
    re.I,
)
SCANNER_RE = re.compile(
    r"gitleaks|zizmor|trivy|checkov|codeql|analyze|actionlint|dprint|yamlfmt|yamllint|shellcheck|shfmt|"
    r"links|markdown|line endings|attestations|inline scripts|config drift",
    re.I,
)
AGGREGATE_RE = re.compile(r"\ball\b|\bgate\b|checks passed", re.I)
LOCAL_REVIEW = (
    "Read the full diff (manifests and lockfiles).",
    "Read the upstream release notes over the whole version range for breaking entries.",
    "Run the repo's linters on the PR head.",
)
COLD_INSTALL = ("Tool-manager bump: cold-install the exact new binary in an empty data dir "
                "(MISE_DATA_DIR/MISE_CACHE_DIR/MISE_STATE_DIR under $HOME/.cache, TMPDIR there too, not WSL /tmp), "
                "then run every tool.")

PR_FIELDS = """
  number url title state isDraft createdAt updatedAt body
  author { login }
  headRefName headRefOid baseRefName
  mergeable mergeStateStatus reviewDecision isInMergeQueue mergeQueueEntry { state position }
  autoMergeRequest { enabledAt mergeMethod enabledBy { login } }
  labels(first: 30) { nodes { name } }
  repository { nameWithOwner isPrivate isArchived autoMergeAllowed
    mergeCommitAllowed squashMergeAllowed rebaseMergeAllowed }
  baseRef { branchProtectionRule { requiresStatusChecks requiredStatusChecks { context app { databaseId } }
    requiresStrictStatusChecks requiresConversationResolution requiredApprovingReviewCount } }
  reviewThreads(first: 100) { totalCount nodes { isResolved isOutdated } }
  reviews(last: 1, author: "copilot-pull-request-reviewer[bot]") { nodes { author { login } state submittedAt body commit { oid } } }
  comments(last: 6) { nodes { author { login } body createdAt } }
  commits(last: 1) { nodes { commit { oid committedDate statusCheckRollup { state
    contexts(first: 100) { totalCount nodes { __typename
      ... on CheckRun { name status conclusion startedAt completedAt databaseId detailsUrl
        checkSuite { app { databaseId slug } workflowRun { databaseId event workflow { name } } }
        annotations(first: 3) { nodes { message } } }
      ... on StatusContext { context state description targetUrl createdAt creator { __typename login } } } } } } } }
"""
PR_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {"
    " repository(owner: $owner, name: $name) { pullRequest(number: $number) {" + PR_FIELDS + "} } }"
)
SEARCH_QUERY = (
    "query($q: String!, $first: Int!, $after: String) {"
    " search(query: $q, type: ISSUE, first: $first, after: $after) {"
    " pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { id } } } }"
)
DETAIL_BATCH = 10  # the full fragment for more PRs per query also returns HTTP 502
NODE_ID_RE = re.compile(r"^[A-Za-z0-9_=-]+$")
RELATED_QUERY = (
    "query($q: String!, $first: Int!, $after: String) {"
    " search(query: $q, type: ISSUE, first: $first, after: $after) {"
    " pageInfo { hasNextPage endCursor }"
    " nodes { ... on PullRequest { number title headRefName createdAt author { login }"
    " autoMergeRequest { enabledAt } labels(first: 20) { nodes { name } } } } } }"
)


class Refusal(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Refusal(message)


# ---------------------------------------------------------------------------
# Collection (read-only gh calls)
# ---------------------------------------------------------------------------


class GitHub:
    """Minimal read-only gh wrapper: GraphQL queries and REST GETs only."""

    def run(self, args):
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = subprocess.run(
                ["gh", "api", "--hostname", HOST, *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120, check=False, **kwargs,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Refusal(f"gh unavailable or timed out: {exc}") from exc
        require(result.returncode == 0, f"gh failed: {result.stderr.strip()[:300]}")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise Refusal("gh returned invalid JSON") from exc

    def graphql(self, query, **variables):
        args = ["graphql", "-f", f"query={query}"]
        for key, value in variables.items():
            if value is None:
                continue
            flag = "-F" if isinstance(value, int) else "-f"
            args += [flag, f"{key}={value}"]
        data = self.run(args)
        require(isinstance(data, dict) and isinstance(data.get("data"), dict),
                f"GraphQL error: {str((data or {}).get('errors'))[:300]}")
        return data["data"]

    def get(self, path):
        return self.run(["--method", "GET", path])

    def search(self, query, fields_query, limit_pages=MAX_PAGES):
        nodes, after = [], None
        for _ in range(limit_pages):
            data = self.graphql(fields_query, q=query, first=PAGE_SIZE, after=after)["search"]
            nodes.extend(n for n in data.get("nodes") or [] if n)
            page = data.get("pageInfo") or {}
            if not page.get("hasNextPage"):
                return nodes, True
            after = page.get("endCursor")
        return nodes, False

    def details(self, ids):
        """Full PR evidence for node IDs, in small aliased batches."""
        out = []
        for start in range(0, len(ids), DETAIL_BATCH):
            batch = ids[start:start + DETAIL_BATCH]
            require(all(NODE_ID_RE.match(i) for i in batch), "unexpected node ID")
            parts = [f'p{n}: node(id: "{node_id}") {{ ... on PullRequest {{{PR_FIELDS}}} }}'
                     for n, node_id in enumerate(batch)]
            data = self.graphql("query { " + " ".join(parts) + " }")
            out.extend(data[f"p{n}"] for n in range(len(batch)) if data.get(f"p{n}"))
        return out


def branch_rules(gh, repo, base):
    """Every active rule for the branch; the endpoint pages (30 by default)."""
    rules, page = [], 1
    while True:
        batch = gh.get(f"repos/{repo}/rules/branches/{quote(base, safe='')}?per_page=100&page={page}")
        require(isinstance(batch, list), "branch rules response is not a list")
        rules.extend(batch)
        if len(batch) < 100:
            return rules
        require(page < 20, "more than 2000 branch rules")
        page += 1


def resolve_status_apps(gh, nodes, errors):
    """App IDs of the bots that created commit statuses, so app-pinned requirements can match them."""
    logins = set()
    for node in nodes:
        commit = (nodes_of(node.get("commits")) or [{}])[0].get("commit") or {}
        for ctx in nodes_of(((commit.get("statusCheckRollup") or {}).get("contexts"))):
            creator = ctx.get("creator") or {}
            if ctx.get("__typename") == "StatusContext" and creator.get("__typename") == "Bot" and creator.get("login"):
                logins.add(creator["login"])
    apps = {}
    for login in sorted(logins):
        try:
            data = gh.get(f"apps/{quote(bare_login(login), safe='')}")
            apps[login] = data.get("id") if isinstance(data, dict) else None
        except Refusal as exc:
            apps[login] = None
            errors.append({"scope": f"apps/{login}", "error": str(exc)})
    return apps


def search_authors(renovate_logins):
    """GitHub search qualifiers for the configured Renovate identities (apps search as app/<slug>)."""
    authors = []
    for login in renovate_logins:
        name = bare_login(login)
        explicit_app = login.lower().startswith("app/") or login.lower().endswith("[bot]")
        qualifier = f"app/{name}" if explicit_app or name == "renovate" else name
        if qualifier not in authors:
            authors.append(qualifier)
    return authors


def collect(gh, pr_refs, repos, owners, renovate_only, renovate_logins=DEFAULT_RENOVATE_LOGINS):
    """Return an evidence bundle: raw GitHub responses, ready for offline classification."""
    nodes, errors = [], []
    for owner, name, number in pr_refs:
        try:
            data = gh.graphql(PR_QUERY, owner=owner, name=name, number=number)
            node = (data.get("repository") or {}).get("pullRequest")
            require(node, f"{owner}/{name}#{number} not found")
            nodes.append(node)
        except Refusal as exc:
            errors.append({"scope": f"{owner}/{name}#{number}", "error": str(exc)})
    authors = [f" author:{a}" for a in search_authors(renovate_logins)] if renovate_only else [""]
    scopes = [f"repo:{repo}" for repo in repos] + [f"user:{owner}" for owner in owners]
    seen = set()
    for scope in scopes:
        for author in authors:
            try:
                found, ok = gh.search(f"{scope} is:pr is:open archived:false{author}", SEARCH_QUERY)
                ids = [n["id"] for n in found if n.get("id") and n["id"] not in seen]
                seen.update(ids)
                nodes.extend(gh.details(ids))
                if not ok:
                    errors.append({"scope": scope + author, "error": f"stopped after {MAX_PAGES} pages"})
            except Refusal as exc:
                errors.append({"scope": scope + author, "error": str(exc)})
    # One PR named twice (--pr plus a search, or a repeated --pr) is classified once.
    unique = {}
    for node in nodes:
        key = ((node.get("repository") or {}).get("nameWithOwner", "").lower(), node.get("number"))
        unique.setdefault(key, node)
    nodes = list(unique.values())
    status_apps = resolve_status_apps(gh, nodes, errors)
    rules_cache, related_cache, items = {}, {}, []
    for node in nodes:
        repo = (node.get("repository") or {}).get("nameWithOwner", "")
        base = node.get("baseRefName") or ""
        if (repo, base) not in rules_cache:
            try:
                rules_cache[(repo, base)] = (branch_rules(gh, repo, base), None)
            except Refusal as exc:
                # Private repos on GitHub Free can't have rulesets: that is "no rules", not "unreadable".
                if "Upgrade to GitHub Pro" in str(exc):
                    rules_cache[(repo, base)] = ([], "rulesets unavailable on this plan")
                else:
                    rules_cache[(repo, base)] = (None, str(exc))
                    errors.append({"scope": f"{repo} rules/branches/{base}", "error": str(exc)})
        if repo not in related_cache:
            try:
                related, ok = gh.search(f"repo:{repo} is:pr is:open", RELATED_QUERY, limit_pages=5)
                related_cache[repo] = (related, None if ok else "related PR list truncated")
            except Refusal as exc:
                related_cache[repo] = (None, str(exc))
            if related_cache[repo][1]:
                errors.append({"scope": f"{repo} open PRs", "error": related_cache[repo][1]})
        rules, rules_error = rules_cache[(repo, base)]
        related, related_error = related_cache[repo]
        items.append({"pr": node, "rules": rules, "rules_error": rules_error,
                      "related": related, "related_error": related_error, "status_apps": status_apps})
    return {"schema": SCHEMA, "complete": not errors, "errors": errors, "items": items}


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------


def nodes_of(value):
    return [n for n in ((value or {}).get("nodes") or []) if n]


def login_of(value):
    return ((value or {}).get("login") or "").strip()


def bare_login(login):
    """`renovate[bot]`, `app/renovate` and `renovate` name the same actor."""
    name = (login or "").lower()
    name = name[len("app/"):] if name.startswith("app/") else name
    return name[:-len("[bot]")] if name.endswith("[bot]") else name


def is_renovate(login, renovate_logins):
    return bare_login(login) in {bare_login(item) for item in renovate_logins}


def check_state(node):
    if node.get("__typename") == "StatusContext":
        return (node.get("state") or "PENDING").upper()
    if (node.get("status") or "").upper() != "COMPLETED":
        return "PENDING"
    return (node.get("conclusion") or "PENDING").upper()


def run_order(run):
    """Sort key for "newest": a queued run has no start time yet, so it is newer than any started one."""
    return run["time"] or "\uffff"


# GitHub doesn't count workflow_dispatch jobs toward required status checks.
INELIGIBLE_EVENTS = {"workflow_dispatch"}


def normalise_checks(rollup, status_apps=None):
    """Every run on the head, plus the latest run per name and app (what required checks evaluate)."""
    runs = []
    contexts = (rollup or {}).get("contexts") or {}
    for node in nodes_of(contexts):
        status = node.get("__typename") == "StatusContext"
        suite = node.get("checkSuite") or {}
        run = suite.get("workflowRun") or {}
        runs.append({
            "name": (node.get("context") if status else node.get("name")) or "",
            "kind": "status" if status else "check",
            "app": (status_apps or {}).get(((node.get("creator") or {}).get("login"))) if status
            else (suite.get("app") or {}).get("databaseId"),
            "event": run.get("event"),
            "state": check_state(node),
            "time": (node.get("createdAt") if status else (node.get("startedAt") or node.get("completedAt"))) or "",
            "run_id": run.get("databaseId"),
            "workflow": (run.get("workflow") or {}).get("name"),
            "url": node.get("targetUrl") if status else node.get("detailsUrl"),
            "annotations": [a.get("message") or "" for a in nodes_of(node.get("annotations"))],
        })
    latest = {}  # (name, app, kind) -> newest run; a check run and a commit status are separate sources
    for run in runs:
        if run.get("event") in INELIGIBLE_EVENTS:
            continue
        key = (run["name"], run["app"], run["kind"])
        if key not in latest or run_order(run) >= run_order(latest[key]):
            latest[key] = run
    partial = isinstance(contexts.get("totalCount"), int) and contexts["totalCount"] > len(runs)
    return runs, latest, partial


def normalise_rules(rules, classic):
    """Merge REST rules/branches/<base> (all active rulesets) with classic branch protection."""
    out = {"readable": rules is not None, "required": [], "required_apps": {}, "strict": False,
           "thread_resolution": False, "approvals": 0, "code_owners": False, "allowed_methods": None,
           "copilot_review_rule": False, "sources": []}
    for rule in rules or []:
        kind, params = rule.get("type"), rule.get("parameters") or {}
        source = f"{rule.get('ruleset_source', '?')} ruleset {rule.get('ruleset_id', '?')}"
        if kind == "required_status_checks":
            for check in params.get("required_status_checks") or []:
                context = check.get("context")
                if context:
                    if context not in out["required"]:
                        out["required"].append(context)
                    # Every ruleset's requirement counts: one may pin an app that another leaves open.
                    apps = out["required_apps"].setdefault(context, [])
                    if check.get("integration_id") not in apps:
                        apps.append(check.get("integration_id"))
            out["strict"] = out["strict"] or bool(params.get("strict_required_status_checks_policy"))
            out["sources"].append(f"required_status_checks ({source})")
        elif kind == "pull_request":
            out["thread_resolution"] = out["thread_resolution"] or bool(params.get("required_review_thread_resolution"))
            out["approvals"] = max(out["approvals"], int(params.get("required_approving_review_count") or 0))
            out["code_owners"] = out["code_owners"] or bool(params.get("require_code_owner_review"))
            methods = {m.upper() for m in params.get("allowed_merge_methods") or []}
            if methods:
                out["allowed_methods"] = methods if out["allowed_methods"] is None else out["allowed_methods"] & methods
            out["sources"].append(f"pull_request ({source})")
        elif kind == "copilot_code_review":
            out["copilot_review_rule"] = True
    if classic:
        # A failed rulesets read stays unreadable: both kinds of protection can apply to one branch.
        out["sources"].append("classic branch protection")
        if classic.get("requiresStatusChecks"):
            checks = classic.get("requiredStatusChecks")
            if checks is None:
                checks = [{"context": c} for c in classic.get("requiredStatusCheckContexts") or []]
            for check in checks:
                context, app = check.get("context"), (check.get("app") or {}).get("databaseId")
                if not context:
                    continue
                if context not in out["required"]:
                    out["required"].append(context)
                apps = out["required_apps"].setdefault(context, [])
                if app not in apps:
                    apps.append(app)
            out["strict"] = out["strict"] or bool(classic.get("requiresStrictStatusChecks"))
        out["thread_resolution"] = out["thread_resolution"] or bool(classic.get("requiresConversationResolution"))
        out["approvals"] = max(out["approvals"], int(classic.get("requiredApprovingReviewCount") or 0))
    if out["allowed_methods"] is not None:
        out["allowed_methods"] = sorted(out["allowed_methods"])
    return out


def copilot_review(reviews, head_oid):
    found = None
    for review in nodes_of(reviews):
        if "copilot" in login_of(review.get("author")).lower():
            found = review
    if not found:
        return None
    lines = [line.strip() for line in (found.get("body") or "").splitlines()
             if line.strip() and not line.strip().startswith("<!--")]
    heading = next((line.lstrip("#").strip() for line in lines if line.startswith("#")), lines[0] if lines else "")
    heading = heading[:120]
    commit = (found.get("commit") or {}).get("oid")
    return {"heading": heading, "state": found.get("state"), "submitted_at": found.get("submittedAt"),
            "commit": commit, "on_head": bool(commit) and commit == head_oid}


def update_rows(body):
    """Count data rows in Renovate's own updates table (the first table after its intro line), not
    tables quoted from release notes further down."""
    lines = body.splitlines()
    start = next((i for i, line in enumerate(lines) if "following updates" in line), 0)
    i = start
    while i < len(lines) and not lines[i].lstrip().startswith("|"):
        i += 1
    table = []
    while i < len(lines) and lines[i].lstrip().startswith("|"):
        table.append(lines[i].strip())
        i += 1
    return sum(1 for line in table[1:] if not SEPARATOR_RE.match(line))


def is_major(title, labels):
    return "type/major" in labels or bool(MAJOR_TITLE_RE.search(title or "")) or bool(MAJOR_WORD_RE.search(title or ""))


def normalise(item, renovate_logins=DEFAULT_RENOVATE_LOGINS):
    pr = item.get("pr") or {}
    repo = pr.get("repository") or {}
    labels = sorted(n.get("name") or "" for n in nodes_of(pr.get("labels")))
    head = pr.get("headRefOid")
    commit = (nodes_of(pr.get("commits")) or [{}])[0].get("commit") or {}
    rollup = commit.get("statusCheckRollup")
    runs, latest, partial = normalise_checks(rollup, item.get("status_apps"))
    threads = nodes_of(pr.get("reviewThreads"))
    body = pr.get("body") or ""
    title = pr.get("title") or ""
    marker = MARKER_RE.search(body)
    marker_text = marker.group(1).strip() if marker else ""
    automerge_marker = ("enabled" if marker_text.lower().startswith("enabled")
                        else "disabled" if marker_text.lower().startswith("disabled") else "unknown")
    rows = update_rows(body)
    head_ref = pr.get("headRefName") or ""
    renovate_comments = [n.get("body") or "" for n in nodes_of(pr.get("comments"))
                         if is_renovate(login_of(n.get("author")), renovate_logins)]
    author = login_of(pr.get("author"))
    methods = [name for name, key in (("MERGE", "mergeCommitAllowed"), ("SQUASH", "squashMergeAllowed"),
                                      ("REBASE", "rebaseMergeAllowed")) if repo.get(key)]
    related = []
    for node in item.get("related") or []:
        if not node or node.get("number") == pr.get("number"):
            continue
        rel_labels = [n.get("name") or "" for n in nodes_of(node.get("labels"))]
        related.append({
            "number": node.get("number"), "title": node.get("title") or "", "created_at": node.get("createdAt"),
            "armed": bool(node.get("autoMergeRequest")),
            "config_sync": "config-sync" in rel_labels or bool(CONFIG_SYNC_TITLE_RE.search(node.get("title") or "")),
            "renovate_major": is_renovate(login_of(node.get("author")), renovate_logins)
            and is_major(node.get("title"), rel_labels),
        })
    return {
        "ref": f"{repo.get('nameWithOwner', '?')}#{pr.get('number', '?')}",
        "url": pr.get("url"), "title": title, "state": pr.get("state"),
        "draft": bool(pr.get("isDraft")), "author": author,
        "head_ref": head_ref, "head_oid": head, "head_date": commit.get("committedDate"),
        "base_ref": pr.get("baseRefName"),
        "merge_state": pr.get("mergeStateStatus"), "review_decision": pr.get("reviewDecision"),
        "auto_merge": pr.get("autoMergeRequest"), "in_merge_queue": bool(pr.get("isInMergeQueue")),
        "merge_queue": {"state": (pr.get("mergeQueueEntry") or {}).get("state"),
                        "position": (pr.get("mergeQueueEntry") or {}).get("position")},
        "labels": labels,
        "repo": {"private": bool(repo.get("isPrivate")), "archived": bool(repo.get("isArchived")),
                 "auto_merge_allowed": repo.get("autoMergeAllowed"),
                 "merge_methods": methods},
        "rules": normalise_rules(item.get("rules"), (pr.get("baseRef") or {}).get("branchProtectionRule")),
        "rules_error": item.get("rules_error"),
        "checks": {"rollup": (rollup or {}).get("state"), "runs": runs, "latest": latest, "partial": partial,
                   "head_matches": (commit.get("oid") == head) if commit.get("oid") else None},
        "threads": {"unresolved": sum(1 for t in threads if not t.get("isResolved")),
                    "total": (pr.get("reviewThreads") or {}).get("totalCount", len(threads)),
                    "partial": ((pr.get("reviewThreads") or {}).get("totalCount") or 0) > len(threads)},
        "copilot_review": copilot_review(pr.get("reviews"), head),
        "renovate": {
            "is_renovate": is_renovate(author, renovate_logins),
            "automerge_marker": automerge_marker, "marker_text": marker_text,
            "group": rows > 1 or head_ref.startswith("renovate/all-"),
            "group_name": head_ref.split("/", 1)[1] if head_ref.startswith("renovate/") else None,
            "updates": rows, "major": is_major(title, labels),
            "bumps_central": bool(CENTRAL_REPO_RE.search(body)),
            "tool_manager": bool(TOOL_MANAGER_RE.search(title)) or "jdx/mise" in body or "aquaproj/aqua" in body,
            "title_claims_automerge": bool(TITLE_AUTOMERGE_RE.search(title)),
            "label_claims_automerge": "merge: auto" in labels,
            "artifact_problem": "\n".join(c for c in renovate_comments if "Artifact update problem" in c),
            "branch_automerge_failure": any("Branch automerge failure" in c for c in renovate_comments),
        },
        "related": related, "related_error": item.get("related_error"),
    }


# ---------------------------------------------------------------------------
# Mend (Renovate) job log support
# ---------------------------------------------------------------------------


def parse_mend_log(text):
    """Accept the developer portal's /jobs/<id> JSON (a `logs` NDJSON string) or raw NDJSON."""
    stripped = text.strip()
    try:
        whole = json.loads(stripped)
        if isinstance(whole, dict) and isinstance(whole.get("logs"), str):
            stripped = whole["logs"]
        elif isinstance(whole, dict):
            return [whole]
    except json.JSONDecodeError:
        pass
    records = []
    for line in stripped.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def mend_signals(records, head_ref):
    """Map decisive Renovate log lines to learnings IDs, for one branch plus repo-level warnings."""
    signals = []
    for record in records:
        msg = str(record.get("msg") or "")
        blob = json.dumps(record, ensure_ascii=False)
        mine = (record.get("branch") or record.get("branchName")) == head_ref
        if mine and "PR is not configured for automerge" in msg:
            signals.append(("F1", msg))
        elif mine and "GitHub-native automerge: not enabled in repo settings" in msg:
            signals.append(("F3", msg))
        elif mine and "GitHub-native automerge: fail" in msg:
            errors = record.get("errors") if isinstance(record.get("errors"), list) else []
            detail = "; ".join(str(e.get("message")) for e in errors if isinstance(e, dict)) or msg
            signals.append(("F2" if "required protected branch rules" in detail else "AUTOMERGE_FAIL", detail))
        elif mine and "GitHub-native automerge: success" in msg:
            signals.append(("ARMED", msg))
        elif mine and "off schedule" in msg.lower() and "automerge" in msg.lower():
            signals.append(("SCHEDULE", msg))
        elif mine and "has been modified" in msg and "automerge" in msg.lower():
            signals.append(("MODIFIED", msg))
        elif mine and "branch automerge" in msg.lower() and "repository rule violations" in blob:
            signals.append(("F7", msg))
        elif "Could not determine new digest" in msg and "suggestedValue" in blob:
            signals.append(("F4", f"{record.get('packageName', '?')}: newValue {record.get('newValue')}, "
                                  f"suggestedValue {record.get('suggestedValue')}"))
        elif mine and "EALLOWREMOTE" in blob:
            signals.append(("F6", "npm EALLOWREMOTE in an artifact update"))
        elif mine and "trustworthy local deployment baseline" in blob:
            signals.append(("F5", "APM refused deployed files: no trustworthy local deployment baseline"))
        elif "releaseTimestamp" in msg:
            signals.append(("F9", msg))
    return signals


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def finding(rule, verdict, summary, evidence, fix_owner, fix):
    return {"id": rule, "verdict": verdict, "summary": summary, "evidence": [e for e in evidence if e],
            "fix_owner": fix_owner, "fix": fix}


def strip_version(name):
    return VERSION_RE.sub("<v>", name or "")


def run_label(run):
    return f"`{run['name']}` = {run['state']}" + (f" (run {run['run_id']})" if run.get("run_id") else "")


def newest(runs):
    return max(runs, key=run_order)


def find_run(latest, name, app=None):
    """The result that decides one requirement on this name.

    Unpinned: GitHub wants every source reporting the name to pass (a check run and a commit status
    can share it), so the worst of the latest result per source decides. Pinned to an app
    (integration_id): that app's run decides; only when it hasn't reported does a result without an
    app (a commit status) count, and it's flagged, because its source can't be verified."""
    matches = [run for (run_name, *_), run in latest.items() if run_name == name]
    if app is None:
        return worst(matches) if matches else None
    pinned = [r for r in matches if r["app"] == app]
    if pinned:
        return newest(pinned)
    unknown = [r for r in matches if r["app"] is None and r["kind"] == "check"]
    return dict(newest(unknown), unverified_source=True) if unknown else None


def required_runs(facts, context):
    """One entry per requirement on this context (unpinned or pinned to an app); None where nothing reported."""
    apps = facts["rules"]["required_apps"].get(context) or [None]
    return [find_run(facts["checks"]["latest"], context, app) for app in apps]


def required_run(facts, context):
    """The run that decides this required context: missing if any requirement is unmet, else the worst."""
    runs = required_runs(facts, context)
    if not all(runs):
        return None
    return worst(runs)


def worst(runs):
    """Failures and cancellations outrank pending, which outranks passing results."""
    return max(runs, key=lambda r: {"SUCCESS": 0, "NEUTRAL": 0, "SKIPPED": 1}.get(
        r["state"], 2 if r["state"] in PENDING_STATES else 3))


def reported_required(facts):
    """Per required context, the worst run that did report (a failure counts even if another pin is missing)."""
    out = []
    for context in facts["rules"]["required"]:
        runs = [r for r in required_runs(facts, context) if r]
        if runs:
            out.append(worst(runs))
    return out


def ci_evidence(facts):
    """F16: real CI is a workflow check run that actually ran (not skipped, not stopped by billing), or
    every required check reported with at least one that isn't Renovate's own status
    (renovate/stability-days, merge-confidence, artifacts)."""
    runs = facts["checks"]["runs"]
    if any(r["kind"] == "check" and r["run_id"] and r["state"] != "SKIPPED"
           and not any(BILLING_RE.search(a) for a in r["annotations"]) for r in runs):
        return True
    required = facts["rules"]["required"]
    return (bool(required) and all(required_run(facts, c) for c in required)
            and any(not c.startswith("renovate/") for c in required))


def classify(facts, mend=None):
    mend = mend or []
    codes = {code for code, _ in mend}
    mend_text = dict(mend)
    ren, rules, checks = facts["renovate"], facts["rules"], facts["checks"]
    latest, armed, required = checks["latest"], facts["auto_merge"], rules["required"]
    private = facts["repo"]["private"]
    by_hand = "The owner reviews locally and merges by hand (the agent never merges private-repo PRs)." \
        if private else "Review and merge by hand (renovate-triage-and-merge)."
    # Only the body marker or a decisive Mend log line establishes Renovate's automerge; unknown stays unknown.
    renovate_disabled = ren["is_renovate"] and (ren["automerge_marker"] == "disabled" or "F1" in codes)
    # "Disabled because a matching PR was automerged previously" is Renovate's safeguard, not a config rule.
    previously_merged = renovate_disabled and "previously" in ren["marker_text"].lower()
    queued = facts["in_merge_queue"]
    handled = bool(armed) or queued
    renovate_enabled = ren["is_renovate"] and not renovate_disabled and (
        ren["automerge_marker"] == "enabled" or bool(codes & {"ARMED", "F2", "F3", "AUTOMERGE_FAIL", "SCHEDULE", "MODIFIED"}))
    blocking = []
    add = blocking.append

    # 0. Out of scope or not ready; evidence too large to judge.
    if facts["state"] != "OPEN":
        add(finding("NOT_OPEN", NOT_OPEN, f"PR is {facts['state']}.", [], "none", "Nothing to do."))
    rules_unreadable = not rules["readable"]
    if checks["partial"] or facts["threads"]["partial"] or checks["head_matches"] is False or rules_unreadable \
            or facts["related_error"]:
        add(finding("PARTIAL", HUMAN, "Evidence incomplete: more than 100 check contexts or review threads, or "
                                      "the checks read aren't on the PR head, so this verdict can't be trusted.",
                    [f"check contexts partial = {checks['partial']}", f"threads partial = {facts['threads']['partial']}",
                     "checks read from another commit than the head" if checks["head_matches"] is False else None,
                     f"branch rules unreadable: {facts['rules_error']}" if rules_unreadable else None,
                     f"open PRs unreadable: {facts['related_error']}" if facts["related_error"] else None],
                    "owner", "Inspect the PR's checks and threads directly."))
    if facts["repo"]["archived"]:
        add(finding("ARCHIVED", BLOCKED, "The repository is archived (read-only): nothing can merge this PR.",
                    ["isArchived = true"], "owner", "Unarchive the repository first, or close the PR."))
    if facts["draft"]:
        add(finding("DRAFT", BLOCKED, "PR is a draft; GitHub never merges drafts.", ["isDraft = true"],
                    "author", "Mark it ready for review when it is."))

    # 0b. Manual by policy: not auto-merge eligible, nothing to fix (majors, single-update manual rules,
    # Renovate's onboarding PR). F1 is only a non-major group that a manual rule switched off. A live
    # GitHub auto-merge request overrides both: GitHub merges once the required checks pass.
    disabled_evidence = [f"PR body: Automerge: {ren['marker_text']}" if ren["marker_text"] else None,
                         f"Mend log: {mend_text['F1']}" if "F1" in codes else None]
    if previously_merged and not handled:
        add(finding("PREV_MERGED", HUMAN, "Renovate's safeguard: automerge is off because a matching PR was "
                                          "automerged before (not a config rule).",
                    disabled_evidence, "owner", "Review and merge by hand; nothing to change in the config."))
    elif ren["is_renovate"] and not handled and ONBOARDING_TITLE_RE.search(facts["title"]):
        add(finding("POLICY", POLICY, "Renovate onboarding PR: it never merges itself.",
                    [f"title: {facts['title']}"], "owner", "Merge it to onboard the repo, or close it."))
    elif renovate_disabled and not handled and (ren["major"] or not ren["group"]):
        kind = "major update" if ren["major"] else "update with a manual-only rule"
        add(finding("POLICY", POLICY, f"Manual by policy: {kind}; automerge is off on purpose.",
                    disabled_evidence + [f"labels: {', '.join(facts['labels'])}" if facts["labels"] else None],
                    "owner", by_hand))

    # 1. F16 / F8: no CI ran (only Renovate's own statuses, or billing stopped the workflows).
    # Only the latest run per check counts: a billing failure that was rerun successfully is history.
    # With auto-merge armed and required checks set, GitHub only waits for those, so only they can block.
    pool = reported_required(facts) if handled else list(latest.values())
    billing = [r for r in pool if any(BILLING_RE.search(a) for a in r["annotations"])]
    review = facts["copilot_review"]
    billing_evidence = [run_label(r) + ": " + next(a for a in r["annotations"] if BILLING_RE.search(a))
                        for r in billing[:3]]
    if review and review["on_head"] and BILLING_RE.search(review["heading"]) and not handled:
        billing_evidence.append(f"Copilot review: {review['heading']}")
    billing_fix = ("Owner decision (F8): wait for the monthly reset, merge by hand after a local review, or make "
                   "the repo public. Don't add ignoreTests.")
    # A queued PR is judged on its merge group's checks, not the head's (steps 1, 4 and 7 skip it).
    if facts["state"] == "OPEN" and not queued and not ci_evidence(facts):
        names = ", ".join(f"`{r['name']}`" for r in checks["runs"] if r not in billing) or "none"
        add(finding("F16", HUMAN, "No CI ran: the rollup holds no workflow check run that actually ran"
                                  + (" (only Renovate's own statuses)." if names != "none" else "."),
                    [f"statusCheckRollup = {checks['rollup']}; contexts: {names}",
                     f"head pushed {facts['head_date']}" if facts["head_date"] else None] + billing_evidence
                    + (["isPrivate = true (Actions minutes may be exhausted, F8)"] if private and not billing_evidence
                       else []),
                    "owner", billing_fix if billing_evidence else by_hand if private else
                    "Re-trigger CI (Renovate's rebase/retry checkbox). A head gets no run when it was pushed while "
                    "Actions created no runs at all, before the PR workflows existed, or when every workflow is "
                    "path-filtered (F14): check the repo's runs around the push time."))
    elif billing_evidence and not queued:
        add(finding("F8", HUMAN, "Some checks can't run: the account's Actions billing or spending limit stops them.",
                    billing_evidence, "owner", billing_fix))

    # 2. F1: a manual rule without `groupName: null` switched automerge off for a non-major group
    # (title/labels don't prove anything).
    if renovate_disabled and not handled and not previously_merged and ren["group"] and not ren["major"]:
        evidence = list(disabled_evidence)
        if ren["title_claims_automerge"] or ren["label_claims_automerge"]:
            evidence.append("title `[automerge]` / label `merge: auto` say otherwise: they come from the preset, "
                            "not the resolved config")
        add(finding("F1", HUMAN, f"Automerge is off for the whole group `{ren['group_name']}`, most likely a "
                                 "packageRule that sets `automerge: false` without `groupName: null`.", evidence,
                    "repo (renovate config) or central .github preset",
                    "First confirm the matching rule in the resolved config or the Mend log (the group may be "
                    "manual on purpose). If one member rule switched it off, add groupName: null to that rule "
                    "so its updates get their own PR. " + by_hand))
    elif not ren["is_renovate"] and not handled and facts["state"] == "OPEN":
        sync = "config-sync" in facts["labels"] or bool(CONFIG_SYNC_TITLE_RE.search(facts["title"]))
        add(finding("F11" if sync else "UNARMED", HUMAN,
                    "Config-sync PR without auto-merge: nothing merges it, and it can gate the Renovate group."
                    if sync else "Not a Renovate PR and nobody armed auto-merge.",
                    ["autoMergeRequest = null", f"author = {facts['author']}"],
                    "owner, then central .github (config-sync)" if sync else "owner",
                    "Merge it by hand; make config-sync arm GitHub auto-merge on its PRs (needs F2 required checks)."
                    if sync else "Merge it by hand or arm auto-merge."))

    # 3. Conflicts.
    if facts["merge_state"] == "DIRTY":
        add(finding("CONFLICT", BLOCKED, "The branch has merge conflicts.", ["mergeStateStatus = DIRTY"],
                    "Renovate (next run)" if ren["is_renovate"] else "author",
                    "Renovate rebases on its next run (tick the rebase checkbox if someone edited the branch)."
                    if ren["is_renovate"] else "Rebase or merge the base branch."))

    if armed and not queued and facts["merge_state"] == "UNKNOWN":
        add(finding("STATE_UNKNOWN", HUMAN, "Auto-merge is armed, but GitHub hasn't computed the merge state yet "
                                            "(UNKNOWN), so a conflict can't be ruled out.",
                    ["mergeStateStatus = UNKNOWN"], "owner", "Run the check again in a minute."))

    # 4. F10 / F14: a required check that never reports on the head.
    # Only the latest eligible result per source counts: a superseded run still in progress isn't activity.
    pending_any = any(r["state"] in PENDING_STATES for r in latest.values())
    names = sorted({name for name, *_ in latest})
    for context in [] if queued else required:
        if required_run(facts, context):
            continue
        twin = next((n for n in names if n not in required and strip_version(n) == strip_version(context)), None)
        if twin:
            add(finding("F10", BLOCKED, f"Required check `{context}` never arrives: its name holds a version and "
                                        f"the head reports `{twin}`.",
                        [f"required: `{context}` ({'; '.join(rules['sources'][:1])})", f"head reports: `{twin}`",
                         f"auto-merge armed since {armed.get('enabledAt')}" if armed else None],
                        "repo + repo-steward ruleset",
                        "Give matrix jobs stable names (e.g. `(minimum)` / `(current)`) and require those; never "
                        "put a version in a required check's name."))
        elif not pending_any:
            versioned = bool(VERSION_RE.search(context))
            add(finding("F10" if versioned else "F14", BLOCKED,
                        f"Required check `{context}` never reports on this head"
                        + (" (versioned name)." if versioned else " (path filter, renamed or removed job)."),
                        [f"required: `{context}`", "every reported check is complete and none has that name"],
                        "repo (+ repo-steward ruleset if renamed)",
                        "Rename the job to a stable name and require that." if versioned else
                        "Start the workflow on every PR and do the path check inside the job (exit early with "
                        "success), or fix the required name."))

    # 5. Strict: behind the base branch.
    if facts["merge_state"] == "BEHIND":
        add(finding("BEHIND", BLOCKED, "Branch is behind the base and the rule requires it up to date (strict).",
                    ["mergeStateStatus = BEHIND", f"strict = {rules['strict']}"],
                    "Renovate (next run)" if ren["is_renovate"] else "author",
                    "Renovate rebases it on its next run (rebaseWhen behind-base-branch); each main push restarts "
                    "the wait." if ren["is_renovate"] else "Update the branch."))

    # 6. The pull_request rule: threads, approvals, merge method.
    if rules["thread_resolution"] and facts["threads"]["unresolved"]:
        add(finding("THREADS", BLOCKED, f"{facts['threads']['unresolved']} unresolved review thread(s); the rule "
                                        "requires resolution.",
                    ["required_review_thread_resolution = true", f"unresolved = {facts['threads']['unresolved']}"],
                    "author / owner", "Address and resolve the threads (often Copilot review comments)."))
    if (rules["approvals"] and facts["review_decision"] != "APPROVED") or \
            facts["review_decision"] in ("REVIEW_REQUIRED", "CHANGES_REQUESTED"):
        add(finding("APPROVAL", HUMAN, f"Review required ({facts['review_decision']}).",
                    [f"required_approving_review_count = {rules['approvals']}",
                     f"reviewDecision = {facts['review_decision']}"],
                    "owner", "A human approves (a Copilot review doesn't count)."))
    if armed and rules["allowed_methods"] is not None and armed.get("mergeMethod") not in rules["allowed_methods"]:
        add(finding("METHOD", BLOCKED, f"Auto-merge uses {armed.get('mergeMethod')}, which the ruleset forbids.",
                    [f"allowed_merge_methods = {rules['allowed_methods']}"], "repo (renovate config)",
                    "Align `automergeStrategy` with the ruleset's allowed merge methods."))

    # 7. Check results. GitHub auto-merge waits only for required checks (F14); without it, every check
    # counts, and a cancelled run keeps the rollup red even when a later run of the same check passed (F13).
    # The merge queue runs the required checks on its merge group's temporary commit, not on the PR head.
    if queued:
        relevant, scope, cancelled = [], "", []
    elif armed:
        relevant, scope = reported_required(facts), "required "
        cancelled = [r for r in relevant if r["state"] == "CANCELLED"]
    else:
        relevant, scope = list(latest.values()), ""
        cancelled = [r for r in checks["runs"] if r["state"] == "CANCELLED"]
    if cancelled:
        add(finding("F13", BLOCKED, f"A cancelled {scope}check on the head counts as a failure.",
                    [run_label(r) for r in cancelled[:5]] + [f"statusCheckRollup = {checks['rollup']}"],
                    "repo (rerun now; concurrency later)",
                    "Re-run it (`gh run rerun <id>`). Longer term: don't let `cancel-in-progress` leave the head "
                    "without a completed run."))
    failing = [r for r in relevant if r["state"] in FAIL_STATES]
    if failing:
        add(failing_finding(facts, failing, scope, codes, mend_text))
    pending = [r for r in relevant if r["state"] in PENDING_STATES]
    missing = [] if queued else [c for c in required if not required_run(facts, c)]
    if armed and (pending or (missing and pending_any)):
        add(finding("PENDING", WILL, f"Auto-merge is armed; waiting for {len(pending)} {scope}check(s).",
                    [run_label(r) for r in pending[:5]]
                    + [f"not reported yet: `{c}`" + (" (versioned name: F10 if the head reports another version)"
                                                     if VERSION_RE.search(c) else "") for c in missing[:5]],
                    "none (wait)", "Nothing; it merges when they pass."))

    # 8. GitHub can't arm auto-merge: F3 (settings) and F2 (no required checks).
    if renovate_enabled and not handled:
        if facts["repo"]["auto_merge_allowed"] is False or ("F3" in codes and facts["repo"]["auto_merge_allowed"] is None):
            add(finding("F3", BLOCKED, "\"Allow auto-merge\" is off in the repo settings.",
                        ["autoMergeAllowed = false" if facts["repo"]["auto_merge_allowed"] is False else None,
                         f"Mend log: {mend_text['F3']}" if "F3" in codes else None],
                        "owner", f"`gh repo edit {facts['ref'].split('#')[0]} --enable-auto-merge` (plus F2 if there "
                                 "are no required checks)."))
        # Required approving reviews also let GitHub arm auto-merge, without any required check.
        if rules["readable"] and not required and not rules["approvals"] or \
                ("F2" in codes and not rules["readable"]):
            add(finding("F2", BLOCKED, "No required status check on the base branch, so GitHub refuses auto-merge; "
                                       "only Renovate's fallback merge runs, and each main push rebases the branch "
                                       "and restarts the wait.",
                        [f"rules/branches/{facts['base_ref']}: no required_status_checks",
                         f"Mend log: {mend_text['F2']}" if "F2" in codes else None,
                         f"mergeStateStatus = {facts['merge_state']}, autoMergeRequest = null"],
                        "repo-steward ruleset",
                        "Add a default-branch ruleset with real required checks (steward-default-branch pattern): "
                        "the always-running tests or one aggregate job, never only a scanner (F14)."))

    # 9. Renovate says enabled, GitHub has no request, and nothing above explains it.
    if renovate_enabled and not handled and not blocking:
        if facts["merge_state"] == "CLEAN" and "SCHEDULE" in codes and not codes & {"AUTOMERGE_FAIL", "MODIFIED"}:
            add(finding("SCHEDULED", WILL, "Clean and green, but outside Renovate's automergeSchedule: it merges "
                                           "in the next schedule window, not on the next run.",
                        ["mergeStateStatus = CLEAN", f"Mend log: {mend_text['SCHEDULE']}"],
                        "Renovate (next schedule window)", "Nothing; check the automergeSchedule if that's too slow."))
        elif facts["merge_state"] == "CLEAN" and not codes & {"AUTOMERGE_FAIL", "MODIFIED"}:
            add(finding("FALLBACK", WILL, "Clean and green but not armed: Renovate merges it itself on its next run.",
                        ["mergeStateStatus = CLEAN", "autoMergeRequest = null",
                         f"PR body: Automerge: {ren['marker_text']}" if ren["marker_text"] else None],
                        "Renovate (next run)", "Nothing; if it's still open after a run, read the Mend log."))
        else:
            add(finding("UNARMED", HUMAN, "Renovate automerge is enabled but GitHub auto-merge isn't armed.",
                        [f"mergeStateStatus = {facts['merge_state']}", "autoMergeRequest = null",
                         f"Mend log: {mend_text['AUTOMERGE_FAIL']}" if "AUTOMERGE_FAIL" in codes else None,
                         f"Mend log: {mend_text['MODIFIED']} (someone else pushed to the branch)"
                         if "MODIFIED" in codes else None],
                        "owner", "Read the Mend job log for `GitHub-native automerge` on this branch."))

    if ren["is_renovate"] and not renovate_enabled and not renovate_disabled and not handled and not blocking:
        add(finding("UNKNOWN_MARKER", HUMAN, "Renovate PR without a readable Automerge marker and no auto-merge "
                                             "request: whether it merges itself can't be established.",
                    [f"PR body marker: {ren['marker_text'] or 'missing'}", "autoMergeRequest = null"],
                    "owner", "Read the Mend job log for this branch (`--mend-log`) or the resolved config."))

    entry = facts["merge_queue"]
    queue_evidence = ["isInMergeQueue = true",
                      f"mergeQueueEntry.state = {entry['state']}" if entry["state"] else None,
                      f"mergeQueueEntry.position = {entry['position']}" if entry["position"] is not None else None]
    if queued and entry["state"] == "UNMERGEABLE":
        add(finding("QUEUE_FAIL", BLOCKED, "The merge queue marked it unmergeable: its merge group failed the "
                                           "required checks or conflicts, so GitHub drops it from the queue.",
                    queue_evidence, "author / repo",
                    "Read the merge group's check runs (event merge_group), fix the cause, then queue it again."))
    if queued and not blocking:
        add(finding("QUEUED", WILL, "In the merge queue: GitHub merges it when the queue's checks pass.",
                    queue_evidence, "none", "Nothing."))

    # 10. Armed and nothing blocks.
    if armed and not queued and not blocking:
        if facts["merge_state"] in ("CLEAN", "UNSTABLE", "HAS_HOOKS"):
            add(finding("ARMED", WILL, "Auto-merge is armed and the required checks passed; GitHub merges it.",
                        [f"autoMergeRequest: {armed.get('mergeMethod')} since {armed.get('enabledAt')}",
                         f"mergeStateStatus = {facts['merge_state']}"], "none", "Nothing."))
        else:
            add(finding("F12", HUMAN, f"Auto-merge is armed but GitHub reports {facts['merge_state']} and no rule "
                                      "explains it.",
                        [f"mergeStateStatus = {facts['merge_state']}", f"rules: {'; '.join(rules['sources']) or 'none'}"],
                        "owner", "Check in order: required checks missing/renamed, strict, the pull_request rule, "
                                 "failing checks; then read the Mend log."))
    if not blocking:
        add(finding("UNKNOWN", HUMAN, "No rule matched; inspect by hand.",
                    [f"mergeStateStatus = {facts['merge_state']}"], "owner", "Inspect the PR."))

    result = {"pr": facts["ref"], "url": facts["url"], "title": facts["title"], "verdict": blocking[0]["verdict"],
              "root_cause": blocking[0], "also": blocking[1:], "notes": note_findings(facts, codes, mend_text),
              "facts": summary_facts(facts)}
    if private and facts["state"] == "OPEN":
        result["local_review"] = list(LOCAL_REVIEW) + ([COLD_INSTALL] if ren["tool_manager"] else []) + [
            "The owner merges; the agent never merges private-repo PRs."]
    return result


def failing_finding(facts, failing, scope, codes, mend_text):
    ren = facts["renovate"]
    evidence = [run_label(r) + (f": {r['annotations'][0][:160]}" if r["annotations"] else "") for r in failing[:5]]
    text = ren["artifact_problem"] + " " + " ".join(mend_text.get(c, "") for c in ("F5", "F6"))
    if any(r["name"] == "renovate/artifacts" for r in failing) or ren["artifact_problem"] or codes & {"F5", "F6"}:
        if "EALLOWREMOTE" in text:
            return finding("F6", BLOCKED, "npm lock-file update fails with EALLOWREMOTE (Renovate runs the latest npm).",
                           evidence + ["Renovate: Artifact update problem (EALLOWREMOTE)"],
                           "repo, then central .github preset",
                           "Pin the npm Renovate uses: `engines.npm: \"^11.0.0\"` or `constraints: { npm: \"<12\" }`.")
        if "apm.lock" in text or "trustworthy local deployment baseline" in text:
            return finding("F5", BLOCKED, "APM lockfile artifact update fails (Renovate runs the latest APM).",
                           evidence + ["Renovate: Artifact update problem (apm.lock.yaml)"],
                           "repo, then central .github preset",
                           "Regenerate apm.lock.yaml with the current APM and commit the deployed files; keep "
                           "`constraints.apm` in the shared preset in step with the apm-cli pin.")
        return finding("ARTIFACTS", BLOCKED, "Renovate's artifact update failed.", evidence, "repo",
                       "Read the Renovate artifact comment and the Mend log; pin the lock tool's version.")
    sync = [p for p in facts["related"] if p["config_sync"]]
    # Config-sync ships the central lint's config files, so it can only fix the central `lint / ...` jobs.
    lint = [r for r in failing if r["name"].startswith("lint / ")]
    if ren["is_renovate"] and ren["bumps_central"] and sync and lint:
        return finding("F11", BLOCKED, "The PR bumps the central .github workflows and the central lint fails, "
                                       "while the matching config-sync PR hasn't landed.",
                       [run_label(r) + (f": {r['annotations'][0][:160]}" if r["annotations"] else "") for r in lint[:5]]
                       + [f"open config-sync PR #{p['number']} since {p['created_at']}" for p in sync[:2]],
                       "owner (merge config-sync first)",
                       f"Merge config-sync #{sync[0]['number']}, then rerun this PR's checks.")
    setup = [r for r in failing if any(SETUP_FAIL_RE.search(a) for a in r["annotations"])]
    majors = [p for p in facts["related"] if p["renovate_major"]]
    if setup and ren["is_renovate"] and not ren["major"]:
        return finding("F15", BLOCKED, "A non-major update fails in a setup step (cold install); the fix may live "
                                       "in a pending major.",
                       evidence + [f"open major #{p['number']}: {p['title']}" for p in majors[:3]],
                       "owner (merge the major first)" if majors else "repo / upstream",
                       "A green run that restored a tool cache doesn't prove the cold install; merge the pending "
                       "major that fixes the setup step first." if majors else
                       "Find the setup fix upstream (often only in a new major).")
    return finding("CHECKS", BLOCKED, f"{len(failing)} {scope}check(s) fail on the head.", evidence, "repo",
                   "Fix the failure (read the job log), then let it rerun.")


def note_findings(facts, codes, mend_text):
    notes = []
    latest, required = facts["checks"]["latest"], facts["rules"]["required"]
    if facts["in_merge_queue"]:
        red = [r for r in latest.values() if r["state"] in FAIL_STATES | {"CANCELLED"}]
        if red:
            notes.append({"id": "QUEUE", "text": "Red checks on the PR head don't decide a queued PR; the queue runs "
                                                 "the required checks on its merge group: "
                                                 + ", ".join(run_label(r) for r in red[:4])})
    elif facts["auto_merge"]:
        red = [r for (n, *_), r in latest.items() if n not in required and r["state"] in FAIL_STATES | {"CANCELLED"}]
        if red:
            notes.append({"id": "F14", "text": "GitHub merges once the required checks pass, despite these red "
                                               "non-required checks: " + ", ".join(run_label(r) for r in red[:4])})
    if required and all(SCANNER_RE.search(c) for c in required):
        notes.append({"id": "F14", "text": "Required checks are lint/scanners only: fine without PR tests, "
                                           "otherwise require the tests too."})
    skipped = [c for c in required if (required_run(facts, c) or {}).get("state") == "SKIPPED"]
    if skipped:
        notes.append({"id": "F14", "text": "Required check(s) SKIPPED count as passed: " + ", ".join(skipped)
                      + (" (aggregate jobs need `if: always()`)" if any(AGGREGATE_RE.search(s) for s in skipped) else "")})
    if facts["renovate"]["branch_automerge_failure"] or "F7" in codes:
        notes.append({"id": "F7", "text": "Branch automerge was rejected by the rulesets; use `automergeType: \"pr\"`."})
    if "F4" in codes:
        notes.append({"id": "F4", "text": f"Mend log: digest lookup misses the `v` tag prefix ({mend_text['F4']}); "
                                          "fix the central customManagers capture."})
    if "F9" in codes:
        notes.append({"id": "F9", "text": "releaseTimestamp warnings are by design; ignore."})
    unverified = [c for c in required if any((r or {}).get("unverified_source") for r in required_runs(facts, c))]
    if unverified:
        notes.append({"id": "SOURCE", "text": "Required check(s) pinned to an app were met only by a commit status "
                                              "whose source can't be verified: " + ", ".join(unverified)})
    review = facts["copilot_review"]
    if facts["rules"]["copilot_review_rule"] and not (review and review["on_head"]):
        notes.append({"id": "COPILOT", "text": "Copilot review rule is on, but the latest Copilot review isn't on "
                                               "the head (it doesn't block merging)."})
    if facts["auto_merge"] and facts["renovate"]["automerge_marker"] == "disabled":
        notes.append({"id": "POLICY", "text": "Renovate config says manual, but someone armed GitHub auto-merge: "
                                              "GitHub merges once the required checks pass."})
    if facts["checks"]["head_matches"] is False:
        notes.append({"id": "PARTIAL", "text": "The last commit read isn't the PR head; check again."})
    if facts["rules_error"]:
        unreadable = not facts["rules"]["readable"]
        notes.append({"id": "PARTIAL" if unreadable else "RULES",
                      "text": ("Branch rules unreadable: " if unreadable else "Branch rules: ") + facts["rules_error"]})
    return notes


def summary_facts(facts):
    rules = facts["rules"]
    return {
        "merge_state": facts["merge_state"], "auto_merge": facts["auto_merge"], "private": facts["repo"]["private"],
        "merge_queue": facts["merge_queue"] if facts["in_merge_queue"] else None,
        "auto_merge_allowed": facts["repo"]["auto_merge_allowed"], "merge_methods": facts["repo"]["merge_methods"],
        "required_checks": rules["required"], "strict": rules["strict"], "thread_resolution": rules["thread_resolution"],
        "approvals": rules["approvals"], "allowed_methods": rules["allowed_methods"], "rule_sources": rules["sources"],
        "rollup": facts["checks"]["rollup"], "unresolved_threads": facts["threads"]["unresolved"],
        "copilot_review": facts["copilot_review"], "labels": facts["labels"], "head": facts["head_oid"],
        "renovate": {k: facts["renovate"][k] for k in ("is_renovate", "automerge_marker", "group", "group_name",
                                                       "updates", "major", "tool_manager")},
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_pr_ref(value):
    match = PR_REF_RE.match(value.strip())
    if not match:
        raise argparse.ArgumentTypeError(f"expected owner/repo#N or a github.com PR URL, got {value!r}")
    return match.group(1), match.group(2), int(match.group(3))


def parse_repo(value):
    if not REPO_RE.match(value):
        raise argparse.ArgumentTypeError(f"expected owner/repo, got {value!r}")
    return value


def parse_login(value):
    if not LOGIN_RE.match(value):
        raise argparse.ArgumentTypeError(f"expected a GitHub login, got {value!r}")
    return value


def load_mend_logs(values):
    logs = {}
    for value in values or []:
        repo, sep, path = value.partition("=")
        require(sep and REPO_RE.match(repo), f"--mend-log expects owner/repo=PATH, got {value!r}")
        with open(path, encoding="utf-8") as handle:
            logs.setdefault(repo.lower(), []).extend(parse_mend_log(handle.read()))
    return logs


def evaluate(bundle, mend_logs=None, renovate_logins=DEFAULT_RENOVATE_LOGINS):
    require(isinstance(bundle, dict) and bundle.get("schema") == SCHEMA, "unsupported evidence bundle schema")
    results, errors = [], list(bundle.get("errors", []))
    for item in bundle.get("items") or []:
        facts = normalise(item, renovate_logins)
        records = (mend_logs or {}).get(facts["ref"].split("#")[0].lower(), [])
        results.append(classify(facts, mend_signals(records, facts["head_ref"])))
        if facts["checks"]["partial"] or facts["threads"]["partial"]:
            errors.append({"scope": facts["ref"], "error": "more than 100 check contexts or review threads"})
        if facts["checks"]["head_matches"] is False:
            errors.append({"scope": facts["ref"], "error": "the commit read isn't the PR head"})
    order = {BLOCKED: 0, HUMAN: 1, WILL: 2, POLICY: 3, NOT_OPEN: 4}
    results.sort(key=lambda r: (order.get(r["verdict"], 9), r["pr"].lower()))
    return {"schema": SCHEMA, "complete": bool(bundle.get("complete", True)) and len(errors) == len(bundle.get("errors", [])),
            "errors": errors, "results": results}


def render_text(report):
    lines = []
    for result in report["results"]:
        root = result["root_cause"]
        lines.append(f"{result['pr']}  {result['verdict']}  [{root['id']}] {root['summary']}")
        lines.extend(f"    evidence: {item}" for item in root["evidence"])
        lines.append(f"    fix ({root['fix_owner']}): {root['fix']}")
        lines.extend(f"    also [{extra['id']}] {extra['summary']}" for extra in result["also"])
        lines.extend(f"    note [{note['id']}] {note['text']}" for note in result["notes"])
        review = result["facts"]["copilot_review"]
        if review:
            where = "on head" if review["on_head"] else f"on {str(review['commit'])[:7]}, not head"
            lines.append(f"    copilot review: \"{review['heading']}\" ({where})")
        lines.extend(f"    local review: {step}" for step in result.get("local_review", []))
    if not report["complete"]:
        lines.append("INCOMPLETE: " + "; ".join(f"{e['scope']}: {e['error']}" for e in report["errors"]))
    return "\n".join(lines)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("check", help="read-only: collect live evidence and give verdicts")
    live.add_argument("--pr", action="append", type=parse_pr_ref, default=[], help="owner/repo#N (repeatable)")
    live.add_argument("--repo", action="append", type=parse_repo, default=[], help="all open PRs in owner/repo")
    live.add_argument("--owner", action="append", type=parse_login, default=[], help="all open PRs of an account")
    live.add_argument("--renovate-only", action="store_true", help="with --repo/--owner: only Renovate PRs")
    live.add_argument("--save-evidence", help="also write the raw evidence bundle (for `classify`)")
    offline = commands.add_parser("classify", help="offline: give verdicts for a saved evidence bundle")
    offline.add_argument("--evidence", required=True, help="bundle written by `check --save-evidence`")
    for sub in (live, offline):
        sub.add_argument("--mend-log", action="append", default=[], help="owner/repo=PATH of a Mend job JSON/NDJSON")
        sub.add_argument("--renovate-login", action="append", type=parse_login, default=[],
                         help="extra Renovate bot login (self-hosted)")
        sub.add_argument("--format", choices=("json", "text"), default="json")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    logins = DEFAULT_RENOVATE_LOGINS + tuple(args.renovate_login)
    try:
        mend_logs = load_mend_logs(args.mend_log)
        if args.command == "check":
            require(args.pr or args.repo or args.owner, "give --pr, --repo or --owner")
            bundle = collect(GitHub(), args.pr, args.repo, args.owner, args.renovate_only, logins)
            if args.save_evidence:
                with open(args.save_evidence, "w", encoding="utf-8", newline="\n") as handle:
                    json.dump(bundle, handle, indent=1, ensure_ascii=False)
                    handle.write("\n")
        else:
            with open(args.evidence, encoding="utf-8") as handle:
                bundle = json.load(handle)
        report = evaluate(bundle, mend_logs, logins)
    except (Refusal, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.format == "text":
        print(render_text(report))
    else:
        json.dump(report, sys.stdout, indent=1, ensure_ascii=False)
        print()
    return 0 if report["complete"] else 3


if __name__ == "__main__":
    sys.exit(main())
