# Site hosting

The static pages in [`site/`](../site/) are published by [`pages.yml`](../.github/workflows/pages.yml), which calls the central reusable Pages workflow in [`DevSecNinja/.github`](https://github.com/DevSecNinja/.github). They aren't part of the APM package.

| Page                                                                    | Production                             | Previews                                             |
| ----------------------------------------------------------------------- | -------------------------------------- | ---------------------------------------------------- |
| [`site/cowork-personal-assistant/`](../site/cowork-personal-assistant/) | <https://cowork-skills.ravensberg.org> | `<branch>.cowork-skills.pages.dev`, linked on the PR |

The previous home, `https://devsecninja.github.io/ai-toolkit/cowork-personal-assistant/`, stays up until the custom domain is confirmed. See [Retire the GitHub Pages URL](#retire-the-github-pages-url).

## How it's wired

- **One Cloudflare Pages project per page.** The `cowork-skills` job uploads only `site/cowork-personal-assistant/` as the project root, so the domain root serves the page with no redirect, and nothing else in the repo becomes public. A future `site/<page>/` gets its own job, project and hostname instead of a subpath on this domain. The central workflow scopes its concurrency per project, so jobs don't block each other.
- **Production** deploys on every push to `main` that touches `site/**` or the workflow. After the deploy, the central workflow registers `cowork-skills.ravensberg.org` on the project and, with `cloudflare-manage-dns`, creates a proxied CNAME to the project's `pages.dev` host when no record exists. It never changes or replaces an existing record ([central ADR 0009](https://github.com/DevSecNinja/.github/blob/main/docs/design-decisions/0009-pages-managed-dns-cutover.md)).
- **Previews** deploy for same-repository PRs that change `site/**` or `pages.yml`; the Pages run itself starts on every PR so its checks always report. [`pages-preview-cleanup.yml`](../.github/workflows/pages-preview-cleanup.yml) deletes them when the PR closes; it has no path filter, so a PR that reverted its site changes is cleaned up too. Renovate, Dependabot and fork PRs get none. Cloudflare adds `X-Robots-Tag: noindex` to preview deployments.
- **Production inputs are off on PRs**, so a PR stays green when the Cloudflare secrets are missing (forks, or before they're added); its preview is skipped with a notice. A push to `main` without the secrets fails loudly.

## Page files

| File           | Purpose                                                                                                                                               |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `index.html`   | The self-contained page: inline CSS and one inline script, no external resources.                                                                     |
| `_headers`     | Cloudflare Pages response headers: CSP, `Referrer-Policy`, `X-Content-Type-Options`, `Permissions-Policy` and friends. GitHub Pages doesn't apply it. |
| `favicon.svg`  | The brand mark from the page header.                                                                                                                  |
| `og-image.png` | 1200×630 social preview for LinkedIn and other link cards. Source: [`site-assets/cowork-og-image.html`](site-assets/cowork-og-image.html).            |

### When you change the page's script

The CSP allows the inline script by its SHA-256 hash, so a changed `<script>` is blocked until `_headers` has the new hash. [`tests/test_site_headers.py`](../tests/test_site_headers.py) runs in the pre-commit hooks and CI and prints the hash it expects. Replace the `'sha256-…'` value in `script-src` with it.

Inline `style` attributes need `style-src 'unsafe-inline'`. The copy buttons use the clipboard and **Present** uses fullscreen, so `Permissions-Policy` allows both for the page itself only. If you turn on Cloudflare Web Analytics for the project, also allow `https://static.cloudflareinsights.com` in `script-src` and `https://cloudflareinsights.com` in `connect-src`.

### When the numbers on the page change

The social preview repeats the headline numbers (36 skills, 10 automations). Update [`site-assets/cowork-og-image.html`](site-assets/cowork-og-image.html) and render it again at exactly 1200×630, for example with headless Edge or Chrome:

```bash
msedge --headless=new --hide-scrollbars --force-device-scale-factor=1 \
  --window-size=1200,630 --screenshot=site/cowork-personal-assistant/og-image.png \
  "file://$PWD/docs/site-assets/cowork-og-image.html"
```

LinkedIn caches link previews: after a change, refresh it in the [Post Inspector](https://www.linkedin.com/post-inspector/).

There's no `robots.txt` or `sitemap.xml`. The central workflow's sitemap option (`update-sitemap-lastmod`) only runs in its GitHub Pages job, and a single page with a canonical URL doesn't need a sitemap.

## One-time setup

DevSecNinja is a user account, so there are no organisation secrets: the secrets go on the `ai-toolkit` repository.

1. **Create a Cloudflare API token** at [dash.cloudflare.com/profile/api-tokens](https://dash.cloudflare.com/profile/api-tokens) > **Create Token** > **Create Custom Token**:

   - Token name: `github-ai-toolkit-pages`
   - Permissions:
     - **Account** > **Cloudflare Pages** > **Edit**: create the project, deploy, register the custom domain and delete previews.
     - **Zone** > **Zone** > **Read**: look up the `ravensberg.org` zone ID.
     - **Zone** > **DNS** > **Edit**: create the `cowork-skills` CNAME.
   - Account Resources: **Include** > your account.
   - Zone Resources: **Include** > **Specific zone** > `ravensberg.org`.
   - Optionally set a TTL and an IP filter. Leave it off for GitHub-hosted runners.

   These are the permissions [central ADR 0009](https://github.com/DevSecNinja/.github/blob/main/docs/design-decisions/0009-pages-managed-dns-cutover.md) lists for `cloudflare-manage-dns`.

2. **Add the token as a repository secret.** `CLOUDFLARE_ACCOUNT_ID` is already set on the repository. Add the token; the command prompts for the value, so it's never echoed or saved in your shell history:

   ```bash
   gh secret set CLOUDFLARE_API_TOKEN -R DevSecNinja/ai-toolkit
   ```

   To set up the account ID again, use `gh secret set CLOUDFLARE_ACCOUNT_ID -R DevSecNinja/ai-toolkit` with the ID from the right of any zone's **Overview** page in the Cloudflare dashboard.

3. **Check the preview.** Re-run the PR's **Pages** workflow (or push a commit). The **Cloudflare Pages (cowork-skills)** job creates the `cowork-skills` project and comments the preview URL on the PR. Open it and check that the page renders, the copy buttons work and **Present** (<kbd>P</kbd>) goes fullscreen. Check the response headers in the browser's developer tools and that the console shows no CSP errors.

4. **Merge.** The push to `main` deploys production, registers the domain and creates the DNS record. The job summary shows the DNS action (`created` or `no-op`) and the domain status. A new certificate can take a few minutes; the run ends with a notice if the domain is still `pending`.

5. **Verify** <https://cowork-skills.ravensberg.org>:

   ```bash
   curl -sI https://cowork-skills.ravensberg.org/ | grep -iE '^(HTTP|content-security-policy|referrer-policy|x-content-type-options|permissions-policy)'
   ```

   Then paste the URL into the [LinkedIn Post Inspector](https://www.linkedin.com/post-inspector/) and check the title, description and image.

## Retire the GitHub Pages URL

Until the custom domain is confirmed, the `github-pages` job keeps deploying `site/` to `https://devsecninja.github.io/ai-toolkit/`, so links already shared keep working. Its page already carries the new canonical URL, so search engines move to the new domain.

Once <https://cowork-skills.ravensberg.org> works, replace the legacy page with a redirect rather than removing it, so old links don't break. GitHub Pages can't send HTTP redirects, so the stub uses a meta refresh plus a canonical link:

1. Create `site-legacy/cowork-personal-assistant/index.html`:

   ```html
   <!DOCTYPE html>
   <html lang="en">
   <head>
   <meta charset="utf-8">
   <title>Moved: My Personal Assistant in Copilot Cowork</title>
   <link rel="canonical" href="https://cowork-skills.ravensberg.org/">
   <meta name="robots" content="noindex">
   <meta http-equiv="refresh" content="0; url=https://cowork-skills.ravensberg.org/">
   </head>
   <body>
   <p>This page moved to <a href="https://cowork-skills.ravensberg.org/">cowork-skills.ravensberg.org</a>.</p>
   </body>
   </html>
   ```

2. In `pages.yml`, set the `github-pages` job's `artifact-path` to `site-legacy` and add `site-legacy/**` to both `paths` filters.
3. Update the header comment of `pages.yml` and this page.

To retire it completely later, delete the `github-pages` job and `site-legacy/`, then turn off Pages under **Settings** > **Pages**.

## Rollback

- **Before the redirect:** GitHub Pages still serves the full page. Revert the `pages.yml` change (or set `cloudflare-production` and the custom-domain inputs to off) and point any shared links back to the GitHub Pages URL.
- **After the redirect:** revert the redirect commit; the next push to `main` (or a manual **Pages** run) puts the full page back on GitHub Pages.
- **Remove the custom domain:** turning the inputs off deletes nothing. In the Cloudflare dashboard, remove `cowork-skills.ravensberg.org` under **Workers & Pages** > `cowork-skills` > **Custom domains**, then delete the `cowork-skills` CNAME under `ravensberg.org` > **DNS** > **Records**. Delete the `cowork-skills` project last if it's no longer needed.
