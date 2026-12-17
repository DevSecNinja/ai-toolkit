# Untappd export and profile feed reference

What the skill relies on, where it came from and how sure we are. "Verified"
means checked against the live site **without signing in** on 2026-12-17;
"Unverified" means it needs a signed-in session to confirm. Update this file
when a signed-in run shows something different.

## Official export (Untappd Insiders)

| Fact                                                                                          | Status                                                                    |
| --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Export needs Untappd Insiders (formerly the Supporter Program)                                | Untappd help center, "Where can I find the Exportable Data feature?"      |
| Steps: web (not the phone app), hover the avatar, **Drink History**, pick **JSON** or **CSV** | Untappd help center; third-party guides agree                             |
| Delivery: **emailed** to the account address, not a browser download                          | Untappd help center                                                       |
| Export controls are hidden on small (mobile-width) viewports                                  | Third-party guide; unverified                                             |
| Drink History lives at `/user/<name>/beers`                                                   | Unverified (it was the Beer History URL); use the avatar menu if it moved |
| Rate limits, email delay, link expiry, zip or plain JSON                                      | **Not documented**; request once and wait                                 |
| JSON shape: one top-level array of flat check-in objects with the 31 keys below               | Public sample exports and open-source parsers (2016 to 2026)              |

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

| Field                               | Older exports           | Newer exports                           |
| ----------------------------------- | ----------------------- | --------------------------------------- |
| `created_at`                        | `"2023-10-05 10:39:09"` | `"2023-10-05T10:39:09+01:00"`           |
| `tagged_friends`, `flavor_profiles` | comma-separated string  | array of strings                        |
| `photo_url` when absent             | `""` or `null`          | `null`                                  |
| extra keys                          | none                    | sometimes `venue_id`, `timezone_offset` |

The skill copies the official file unchanged; it never rewrites it.

## Fallback: the profile feed

When you scroll your own profile, the site loads older check-ins in pages of
about 15 to 25 items. Two requests cover the whole history:

```text
# Page 1: your profile page (full HTML)
GET /user/<name>

# Next pages: the "Show More" fragment (HTML), cursor = the lowest
# data-checkin-id seen so far
GET /profile/more_feed/<name>/<lowest_checkin_id>?v2=true
X-Requested-With: XMLHttpRequest
```

| Fact                                                                                     | Status                                                                  |
| ---------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `/user/<name>` serves public profiles anonymously (HTTP 200); private ones show a notice | Verified                                                                |
| `more_feed` answers an anonymous request with an **empty 200**                           | Verified, so an empty page can also mean "signed out"                   |
| `more_feed` returns the next page for a signed-in owner and expects `X-Requested-With`   | Unverified; documented by an open-source scraper (`untappd-scraper-xl`) |
| Check-in item markup below (same template on beer, venue and profile feeds)              | Verified on a public beer page                                          |
| Profile feed items carry the owner's `a.user` link like other feeds                      | Unverified; the helper skips items without it and reports the count     |
| Anonymous pages show a `sign_in` link in the header                                      | Verified; used to detect a lost session                                 |
| `robots.txt` blocks `/user/*` only for Googlebot; there is no crawl-delay                | Verified; still keep the delays below                                   |
| How far back the feed goes without Insiders                                              | Unverified; compare the oldest date with the owner's first check-in     |

### Item markup and field mapping

Each check-in is a `div.item[data-checkin-id]` (`id="checkin_<id>"`).

| Official field                           | Source in the item                                                                                   |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `checkin_id`                             | `data-checkin-id`                                                                                    |
| (owner)                                  | `p.text a.user` → `/user/<name>`; must match the signed-in user                                      |
| `beer_name`, `bid`                       | `p.text a[href^="/b/"]` text and the trailing id in `/b/<slug>/<bid>`                                |
| `brewery_name`, `brewery_id`             | `p.text a[href^="/w/"]` text and id in `/w/<slug>/<id>`; older markup may link `/<slug>` (id `null`) |
| `venue_name`                             | `p.text a[href^="/v/"]` text; `""` when there is no venue                                            |
| `comment`                                | `.checkin-comment p.comment-text` text, whitespace collapsed; `""` when absent                       |
| `purchase_venue`                         | `.checkin-comment p.purchased a` text; `""` when absent                                              |
| `serving_type`                           | `.checkin-comment p.serving span` text; `""` when absent                                             |
| `rating_score`                           | `.checkin-comment .caps[data-rating]` as a number; `null` when unrated                               |
| `tagged_friends`                         | `.tagged-friends a[href^="/user/"]` user names, as an array                                          |
| `photo_url`                              | `p.photo img` `data-original` or `src`; the `url=` query of the resizing proxy is unwrapped          |
| `created_at`                             | `a.time` text, e.g. `Thu, 17 Dec 2026 07:59:50 +0000`, written as ISO-8601 UTC                       |
| `total_toasts`                           | `.cheers .count` number                                                                              |
| `total_comments`                         | count of `.comments-container .comment` (unverified: not seen with comments); `null` when missing    |
| `checkin_url`, `beer_url`, `brewery_url` | rebuilt in the official form: `/c/<id>`, `/beer/<bid>`, `/brewery/<id>`                              |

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
