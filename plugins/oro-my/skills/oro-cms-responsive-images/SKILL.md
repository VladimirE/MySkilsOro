---
name: oro-cms-responsive-images
description: Use when a picture on an OroCommerce CMS landing page, content block, tab or blog post loads one oversized file at every width (`wysiwyg_original`, a 1–3 MB PNG), lacks WebP, has no @1x/@2x pair, does not fill its column, or jumps the layout while it loads. Measures the slot the picture really gets at every layout breakpoint, picks the smallest LiipImagine filter for @1x and @2x per tier, writes a `<picture>` with WebP sources and a single 1x PNG/JPEG fallback, makes the image 100% of its parent, and verifies the chosen file per width at device pixel ratio 1 and 2.
allowed-tools: Read, Write, Edit, Bash
---

# Responsive pictures for OroCommerce CMS content

Editors drop images into GrapesJS as `{{ wysiwyg_image(id, uuid, 'wysiwyg_original', '') }}`: one full-size
file for every screen. This skill replaces that with a picture that is exactly as wide as its parent and fetches
the smallest file that stays sharp at @1x and @2x, in WebP, with one PNG/JPEG file left for browsers without WebP.

Work on the local database first. Data files of a migration or fixture are written **once, at the end**, when the
user agrees the page is done — not on every iteration.

## The rules

1. **100% of the parent.** The `<img>` fills its container: `display:block; width:100%; height:auto`. Verify the
   computed width equals the parent's content width. If it does not, fix it where the section is styled (theme
   SCSS for a section component, the page's own CSS for a legacy page), never with an inline style. Watch for a
   legacy `picture{display:contents}` rule: the `<img>` then sizes against the picture's parent.
2. **Tiers come from measurement, not guesses.** The slot width changes at the layout's own breakpoints (grid
   column count, gaps, gutters). Measure, find where the width jumps, and make one tier per band.
3. **@1x = the smallest filter at least as wide as the widest slot in the band; @2x = the smallest filter at
   least twice that.** A filter that is a few percent narrower than the slot (e.g. 480 for 489 px) is acceptable
   only when the user agrees; say so when you choose it.
4. **Filters never upscale.** `downscale: { max: [N, 8000] }` returns the original for a source narrower than N.
   Two tiers whose @2x both exceed the source width serve the same file — say so instead of pretending the larger
   one is sharper.
5. **WebP for every tier, fallback 1x only.** Every current browser decodes WebP, so the PNG/JPEG fallback is for
   old browsers only: no `2x`, no phone-only fallback sources. Keep at most one fallback `<source>` for a band
   whose slot is clearly smaller than the default (e.g. three columns on a tablet), plus the `<img src>` for the
   default tier. No `srcset` on the `<img>`.
6. **No layout shift.** `width` and `height` on `<img>` are the source's intrinsic pixels (they give the aspect
   ratio; CSS sets the rendered size).
7. **Loading.** `loading="lazy"` below the fold. The first visible hero picture: no `loading`, plus
   `fetchpriority="high"`.
8. **Meaningful `alt`.** Replace file-name alts (`Image_Hero2`, `BannerNoGradient`) with what the picture
   shows; empty `alt=""` only for decoration.
9. **Keep the uuid.** The second `wysiwyg_image()` argument names this usage's file; keep the uuid the row
   already has so the stored file is reused.

## Steps

### 1. Discover the filters

Read the project's LiipImagine CMS filters — never assume them:

```bash
grep -rn -A2 "cms_image_[0-9a-z_]*:" src/*/Bundle/*/Resources/config/oro/app.yml
```

Typical set: `cms_image_320 / 480 / 640 / 800 / 960 / 1080 / 1280 / 1600 / 1920 / 2160 / 2560`
(`downscale` only). Note any `thumbnail ... outbound` filters: they crop, use them only when the slot has a fixed
aspect ratio.

### 2. Measure the slot

Open the page with `playwright-cli` (see `/oro-my:orodc-access`) and run `scripts/measure-slots.sh`:

```bash
bash <skill-dir>/scripts/measure-slots.sh <session> <url> '<css selector of the img>'
```

It prints the rendered width × height of every matching image at a ladder of viewport widths
(2560 … 320), plus the intrinsic size of the current file. Then bisect around every jump to find the exact
breakpoint (the page CSS usually names it: `grep -o '@media[^{]*' ` on the row's `content_style`, or the theme's
`breakpoint()` names).

Write the bands down as a table: `viewport range → slot width range`.

### 3. Pick filters per band

For each band: @1x = smallest filter ≥ max slot width; @2x = smallest filter ≥ 2 × max slot width (capped by
the source width, rule 4). If one band spans a large range (e.g. 449–668 px in a single-column phone/tablet
band), split it where a smaller filter stops being wide enough (`max-width: 672px` → 640, then 800 up to the
next breakpoint).

### 4. Write the markup

Generate it with `scripts/build-picture.py` (prints the `<picture>`; nothing is written):

```bash
python3 -I <skill-dir>/scripts/build-picture.py \
  --asset "%asset:Image_Hero2.png|1234567%" --uuid 3f2b6c1e-8d4a-4b7e-9c21-5a6f0e7d9b10 \
  --tier "(max-width: 480px)=cms_image_480,cms_image_960" \
  --tier "(max-width: 672px)=cms_image_640,cms_image_1280" \
  --tier "(max-width: 700px)=cms_image_800,cms_image_1600" \
  --tier "(max-width: 1099px)=cms_image_320,cms_image_640" \
  --tier "default=cms_image_480,cms_image_960" \
  --fallback "(max-width: 1099px)" \
  --width 1000 --height 743 --alt "Blue steel storage cabinets in a workshop" --lazy
```

- `--asset` is either a literal digital asset id (`1234`) for a direct DB edit, or the
  `%asset:<original file name>|<bytes>%` placeholder a content fixture resolves (take name and size from
  `oro_attachment_file` of the asset's source file **on production**).
- Keep the picture's and img's existing `id` attributes (`--picture-id`, `--img-id`) so the row's CSS still
  applies.
- Order matters: sources are matched top-down, so list media queries from the narrowest band up and the
  default (no `media`) last.

Result shape:

```html
<picture>
  <source media="(max-width: 480px)" srcset="…480.webp 1x, …960.webp 2x" type="image/webp">
  …one WebP source per band…
  <source srcset="…480.webp 1x, …960.webp 2x" type="image/webp">
  <source media="(max-width: 1099px)" srcset="…320.png">
  <img src="…480.png" alt="…" loading="lazy" width="1000" height="743">
</picture>
```

### 5. Apply locally

Edit the row on the local database (page `oro_cms_page.content`, content block variant, tabbed item, blog post
localized value). A direct SQL write must contain resolved asset ids, never `%asset:…%` placeholders — the
page then fails with "Could not render content" in `var/logs/dev.log`. Saving through the entity manager (a
fixture, the back-office form) also creates the uuid's file; a raw SQL edit does not, so reuse existing uuids.

The WYSIWYG validator accepts `loading`/`fetchpriority`/`width`/`height` on `<img>` and `media`/`type` on
`<source>`, but rejects `loading` on `<iframe>`.

### 6. Verify

For every band, at DPR 1 and DPR 2, check which filter the browser actually fetched, that it is WebP, and that
every picture loaded. DPR 2 needs a config file:

```bash
echo '{"browser":{"contextOptions":{"deviceScaleFactor":2}}}' > /tmp/dpr2.json
playwright-cli -s=dpr2 open about:blank --config /tmp/dpr2.json
```

Then per width: `resize`, `goto`, and evaluate the image's `currentSrc` — the filter is the path segment after
`/filter/`. Also check:

- rendered width == parent content width (rule 1);
- `naturalWidth` is **not** the file width when the source uses `w` descriptors; with `x` descriptors it is the
  file width ÷ density. Read the file width from the filter output, not from `naturalWidth`;
- the console shows no 404 for `/media/cache/…` (a missing stored file locally means the attachment exists in the
  DB but not in `var/data/attachments/`).

### 7. Ship (only when the user says the page is done)

Write the final content into the project's content fixture data (placeholders, not literal ids), recompute the
entry's recorded hash with the fixture's own hash function, and re-run the fixture's shipped-data test.

## Gotchas

- A stale tab keeps the old picture: reload or reopen the session before judging.
- A page edited through a CMS fixture can stay untouched on a second run if the fixture compares a hash that
  ignores link origins or asset ids; edit the local row directly while iterating.
- Production may cache filter output under a different filter hash; the local `media/cache` hash does not have
  to match production's.
