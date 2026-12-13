# Report template, usage example and feature issues

## Report template

Adapt headings to the findings; drop empty sections rather than padding them.

```markdown
## Renovate feature radar: <repo(s)>, <since> to <until>

**Scope:** <repos>, merged Renovate PRs <window> (+ open PRs: yes/no).
**Coverage:** <n> ranges from <m> PRs; <k> skipped (digest <a>, pin <b>,
lock file <c>, unparsed <d>). Search complete: yes/no. Checked at <time, tz>.
**Top picks:** <one line each for the best two or three proposals>.

### Proposals, ranked by value vs effort

| # | Feature (component from→to)                            | Value | Effort | Evidence                    | Where it applies |
| - | ------------------------------------------------------ | ----- | ------ | --------------------------- | ---------------- |
| 1 | <feature> (<pkg> <from>→<to>, introduced in <version>) | High  | Low    | Documented; untested in lab | <file paths>     |

For each proposal:

- **What it is:** one or two sentences, with the first-party release and docs links.
- **How we'd use it:** one bounded candidate (service, script or runbook), what
  changes and what stays the same.
- **Prerequisites:** required versions (in use vs required), flags, extensions,
  platform support; unknowns stay unknown.
- **Risks and semantics:** behaviour differences, failure modes, conventions it
  touches (deployment ownership, secrets, hardening, auth, egress, image policy,
  backups).
- **Evidence:** documented capability / repository evidence / observed in the
  lab, each labelled. Overlapping issues or PRs: links.

### Available after the next update

<features that need a newer version than the lab runs, with the version needed>

### Breaking changes, deprecations and security fixes in the window

<brief; security fixes named by version only, no exploit detail>

### Coverage ledger

- <pkg> <from>→<to> (#PRs): reviewed / notes only, no features / not reviewed (why).
  Embedded notes: complete / thin (links or checksums only) / partial (missing <versions>) / none / unverified (why).
  Sources read: GitHub releases / CHANGELOG / docs; releases sampled in a large range.

### Gaps and assumptions

<partial search, missing or links-only notes, uncertain tag→version mapping, current pin differs from `to`, unknown deployed versions>
```

Value means benefit to this lab (reliability, security, operator time, removed
workarounds). Effort covers the change, validation and rollback. Break ties by
lower risk. Never rank a feature you couldn't tie to a real usage location.

## Usage example

> **User:** What new features did Renovate bring into the lab this month, and
> how could we use them?

1. Scope: no repo named, so `DevSecNinja/truenas-apps`, last 30 days, merged only.
2. `python3 "$HELPER" collect --repo DevSecNinja/truenas-apps --days 30 --check-pins --output "$SESSION_DIR/radar.json"`
   (`py -3` or `python` on Windows).
3. The JSON shows, among others, a contiguous `docker/compose` range across
   several 5.x minors, plus digest and lock-file PRs in `skipped`. Ranges with
   `notes_coverage: partial` name the releases Renovate didn't embed; those
   get fetched from the upstream release pages before anything is ruled out.
4. First-party notes for every release in the range surface new features:
   project-wide resource stats, `run --no-recreate`, native `pre_start` init
   containers, log streaming during `up --wait`, a container `umask` attribute
   and experimental scheduled jobs.
5. Repository reading finds where each could apply (maintenance aliases, the
   deployment script, one-shot `*-init` services, backup/export services) and
   that the declared tool pin is older than some features require.
6. The report ranks the operator-facing snapshot command first (high value, low
   effort, read-only) and labels scheduled jobs experimental and
   prerequisite-gated (newer Engine, an opt-in daemon extension, a host change).

That analysis became DevSecNinja/truenas-apps#1225 to #1230 when the user asked
for issues. Use those issues as the quality bar: exact version gates, current
pins versus requirements, bounded first candidates, explicit non-goals and
acceptance criteria that keep existing deployment, secrets, hardening, egress
and backup guarantees.

## Feature issues

Only when the user asks for issues and confirms which proposals.

1. **Duplicate check.** Search open and closed issues and PRs in the target
   repo for the feature, flag or component
   (`gh issue list -R <repo> --state all --search "<terms>"`,
   `gh pr list -R <repo> --state all --search "<terms>"`). Link related work;
   skip or merge a proposal into an existing issue instead of duplicating it.
2. **Template and labels.** Use the target repo's issue template
   (`.github/ISSUE_TEMPLATE/`, or the owner's `.github` repo default when the
   repo has none) and keep its sections. Use only labels that already exist
   (`gh label list -R <repo>`), such as the template's default plus a matching
   area label. Follow the repo's title convention (for example
   `feat(<scope>): <outcome>`).
3. **Content.** Problem; proposed solution with a "Compatibility and current
   evidence" part (required versions vs current pins, what is unverified, the
   evidence date and that it is documentation/repository inspection, not a
   runtime test) and acceptance criteria; alternatives considered; references
   (first-party release notes, docs, upstream PRs, repository paths). End with
   a line saying the issue tracks the idea and does not authorize
   implementation, upgrades, deployment or host actions.
4. **Safety.** No assignees, milestones or project boards unless the user asks.
   Keep exploitable details generic. No secrets, hostnames or internal
   addresses beyond what the repo already publishes.
5. **Confirm, then create.** Show the exact titles, labels and bodies. After
   confirmation, create one issue at a time with
   `gh issue create -R <repo> --title "<title>" --label "<label>" --body-file <file>`
   (body file in the session folder, not the repo). If a create call fails or
   its result is unclear, search for the issue before retrying; never create a
   duplicate. Report each issue URL.
