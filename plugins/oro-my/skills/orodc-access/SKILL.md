---
name: orodc-access
description: Use when working on an OroCommerce project running under OroDC/Docker (e.g. acme.docker.local) and you need either (a) a real browser to test/screenshot the storefront or back-office, or (b) real database access to run console commands, query data, or duplicate/inspect entities. Covers both playwright-cli usage and the docker-exec trick for DB access, since the host's own `php bin/console` has no DB connection in this environment.
allowed-tools: Read, Bash, Skill
---

# OroCommerce Docker project — Playwright + real DB access

Two things that are easy to get wrong on these projects: the host shell's `php bin/console`
has **no database connection** (it's not the same runtime as the live site), and Playwright
needs a one-time setup step before first use. This skill covers both.

## 1. Browser testing (Playwright)

Load the `orocommerce-testing:test-in-browser` skill first if it's available in the current
plugin set — it picks the right tool and covers auth-mode rules. If not available, here's the
condensed version:

**First run only** — install/verify the CLI:
```bash
bash <path-to-orocommerce-testing-plugin>/scripts/ensure-playwright-cli.sh
```
It prints the exact invocation to use (`playwright-cli` or `npx playwright-cli`, sometimes with
a `--config` flag for sandboxed environments). Use that invocation verbatim from then on.

**Basic workflow:**
```bash
playwright-cli open https://<project>.docker.local/some/path
playwright-cli snapshot                 # accessibility tree with ref=eN handles for click/fill/hover
playwright-cli click <ref>
playwright-cli hover <ref>
playwright-cli fill <ref> "text"
playwright-cli screenshot               # viewport; add --full-page for the whole page
playwright-cli eval "(el) => { ... }" <ref>   # arrow-function form is required; use (el) => when passing a ref
playwright-cli close                    # when done — don't leave sessions open across turns
```

**Before screenshotting**, hide the dev toolbar and cookie banner (they clutter every shot and
the toolbar can intercept clicks):
```bash
playwright-cli eval "() => { document.querySelectorAll('.sf-toolbar').forEach(el => el.style.display='none'); document.querySelectorAll('[class*=cookie]').forEach(el => { if (getComputedStyle(el).position === 'fixed') el.style.display='none'; }); return 'ok'; }"
```

**Auth.** A `*.docker.local` host matches the "local" rule (safe to type a password) — but only
if a real test-user credential has been given to you (by the user, or documented in
`CLAUDE_project.md`). Don't invent admin credentials. If you need an authenticated admin
session and have none, ask the user rather than guessing.

**Gotcha:** the browser can serve a stale cached stylesheet/script from a long-lived tab even
after you rebuild assets. If a fix "isn't showing up" in the browser but you've confirmed via
`grep`/`curl` that the built file is correct, close and reopen the browser (fresh process) or
`fetch(url, {cache: 'no-store'})` from `eval` to prove the server-side content is right before
assuming the fix is broken.

## 2. Real database / app access (the docker-exec trick)

**The problem:** the project's own `php bin/console` (run from the host shell) usually fails
with `SQLSTATE[08006] ... database "oro_db" does not exist` — the host checkout and the actual
running site are two different runtimes. The live site (`*.docker.local`) runs inside Docker
Compose, with its own DB/search/cache containers, managed by `orodc`.

**The fix:** exec straight into the running PHP-FPM container instead of using `orodc`'s
wrapper (its argument quoting mangles multi-word SQL strings). The FPM container mounts the
exact same project directory as the host, at the exact same path, so paths never need
translating.

```bash
# Find the fpm container name for this project (pattern: <project>_fpm_<php-node-versions>)
docker ps --format '{{.Names}}' | grep fpm

# Then just run bin/console for real, hitting the live DB/search/cache:
docker exec <project>_fpm_<tag> php bin/console <command> [args...]

# e.g.
docker exec acme_fpm_8.5-24-2 php bin/console doctrine:query:sql "SELECT id, sku FROM oro_product WHERE sku = '126'"
docker exec acme_fpm_8.5-24-2 php bin/console cache:clear --no-warmup
docker exec acme_fpm_8.5-24-2 php bin/console oro:website-search:reindex --class="Oro\Bundle\ProductBundle\Entity\Product"
```

**`orodc` itself** (interactive menu, `orodc ssh`, `orodc cli ...`) works for environment
management (start/stop, db import/export, `orodc up`) but its non-interactive command-passthrough
reconstructs a shell string internally and can lose quoting on multi-word arguments — prefer
`docker exec` directly for anything with spaces in it (SQL, PHP one-liners).

**Doing real work that isn't a plain console command** (e.g. calling a domain service like a
product duplicator, which has no CLI command of its own): don't hand-roll it in raw SQL if a
proper Oro service already exists and other bundles hook into its events (pricing, SEO,
inventory, visibility, etc. all listen for e.g. product-duplicate events — skipping the service
means skipping their listeners too). Instead:
1. Add a **temporary** `#[AsCommand]` Console Command in the project's own custom bundle
   (`src/<Vendor>/Bundle/ThemeBundle/Command/...`), autowired via the bundle's `services.yml` to
   the real domain service (check its FQCN and constructor args in vendor, and note the servuce id
   e.g. `oro_product.service.duplicator` if the class itself isn't autowireable by type).
2. `docker exec ... php bin/console cache:clear --no-warmup` (registers the new command), then
   run it.
3. **Delete the command file and its services.yml entry again once done** — it's scaffolding for
   the one-off task, not a permanent addition. Clear cache once more after removing it.

**Watch for defaults that hide your result.** Oro service-layer duplication/creation often
defaults to a safe state (e.g. `ProductDuplicator` always sets the copy's status to `disabled`).
If you don't see your change on the live site afterward, check status/visibility flags before
assuming something's broken.

**Doctrine collections aren't always bidirectionally in sync in memory.** If a duplicator only
calls `$child->setParent($parent)` without also calling `$parent->addChild($child)`, then
`$parent->getChildren()` in the same request may not reflect the just-persisted child — looping
over it to remove things will silently do nothing. When in doubt, verify with a raw SQL
`SELECT` against the table afterward rather than trusting the in-memory collection.

## 3. Reindexing after a data change

Storefront-visible changes usually need a search reindex, scoped to the entity you touched
rather than a full reindex:
```bash
docker exec <fpm-container> php bin/console oro:website-search:reindex --class="Oro\Bundle\ProductBundle\Entity\Product"
```
(`oro:search:reindex` is the back-office grid index; `oro:website-search:reindex` is the
storefront one — for storefront-visible checks, you want the latter.)

## 4. Editing an image that's already been resized once (LiipImagine)

Product/category images (and placeholders like `no_image.svg`) are served through LiipImagine's
cache resolver, not the raw file — check the rendered `<img src>`/`<source srcset>`, it'll look
like `/media/cache/resolve/<filter_name>/bundles/<bundle>/.../file.svg`. That cached, resized
copy does **not** auto-regenerate when you edit the source file. If a change to an image
"isn't showing up" in the browser even after a fresh browser process and confirming the raw
source file is correct, this is almost always why. Clear it explicitly:
```bash
docker exec <fpm-container> php bin/console liip:imagine:cache:remove "bundles/<bundle>/<theme>/images/<file>.svg"
```
(Pass the same relative path the `<img>` tag's cache URL ends with, minus the filter segment.)
