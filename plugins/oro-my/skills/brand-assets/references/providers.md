# Providers

Provider priority sets the discovery order and breaks ties between equal-quality candidates. It never makes an asset
better or more authentic. Facts were checked against the providers' own docs on 2026-11-26. Re-check them before
relying on a limit or a term.

| id | Kind | Runs as | Credentials | Download policy | Default priority |
|---|---|---|---|---|---|
| `website` | brand site / storefront | CLI | none | allowed | 100 |
| `brandfetch` | brand platform | CLI (Brand API) | `BRANDFETCH_API_KEY` | cache-limited (30 days) | 90 |
| `logo-dev` | logo API | CLI (API lookup) | `LOGO_DEV_SECRET_KEY` | reference-only | 85 |
| `seeklogo` | vector repository | agent web research → `register` | none | per page | 60 |
| `worldvectorlogo` | vector repository | agent web research → `register` | none | per page | 60 |
| `svgrepo` | vector repository | agent web research → `register` | none | per-file licence | 50 |
| `google-images` | image search | agent web research → `register` | none | per page | 50 |
| `google-favicon` | favicon CDN | CLI | none | allowed (best effort) | 40 |
| `duckduckgo-icons` | favicon CDN | CLI | none | allowed (best effort) | 40 |
| `clearbit` | — | never | — | — | deprecated |

`providers list` prints the live status: `ok`, `missing-credentials`, `delegated`, `disabled`, `deprecated`.
`providers check` also probes reachability. Every research run records each provider's status, candidate count,
duration and message in `sources.json`, so a failed provider is reported, not skipped silently.

## Brand identity platforms

### Brandfetch

- **Brand API.** `GET https://api.brandfetch.io/v2/brands/domain/{domain}` with
  `Authorization: Bearer $BRANDFETCH_API_KEY`, server-side only. It returns `logos[]` (`type`: logo/symbol/icon/other,
  `theme`: light/dark, and `formats[]` of `{src, format: svg|png|jpeg|webp, width, height}`), plus `colors[]`, `fonts[]`
  and `claimed`. Errors are signalled in the `x-bf-error` header (`brand_not_found`, `quota_exceeded`, …).
  Source: docs.brandfetch.com/brand-api/overview.
- **Terms.** Data and linked images may be stored for at most **30 days**, then refreshed or deleted. The licence
  covers Brandfetch's data, **not the logos** (trademark owners). Redistribution, resale and AI training need a written
  agreement, and automated scraping is banned. The free tier is **100 Brand API calls, one-time**. Sources:
  docs.brandfetch.com/concepts/caching, /concepts/limits-and-billing, brandfetch.com/terms.
- **Logo API / CDN** (`cdn.brandfetch.io/domain/{domain}?c={clientId}`) is **hotlink-only**: "programmatic access
  to logo images is not permitted". This tool never calls it. A person may view it in a browser.
- The CLI marks candidates `licenseStatus: restricted`, `downloadPolicy: cache-limited` and `cacheExpiresAt` = fetch
  date + 30 days. `brandData` (colors, fonts) goes into the report.

### Logo.dev (Clearbit's replacement)

- **CDN.** `https://img.logo.dev/{domain}?token=pk_…`, with a publishable key for browsers. It serves `size` up to 800
  (≤600 with `retina`), formats `jpg|png|webp` and **no SVG**. A missing logo returns a **generated monogram with
  HTTP 200**, unless `fallback=404`.
- **Fair use.** "Load Logo.dev CDN images in your users' browsers and apps. Don't fetch them from a script or a
  crawler." Storing logos requires the API with a secret key (self-hosting). A commercial use of the free plan,
  client work included, must show "Logos provided by Logo.dev" with a link. Sources: logo.dev/docs/platform/fair-use,
  /attribution, /api-reference/logo-cdn/get-a-logo.
- **API.** `GET https://api.logo.dev/v2/brands?domain=…` and `GET https://api.logo.dev/v2/search?q=…`, both with
  `Authorization: Bearer $LOGO_DEV_SECRET_KEY`. The brand-lookup response shape was not verified, so the CLI collects
  any image URL in it as a **reference-only** candidate. A person reviews it in a browser. Name search (when no domain
  is given) returns candidate domains only.
- The spec's `LOGO_DEV_TOKEN` (a publishable `pk_` key) is deliberately unused: the CDN is browser-only.

### Clearbit (deprecated)

The Clearbit Logo API was discontinued on **2025-12-01** ("The Clearbit Logo API will be discontinued on December 1,
2025"; clearbit.com/logo; announced at clearbit.com/blog/the-future-of-clearbits-free-tools, 2025-02-13). It is
registered as `deprecated` and is never called. Use `logo-dev` instead.

## Vector repositories and image search (agent web research)

SeekLogo, Worldvectorlogo and SVG Repo have no API for this use, and they restrict automated scraping, so the CLI does
not fetch them. `research` emits their queries with status `delegated`. The agent runs them with WebSearch, opens each
relevant page, reads its licence or usage note, and `register`s the single file URL with that note. Files are
`third-party` and `licenseStatus: unknown`, unless the page states a licence (SVG Repo shows one per file).
Availability in a repository never makes a logo official.

Query set (`{name}` = company and alternative names, `{domain}` = the brand's domain):

```text
"{name}" logo filetype:svg          "{name}" vector logo            "{name}" logo transparent PNG
"{name}" logo brand guidelines      "{name}" media kit              "{name}" brand assets
"{name}" logo filetype:pdf          "{name}" logo filetype:eps      "{name}" logo 1024px
"{domain}" logo SVG                 site:brandfetch.com "{domain}"  site:{domain} filetype:svg
site:{domain} filetype:pdf          site:seeklogo.com "{name}"      site:worldvectorlogo.com "{name}"
site:svgrepo.com "{name}"
```

Also search for official social profiles (an avatar is often the brand symbol), press and newsroom pages, and investor
PDFs. Never put customer-internal data (deal terms, internal ids, people) into a query. Use public names and domains
only.

## Favicon CDNs

- **Google:** `https://www.google.com/s2/favicons?domain={domain}&sz={256|128|64}`. This is an undocumented,
  best-effort endpoint. The size returned is often smaller than the one requested, and a missing icon comes back as a
  default globe, usually with a non-200 status. The CLI records `requestedWidth` against `actualWidth` and rejects
  non-200 responses and tiny defaults as placeholders.
- **DuckDuckGo:** `https://icons.duckduckgo.com/ip3/{domain}.ico`. Every ICO resolution is listed, and the largest
  frame is extracted as its own candidate.

## Configuration

`.brand-assets.json` in the working directory, or `--config file.json`, is merged over the defaults:

```json
{ "providers": { "google-favicon": { "enabled": false }, "seeklogo": { "priority": 70 } },
  "thresholds": { "highResLogoWidth": 1024, "placeholderHashes": ["ffd8c0c0c0c0d8ff"] } }
```

Credentials only come from environment variables, never from the config file or the command line.

## Adding a provider

1. Create a `Provider` subclass in `scripts/brandkit/providers/<name>.py`. Set `id`, `name`, `kind`, `env_keys`,
   `terms`, `download_policy` and `vector_capable` / `favicon_only`. `availability()` must not make requests.
   `discover()` returns a `ProviderResult` whose candidates are built with `store.new_candidate(...)`. Put the
   provider's own facts in provenance (`officialStatus`, `licenseStatus`, `requestedWidth`, …).
2. Append an instance to `REGISTRY` in `providers/__init__.py`, and add a default entry to `config.DEFAULTS['providers']`.
3. Add an offline test: parse a recorded response and assert the candidates.

The pipeline (download, analysis, judging, dedupe, ranking, report) does not change.
