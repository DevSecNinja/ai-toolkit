---
name: untappd-exporter
description: Export the owner's own Untappd check-in history to a local JSON file in the official Untappd export format, plus a manifest, ready for the warehouse loader. Uses the official Insiders export (Drink History, emailed JSON) when the account has it, otherwise pages politely through the owner's own profile feed and normalizes it to the same field names. Use when the user asks to export, download or back up their Untappd check-ins or beer history, e.g. "export my untappd data", "get my untappd check-ins into the warehouse", or /untappd-export. Requires a browser-automation tool and an interactive Untappd sign-in by the owner.
targets:
  - copilot
  - claude
  - agent-skills
---

# Untappd export

Get the owner's Untappd check-ins out as `untappd-export-<YYYY-MM-DD>.json`
plus `untappd-export-<YYYY-MM-DD>.manifest.json`. The JSON uses the **official
Untappd export format** (a top-level array of flat check-ins), which is the
contract for the warehouse `untappd` loader.

This is the owner reading **their own** data, in their own signed-in browser
session, at the pace of someone scrolling their profile. It is not a crawler:
never fetch other users' pages, and stop as soon as the site signals it doesn't
want the traffic.

Endpoints, markup, the full field list and what is verified versus unverified
are in [the export and feed reference](references/feed-and-export.md).

## Rules

- **No credentials.** The owner signs in themselves in the browser window. Never
  ask for, type, read, store or log a password, 2FA code, cookie or token, and
  never copy cookies out of the browser. Don't open the owner's mailbox.
- **Own data only.** Use only the signed-in owner's user name. Never request
  another user's profile, feed or check-ins, even if a link points there.
- **Private output.** The export holds comments, tagged friends and photo URLs.
  Keep every file (the export, manifest, saved pages, checkpoint) in a private
  local folder outside any git repository. Never commit, upload, attach, paste
  into chat, or send it to a cloud service. In chat, report only counts, dates
  and file paths, never rows or comment text.
- **Polite and stoppable.** One request at a time, a 4 to 6 second pause between
  pages, back off on HTTP `429`, and stop (keeping the checkpoint) on HTTP `401`
  or `403`, a redirect to sign-in, a CAPTCHA or bot challenge, or any notice
  that automated access isn't allowed. Don't retry around those, change user
  agents, or use a proxy: tell the owner and stop.
- **Prefer the official export.** Use the feed fallback only when the account
  has no Insiders export.

## Prerequisites

- A browser-automation tool that can run scripts in a signed-in page and write
  local files (the examples use the `dev-browser` plugin, like the
  `tripit-exporter` skill).
- Python 3.9+ for the bundled [helper](scripts/untappd_export.py) (standard
  library only). `HELPER` below is its absolute path, resolved from this skill's
  directory. On Windows use `py -3` or `python`: `python3` can resolve to the
  Microsoft Store alias.
- A private folder for the output, for example `~/untappd-export`
  (`EXPORT_DIR`), with a `work/` subfolder for the fallback (`WORK_DIR`). The
  helper refuses to write inside a git work tree.

## 1. Sign in

Open Untappd in the automation browser and hand over to the owner:

```typescript
import { connect, waitForPageLoad } from "@/client.js";

const client = await connect("http://127.0.0.1:9222");
const page = await client.page("untappd");
await page.goto("https://untappd.com/login");
await waitForPageLoad(page);
```

Tell the owner: "Please sign in to Untappd in the browser window and tell me when
you're done." Wait for their confirmation. Then read the signed-in user name
from the profile link in the page header (take a snapshot; the selector is
unverified) and confirm it with the owner. That name is `USERNAME` below.

## 2. Check for the official export

Open **Drink History**: `https://untappd.com/user/<USERNAME>/beers`, or hover the
avatar and choose Drink History if that URL moved. Use a desktop-width window;
the export controls are hidden on narrow viewports. Take a snapshot and look for
export controls offering **JSON** and **CSV**.

- **Controls present:** the account has Insiders. Go to step 3.
- **Upgrade or Insiders prompt, or no controls:** no official export. Tell the
  owner and go to step 4.

## 3. Official export (preferred)

1. Ask the owner before clicking, because it sends an email: "Request the JSON
   export? Untappd will email it to your account address." Then choose
   **JSON** and confirm the on-screen message says the export will be emailed.
2. Request it **once**. Rate limits, delivery time and link expiry are not
   documented; if nothing arrives after an hour, ask the owner to check spam
   before requesting again.
3. The owner downloads the file from the email and gives you its path. If it
   arrives zipped, extract it locally (`python3 -m zipfile -e <zip> <dir>`).
4. Build the export and manifest:

   ```sh
   python3 "$HELPER" official --input "<path to the emailed JSON>" \
     --out-dir "$EXPORT_DIR"
   ```

   The helper checks that every check-in has what the warehouse loader
   requires (`checkin_id`, `beer_name`, `brewery_name` and a valid
   `created_at`), copies the file **byte for byte** and writes the manifest.
   Exit `2` means the file isn't a usable check-in export (for example the
   CSV); exit `3` means it refused the folder or an existing file (`--force`
   replaces it).

Then go to step 5.

## 4. Fallback: page through your own profile feed

The script opens your profile like a normal visit, then asks for the same
"Show More" pages the site requests when you scroll. It saves each page's raw
HTML under `WORK_DIR/pages/` and checkpoints the
cursor (the lowest `checkin_id` so far) in `WORK_DIR/state.json` after every
page. Rerunning it resumes from the checkpoint. Page 1 must be a navigation:
fetching the profile HTML from a script gets a Cloudflare challenge (HTTP 403),
which the script treats as a hard stop.

```typescript
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { connect } from "@/client.js";

const USERNAME = "<confirmed user name>";
const WORK_DIR = "<absolute path to EXPORT_DIR>/work"; // outside any git repository
const PAGES_DIR = join(WORK_DIR, "pages");
const STATE_FILE = join(WORK_DIR, "state.json");
const PAGE_DELAY_MS = 4000; // plus up to 2 s of jitter
const MAX_RETRIES = 4; // for 429 and 5xx, with exponential backoff
const MAX_PAGES = 5000; // per run

mkdirSync(PAGES_DIR, { recursive: true });
const state = existsSync(STATE_FILE)
  ? JSON.parse(readFileSync(STATE_FILE, "utf8"))
  : { username: USERNAME, startedAt: new Date().toISOString(), cursor: null, pages: 0, emptyPages: 0, done: false };
if (state.username !== USERNAME) {
  throw new Error("This checkpoint belongs to another user name; use a fresh WORK_DIR.");
}
if (state.done) {
  throw new Error(
    `WORK_DIR holds a finished collection started ${state.startedAt}. Normalize it now, `
      + "or delete it (or use a fresh WORK_DIR) to collect newer check-ins.",
  );
}
const save = () => writeFileSync(STATE_FILE, JSON.stringify(state, null, 2));
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

const client = await connect("http://127.0.0.1:9222");
const page = await client.page("untappd");
const user = encodeURIComponent(USERNAME);

type Fetched = { status: number; url: string; retryAfter: string | null; mitigated: string | null; body: string };

async function get(path: string, xhr: boolean): Promise<Fetched> {
  return page.evaluate(async ({ path, xhr }) => {
    const res = await fetch(path, {
      credentials: "same-origin",
      headers: xhr ? { "X-Requested-With": "XMLHttpRequest" } : {},
    });
    return {
      status: res.status,
      url: res.url,
      retryAfter: res.headers.get("Retry-After"),
      mitigated: res.headers.get("cf-mitigated"),
      body: await res.text(),
    };
  }, { path, xhr });
}

const checkinIds = (body: string) =>
  [...body.matchAll(/<div[^>]*\bdata-checkin-id="(\d+)"/g)].map((m) => Number(m[1]));

function stopReason(res: { status: number; url: string; mitigated: string | null; body: string }, items: number) {
  if (res.status === 401 || res.status === 403) return `HTTP ${res.status}`;
  if (res.mitigated === "challenge") return "bot challenge";
  if (new URL(res.url).pathname.startsWith("/login")) return "redirected to sign-in";
  // Read page text only when it has no check-ins, so a check-in comment can't trigger a stop.
  // Plain throttling ("Too Many Requests") is not listed: a 429 backs off instead.
  const notice = /captcha|challenge-platform|cf-chl|Just a moment|automated (access|requests|traffic)|access denied/i;
  if (items === 0 && notice.test(res.body)) return "bot check or access notice";
  return null;
}

function checkStop(res: { status: number; url: string; mitigated: string | null; body: string }, items: number) {
  const reason = stopReason(res, items);
  if (reason) {
    save();
    throw new Error(`Stopped: ${reason}. Do not retry; tell the owner.`);
  }
}

// Hard stops are checked on every response, before any retry; 429 and 5xx back off.
async function loadChecked(load: () => Promise<Fetched>) {
  for (let attempt = 0; ; attempt++) {
    const res = await load();
    const ids = checkinIds(res.body);
    checkStop(res, ids.length);
    if (res.status !== 429 && res.status < 500) return { res, ids };
    if (attempt >= MAX_RETRIES) {
      save();
      throw new Error(`Stopped after ${MAX_RETRIES} retries (HTTP ${res.status}); checkpoint kept.`);
    }
    await sleep(Math.max(Number(res.retryAfter) * 1000 || 0, 30_000 * 2 ** attempt));
  }
}

// The profile page is opened like a normal visit: fetching its HTML from a
// script gets a Cloudflare challenge (HTTP 403).
async function open(path: string): Promise<Fetched> {
  const nav = await page.goto(new URL(path, "https://untappd.com").href, { waitUntil: "domcontentloaded" });
  const headers = nav?.headers() ?? {};
  return {
    status: nav?.status() ?? 0,
    url: page.url(),
    retryAfter: headers["retry-after"] ?? null,
    mitigated: headers["cf-mitigated"] ?? null,
    body: (await nav?.text()) ?? "",
  };
}

let fetched = 0;
while (fetched < MAX_PAGES) {
  const first = state.cursor === null;
  const path = first ? `/user/${user}` : `/profile/more_feed/${user}/${state.cursor}?v2=true`;
  const { res, ids } = await loadChecked(first ? () => open(path) : () => get(path, true));
  if (res.status !== 200) {
    save();
    throw new Error(`Unexpected HTTP ${res.status}; checkpoint kept.`);
  }

  if (ids.length === 0) {
    // End of history, or a lost session: more_feed answers signed-out requests with an empty 200.
    state.emptyPages += 1;
    save();
    if (state.emptyPages < 3) {
      await sleep(PAGE_DELAY_MS * 2);
      continue;
    }
    const profile = await loadChecked(() => open(`/user/${user}`));
    if (profile.res.status !== 200 || /class="sign_in\b/.test(profile.res.body)) {
      throw new Error("Couldn't confirm you're still signed in; checkpoint kept. Sign in again, then rerun to resume.");
    }
    state.done = true;
    save();
    if (state.pages === 0) console.log("No check-ins found for this account; there is nothing to export.");
    break;
  }

  const next = Math.min(...ids);
  if (!first && next >= state.cursor) {
    save();
    throw new Error(`The cursor did not advance (${next}); checkpoint kept.`);
  }
  writeFileSync(join(PAGES_DIR, `${String(state.pages + 1).padStart(5, "0")}.html`), res.body);
  state.pages += 1;
  fetched += 1;
  state.cursor = next;
  state.emptyPages = 0;
  save();
  console.log(`page ${state.pages}: ${ids.length} items, cursor ${next}`);
  await sleep(PAGE_DELAY_MS + Math.random() * 2000);
}
if (!state.done) console.log(`Paused after ${MAX_PAGES} pages; rerun to continue from the checkpoint.`);
```

- Print progress (page number, item count, cursor) only, never page content.
- A thrown `Stopped` error is final for this session: report the reason and the
  checkpoint to the owner. Resume only after they confirm it's fine to continue
  (for example after signing in again). Hard stops are checked on every
  response, before any retry, and page text is only searched for notices when
  the page has no check-ins, so a check-in comment can't stop the run.
- The script refuses a `WORK_DIR` whose collection already finished, so an old
  run can't be exported under today's date without new check-ins. Normalize it,
  or delete it to collect again.
- If the script reports that no check-ins were found, stop and tell the owner;
  there is nothing to export.
- The script doesn't disconnect from the browser. If your runner keeps it
  alive after the last page, check that the checkpoint shows `"done": true`,
  then stop it; nothing is lost.
- When `state.done` is true, normalize the saved pages:

  ```sh
  python3 "$HELPER" fallback --pages "$WORK_DIR/pages" --username "<USERNAME>" \
    --out-dir "$EXPORT_DIR"
  ```

The helper keeps only items whose author link is `USERNAME`, deduplicates by
`checkin_id`, sorts newest first and writes every official field: values the
feed shows are filled, `""` marks a known-empty comment, venue, serving or
purchase venue, and fields the feed never shows are `null` (listed in the
manifest's `unavailable_fields`). Breweries with a vanity URL carry no id in
the feed, so their `brewery_id` is `null` and `brewery_url` keeps the vanity
link. `created_at` is ISO-8601 UTC and
`tagged_friends` is an array of user names. Its summary reports `duplicates`,
`skipped_other_user` and `skipped_unparsed`; if most items were skipped, the
markup has probably changed, so stop and report rather than shipping a partial
file.

## 5. Check and hand off

1. Read the helper's summary and report it in chat: mode, `count`,
   `newest_created_at`, `oldest_created_at` and the two file paths. Ask the
   owner whether the count and date range match their profile; in fallback mode
   a too-recent oldest date means the feed stopped early.
2. The owner drops **only the export file** (`untappd-export-<date>.json`) into
   the warehouse loader's inbox (the `untappd` source). The loader reads every
   `*.json` in the inbox as a check-in array, so the manifest must stay in the
   private folder. Ask them for the inbox location; don't guess hosts or
   shares, and copy only to a path they give you on their own network.
3. After a successful fallback, offer to delete `WORK_DIR` (raw pages and
   checkpoint hold the same private data). Keep it only if the owner wants to
   resume or rerun.

## Output

```text
untappd-export-2026-12-17.json           # official file, or the normalized fallback
untappd-export-2026-12-17.manifest.json  # summary; stays in the private folder, not the inbox
```

```json
{
  "source": "untappd",
  "mode": "official",
  "file": "untappd-export-2026-12-17.json",
  "count": 1234,
  "newest_created_at": "2026-12-16 21:04:11",
  "oldest_created_at": "2014-05-02 19:30:00",
  "generated_at": "2026-12-17T09:30:00+00:00",
  "sha256": "<hex digest of the export file>"
}
```

Fallback manifests add `"pages"` and `"unavailable_fields"`. Official exports
from different years use different `created_at` and list formats; the loader
accepts both, and the helper never rewrites an official file (see
[the reference](references/feed-and-export.md#field-names-the-loader-contract)).

## Errors

- **No export controls on Drink History:** no Insiders (or a narrow window).
  Widen the window once, then use the fallback.
- **`Stopped: HTTP 401/403`, `bot challenge` or sign-in redirect:** session
  lost or access refused. Report; resume only after the owner says so.
- **`Stopped: bot check or access notice`:** the site doesn't want this
  traffic. Stop; don't work around it.
- **Repeated `429`:** slow down. Keep the checkpoint and try again later with a
  longer `PAGE_DELAY_MS`.
- **`WORK_DIR holds a finished collection`:** normalize those pages, or delete
  `WORK_DIR` to collect again.
- **Helper exit `2`:** wrong input, either not the JSON check-in export or no
  saved pages, or a check-in the loader would reject (no `checkin_id`,
  `beer_name`, `brewery_name` or valid `created_at`). The message names the
  row number and field only. Nothing is written.
- **Helper exit `3`:** refused, because the output folder is inside a git repo,
  an output file is a symlink, or the file exists (`--force` replaces a regular
  file).
- **Many `skipped_unparsed` items:** the feed markup changed. Update the
  reference and the helper before trusting the output.
