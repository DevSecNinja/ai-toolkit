# Untappd export and profile feed reference

What the skill relies on, where it came from and how sure we are. "Verified"
means checked against the live site without signing in on 2026-12-17;
"Verified signed in" means checked in the owner's own signed-in session during
the end-to-end test on 2026-12-19 (an account without Insiders, 154
check-ins). "Unverified" still needs confirmation. Update this file when a
signed-in run shows something different.

## Official export (Untappd Insiders)

- Export needs Untappd Insiders (formerly the Supporter Program). Source:
  Untappd help center, "Where can I find the Exportable Data feature?".
- Steps: on the web (not the phone app), hover the avatar, open **Drink
  History** and pick **JSON** or **CSV**. Source: help center; third-party
  guides agree.
- Delivery: **emailed** to the account address, not a browser download.
  Source: help center.
- Export controls are hidden on small (mobile-width) viewports. Third-party
  guide; unverified.
- Drink History lives at `/user/<name>/beers`. Verified signed in: the page
  loads. On an account without Insiders it shows no export controls and no
  upsell, only the site menu's "Insiders" link, so a missing control is the
  signal to use the fallback. The controls themselves are unverified.
- Rate limits, email delay, link expiry, zip or plain JSON: **not
  documented**. Request once and wait.
- JSON shape: one top-level array of flat check-in objects with the 31 keys
  below. Source: public sample exports and open-source parsers (2016 to 2026).

### Field names (the loader contract)

`beer_name`, `brewery_name`, `beer_type`, `beer_abv`, `beer_ibu`, `comment`,
`venue_name`, `venue_city`, `venue_state`, `venue_country`, `venue_lat`,
`venue_lng`, `rating_score`, `created_at`, `checkin_url`, `beer_url`,
`brewery_url`, `brewery_country`, `brewery_city`, `brewery_state`,
`flavor_profiles`, `purchase_venue`, `serving_type`, `checkin_id`, `bid`,
`brewery_id`, `photo_url`, `global_rating_score`,
`global_weighted_rating_score`, `tagged_friends`, `total_toasts`,
`total_comments`.

Value types differ between export generations, so consumers must accept both:

- `created_at`: older `"2023-10-05 10:39:09"`, newer
  `"2023-10-05T10:39:09+01:00"`.
- `tagged_friends`, `flavor_profiles`: older comma-separated strings, newer
  arrays of strings.
- `photo_url` when absent: older `""` or `null`, newer `null`.
- Extra keys: newer exports sometimes add `venue_id` and `timezone_offset`.

The skill copies the official file unchanged; it never rewrites it.

## Fallback: the profile feed

When you scroll your own profile, the site loads older check-ins in pages of
about 15 to 25 items (15 on the profile page, 25 per "Show More" page in the
signed-in test). Two requests cover the whole history:

```text
# Page 1: your profile page (full HTML), opened as a normal navigation
GET /user/<name>

# Next pages: the "Show More" fragment (HTML), cursor = the lowest
# data-checkin-id seen so far
GET /profile/more_feed/<name>/<lowest_checkin_id>?v2=true
X-Requested-With: XMLHttpRequest
```

- Verified: `/user/<name>` serves public profiles anonymously (HTTP 200);
  private ones show a notice.
- Verified signed in: navigating to `/user/<name>` returns 200, but a script
  `fetch()` of the same profile HTML gets a Cloudflare managed challenge (HTTP
  403, `cf-mitigated: challenge`, "Just a moment..."). The skill opens page 1,
  and the end-of-history sign-in check, as navigations for this reason.
- Verified: `more_feed` answers an anonymous request with an **empty 200**, so
  an empty page can also mean "signed out".
- Verified signed in: clicking "Show More" sends exactly the `more_feed`
  request above (`GET`, `X-Requested-With: XMLHttpRequest`, `Accept: */*`),
  and an in-page `fetch` of it returns 200 with the next items. After the last
  item it returns an empty 200.
- Verified on a public beer page, and signed in on the owner's profile: the
  check-in item markup below (the same template is used on beer, venue and
  profile feeds).
- Verified signed in: profile feed items carry the owner's `a.user` link (154
  of 154).
- Verified: anonymous pages show a `sign_in` link in the header; the skill uses
  it to detect a lost session.
- Verified: `robots.txt` blocks `/user/*` only for Googlebot and sets no crawl
  delay. Keep the skill's delays anyway.
- Verified signed in: without Insiders the feed reaches the first check-in.
  The export count matched the profile's Total (154) and the distinct `bid`
  count matched Unique (139).

### Item markup and field mapping

Each check-in is a `div.item[data-checkin-id]` (`id="checkin_<id>"`).

- `checkin_id`: `data-checkin-id`.
- Owner (not exported): `p.text a.user` → `/user/<name>`; must match the
  signed-in user.
- `beer_name`, `bid`: `p.text a[href^="/b/"]` text and the trailing id in
  `/b/<slug>/<bid>`.
- `brewery_name`, `brewery_id`: `p.text a[href^="/w/"]` text and the id in
  `/w/<slug>/<id>`. Breweries with a vanity URL link `/<slug>` instead, with
  no id anywhere in the item (125 of 154 in the signed-in test). For those,
  `brewery_id` is `null` and `brewery_url` keeps the vanity link, so
  consumers should fall back to `brewery_name` and `brewery_url`.
- `venue_name`: `p.text a[href^="/v/"]` text; `""` when there is no venue.
- `comment`: `.checkin-comment p.comment-text` text with whitespace collapsed
  and `<br>` kept as a line break; `""` when absent.
- `purchase_venue`: `.checkin-comment p.purchased a` text; `""` when absent.
- `serving_type`: `.checkin-comment p.serving span` text; `""` when absent.
- `rating_score`: `.checkin-comment .caps[data-rating]` as a number; `null`
  when unrated.
- `tagged_friends`: `.tagged-friends a[href^="/user/"]` user names, as an
  array.
- `photo_url`: `p.photo img` `data-original` or `src`; the `url=` query of the
  resizing proxy is unwrapped.
- `created_at`: `a.time` text, e.g. `Thu, 17 Dec 2026 07:59:50 +0000`, written
  as ISO-8601 UTC.
- `total_toasts`: the `.cheers .count` number.
- `total_comments`: count of `.comments-container .comment` (unverified: not
  yet seen with comments); `null` when missing.
- `checkin_url`, `beer_url`, `brewery_url`: rebuilt in the official form
  `/c/<id>`, `/beer/<bid>`, `/brewery/<id>`.

Always `null` in fallback mode, because the feed does not show them:
`beer_type`, `beer_abv`, `beer_ibu`, `venue_city`, `venue_state`,
`venue_country`, `venue_lat`, `venue_lng`, `brewery_country`, `brewery_city`,
`brewery_state`, `flavor_profiles`, `global_rating_score`,
`global_weighted_rating_score`.

## Sources

- Untappd help center: "Where can I find the Exportable Data feature?"
  (<https://help.untappd.com/hc/en-us/articles/360034506171>)
- Sample Insiders exports and parsers on GitHub: `sjaakbanaan/untappd-data-visualised`
  (`public/insiders-example.json`, `src/utils/normaliseCheckins.js`),
  `Kyrremann/unparsd` (`fixture/checkins/untappd.json`), `curtislarson/beers`.
- Feed paging: `sjaakbanaan/untappd-scraper-xl` (`lib/phases/phase1.mjs`,
  `lib/config.mjs`). Referenced for the endpoint only; no code is copied.
