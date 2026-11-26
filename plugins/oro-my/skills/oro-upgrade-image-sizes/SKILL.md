---
name: oro-upgrade-image-sizes
description: Use before an OroCommerce upgrade goes live (5.x/6.x → 7.0, or any theme rebuild) to decide which product and storefront image sizes must be regenerated, instead of running a full `product:image:resize-all --force`. Compares every LiipImagine filter a page uses on the current production site with the upgraded site — stored file size, rendered size and the config hash in the `/media/cache/attachment/filter/<filter>/<hash>/` URL — prints a per-page decision table (same hash = stored files reused, different = new files), and the exact server commands that pre-warm only the changed product sizes. Triggers: "do we need to regenerate images", "image sizes after upgrade", "resize-all before go-live", "which image filters changed".
allowed-tools: Read, Write, Bash, Skill
---

# Which image sizes change with the upgrade

A filtered image is stored at `/media/cache/attachment/filter/<filter>/<md5 of the filter config>/<file id>/<file>`.
OroCommerce builds that hash in `AttachmentHashProvider::getFilterConfigHash()` from the filter config (theme
`images.yml` dimensions, quality, post-processing, metadata and format). **Same hash on both sides = the upgraded
site reads the files production already stored. Different hash = a new URL with nothing stored yet.** Only the
second group needs a pre-warm, and only product images have a bulk command for it.

The hash is the evidence; the configured width × height only explains it. A filter can keep its size and still get
a new hash (a `background` option, a quality change), and the other way round is impossible.

Reference run: a 5.1 → 7.0 upgrade (theme `<old>` → `<new>`: 4 of 6 product sizes changed, `product_original` with the
watermark and `product_small` kept their hash — no `--force`, no full regeneration).

## Rules

1. **Collect, don't compute.** Read the hashes from rendered pages on both sides. A CLI-computed hash can differ from
   the served one (the current theme decides the dimensions; with several themes the last one loaded wins).
2. **Same data on both sides.** The upgraded site must run on a recent production dump: post-processing turns on
   when the system config `oro_attachment.png_quality` / `jpeg_quality` differ from the defaults (100 / 85), and
   `webp_quality` changes every WebP hash. They live in the database — compare them on both sides (on production ask
   for the values, or read them in System Configuration → General Setup → Upload Settings):
   ```sql
   SELECT name, text_value FROM oro_config_value WHERE section = 'oro_attachment' ORDER BY name;
   ```
   The WebP strategy is app config, not system config: `<console> debug:config oro_attachment webp_strategy`.

3. **Every format.** A filter has one hash per format (`webp`, `jpg`, `png`). A page usually references WebP in
   `<source>` and the original format in `<img>`; both are collected. A format only the new site serves (WebP turned
   on with the upgrade) is new for every image.
4. **Same pages, same width, per theme.** Use the same page labels and viewport (desktop 1440 by default) on both
   sides. On a multi-website project with different themes, collect each website separately — each theme has its own
   hashes.
5. **Production is read-only.** The collector only loads the page and GETs URLs the page already references. Never
   log in to production, place orders or change data there.
6. **No `--force`.** It re-renders the sizes whose hash did not change and are already stored — the expensive part
   (`product_original` re-encodes every full-size image with the watermark).

## Steps

### 1. Pick the pages

One page per image use, the same paths on both sides:

| Label | Page | Typical filters |
|---|---|---|
| Home | `/` | `original` (slider), `category_*`, `wysiwyg_original`, `product_large` (product segments) |
| Product listing | a category with products | `product_medium` (and `product_large` in the gallery view) |
| Product page | a product with several images | `product_gallery_main`, `product_gallery_popup` (in data attributes), `product_small` (thumbnails), `product_large` (related products) |
| Search results | `/product/search?search=<term>` | same as the listing |
| CMS / landing page | a page with WYSIWYG images | `wysiwyg_original`, `cms_image_*` |

Pick a product with images (several, for the gallery). Ask the user for the production domain and the page paths if
the project does not name them.

### 2. Collect on both sides

The collector needs `playwright-cli` (see `/oro-my:orodc-access`, or `orocommerce-testing:test-in-browser`):

```bash
S=<skill-dir>/scripts
# one .jsonl per side, one line per page
bash $S/collect-image-urls.sh prod "Home"            https://<prod-domain>/                  >> before.jsonl
bash $S/collect-image-urls.sh prod "Product listing" https://<prod-domain>/<category-path>     >> before.jsonl
bash $S/collect-image-urls.sh prod "Product page"    https://<prod-domain>/<product-path>      >> before.jsonl
bash $S/collect-image-urls.sh new  "Home"            https://<local-domain>/                 >> after.jsonl
...
```

Each line holds, per filter and format: the hashes, the stored file size, the largest rendered size and how often the
page references it. Keep both files in the scratchpad or the ticket folder; they are the evidence for the table.

If a page needs a login on the new side (a B2B storefront that hides prices or products from guests), use the project's
test buyer (credentials kept outside the repository) locally; on production use only pages a guest can see.

### 3. Read the configs that explain the result

For each filter that changed, name the config on both sides, so the table can say why:

- **Before:** the production theme's `Resources/views/layouts/<theme>/config/images.yml` (from the production branch:
  `git show <prod-branch>:<path>`) on top of the old vendor `default` theme's `images.yml` (the old version's
  `oro/commerce` `ProductBundle/Resources/views/layouts/default/config/images.yml`).
- **After:** the new theme chain's `images.yml` files (`grep -rln "dimensions:" src/*/*/*/Resources/views/layouts/*/config/images.yml`)
  on top of `vendor/oro/commerce/src/Oro/Bundle/ProductBundle/Resources/views/layouts/default/config/images.yml`.

A theme without its own `images.yml` takes its parent's dimensions.

### 4. Build the table and the commands

```bash
python3 -I <skill-dir>/scripts/compare-image-filters.py \
  --before before.jsonl --after after.jsonl \
  --before-name "Production (5.1, theme <old>)" --after-name "7.0 (theme <new>)" \
  [--website-id 1 --website-id 34]    # EE, one theme per website: one run per website
  [--console "bin/console"]           # OroCloud: --console "orocloud-cli app:console" and quote each command
```

It prints the Markdown table (page, filter, file → shown before and after, hash per format, regenerate?), the list
of unchanged filters, and one `product:image:resize-all --dimension=…` command with only the changed product
filters. `--product-filter` overrides the default "every `product_*` filter" when the project adds its own product
dimensions; take them from the `types:` section of the effective `images.yml`.

Check the command on the new code before handing it over:

```bash
<console> product:image:resize-all --help    # --dimension exists; --website-id only in Enterprise (MultiWebsiteBundle)
```

### 5. Write the result

Report in this shape: a one-paragraph summary (how many sizes changed), how the check was done, the table
(**Yes** rows bold), what it means, and the commands. Always add these notes to the commands:

- The run only pre-warms the cache; nothing depends on it. A missing size is rendered on its first request, so
  skipping it only makes the first visitor of each product page wait.
- It is queued: `resize-all` sends one message per product image to the `oro.default` queue, which every other
  background job shares. Add consumers on the job nodes while it runs, or run it off-peak.
- Ask the host (OroCloud) whether `ORO_PNGQUANT_BINARY` / `ORO_JPEGOPTIM_BINARY` are set: then every PNG/JPEG also goes
  through pngquant/jpegoptim, which multiplies the run time. Say what share of the originals are PNG if you can query
  it (`oro_attachment_file.mime_type` of product images).
- Non-product filters that changed (`category_*`, `wysiwyg_original`, `cms_image_*`, `original`) have no bulk command;
  they render on first request.
- Never `--force` (rule 6).

Write the report to the ticket only after the user confirms the exact text.

## Gotchas

- `naturalWidth` of an `<img>` with an `x`-descriptor `srcset` is the file width ÷ density; the collector reads it from
  the rendered `<img>`, so cross-check a surprising size by opening the URL alone.
- A filter with several hashes on one page means two themes or two configs are in play (a CMS block cached from
  another theme, a widget rendered under another theme). Find out which before deciding.
- The collected file size comes from the first image of that filter on the page; filters with `auto` width or height
  (`scale`) give a different size per image. The hash, not the size, decides.
- Locally, a size that is not stored yet is generated on the first request, so the local "after" always shows the new
  size. That is expected; it is exactly what production will do after go-live.
- A different `oro_attachment.*_quality` locally (a dev change, an old dump) makes every hash "different". Rule 2
  first, then the table.
