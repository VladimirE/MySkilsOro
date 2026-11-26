# Quality: tiers, statuses, metadata, thresholds

## Tiers (ranking order)

| Tier | Meaning | How the CLI decides |
|---|---|---|
| 1 | Verified official original vector | genuine vector SVG, `officialStatus: verified`, not extracted |
| 2 | Verified official vector extracted from PDF/EPS/AI | genuine vector, verified, `extractedFrom` set, or a PDF/AI with vector geometry |
| 3 | Third-party vector | genuine vector, not verified → `needs-review` |
| 4 | High-res official raster | width ≥ `highResLogoWidth` (favicons: ≥ 180) and not likely upscaled, verified |
| 5 | High-res third-party raster | same, not verified → `needs-review` |
| 6 | Automatically vectorized | `origin: generated` → `needs-review` |
| 7 | Low-res raster fallback | everything else that passed technical checks |

Within a tier the order is provider priority, then native over unknown over likely upscaled, then actual width.
Logos, symbols, favicons and social images are ranked in separate groups. Rejected candidates, duplicates and
`reference-only` candidates without a local file get no rank.

*Official* means the file is served from the brand's domain or a listed `--corporate-domain`, or the person
registered it as `verified`. A brand platform (Brandfetch, even a brand claimed by its owner) stays `unverified`
until it has been compared with the brand's own assets.

An 800×800 PNG never outranks a genuine 256×256 original only because it is bigger. The requested size (`?sz=256`,
`sizes="512x512"`) is recorded separately from the actual size and never used for ranking.

## Lifecycle statuses

`discovered → downloaded → analyzed → candidate | needs-review | rejected → (validated) → approved`

- `discovered`: known by URL, not fetched (also used for offline runs).
- `downloaded`: bytes in `candidates/`.
- `analyzed`: facts measured.
- `candidate`: passed the technical checks.
- `needs-review`: usable, but a person must confirm brand fidelity (tiers 3, 5, 6, and reference-only candidates).
- `rejected`: has `rejectionReasons`.
- `approved`: set only by `approve`, after a person said yes. Technical validation never sets it.

`processing` and `validated` describe outputs (`optimized/`, `favicon/`), tracked in `validation.json` and `manifest.json`.

## Metadata

Each record in `candidates.json` carries: `id`, `assetType`, `variant`, `fileName`, `localPath`, `format`,
`mimeType` (from the file signature), `fileSize`, `width`, `height`, `aspectRatio`, `classification`
(vector/raster), `isGenuineVector`, `transparency`, `palette`, `sha256`, `dhash`, `origin`
(original/generated), `status`, `validation`, `approval`, `rejectionReasons`, `notes`, `duplicateOf`, `tier`, `rank`.

`provenance` holds `providerId`, `sourceUrl`, `discoveryPageUrl`, `discoveredAt`, `officialStatus`,
`licenseStatus`, `licenseNote`, `downloadPolicy`, `cacheExpiresAt`, `sourceReliability`, the requested, original and
actual width/height, `isPlaceholder`, `isUpscaled`, `upscaleScore`, `isGenuineVector`, `httpStatus`, `priority` and
`extractedFrom`. Every value the CLI cannot measure is `null`, which means unknown.

## What each check proves

| Check | Evidence | Limit |
|---|---|---|
| Format/MIME | file signature (PNG, JPEG, GIF, BMP, TIFF, ICO, WebP, AVIF, SVG, PDF, EPS, AI) | AI is detected as PDF- or PS-based; HTML error pages are rejected |
| Genuine vector | SVG has path/shape geometry and no embedded `<image>`; a PDF/AI page converts to SVG with geometry | an SVG of traced pixels is still "vector". Visual review catches it |
| Raster in SVG | `<image href="data:image/…">` without geometry | — |
| Unsafe SVG | `<script>`, `<foreignObject>`, `on*`, `javascript:`, external `href`/`url()`/`@import`, DOCTYPE/ENTITY | the file is refused or sanitized. See security.md |
| Dimensions | decoded pixels; SVG viewBox/width/height | — |
| Transparency | real alpha below 255 somewhere | — |
| Placeholder | HTTP ≠ 200, a blank/uniform image, a known placeholder hash, a ≤16px reply to a large request | monograms and initials with HTTP 200 need visual review |
| Upscaled | mean difference after a 2× down/up round trip: < `upscaledBelow` likely upscaled, > `nativeAbove` native, else unknown | heuristic; flat-color logos can look upscaled. Reported with its score |
| Duplicates | identical sha256, or dHash distance ≤ `duplicateHashDistance` with the same classification and aspect ratio within 8% | — |
| Similarity (`compare`) | dHash distance, mean pixel difference, aspect delta, palette distance | numbers support a judgement. They are not the judgement |

## Thresholds (config `thresholds`)

| Key | Default | Use |
|---|---|---|
| `highResLogoWidth` | 512 | tier 4/5 boundary for logos |
| `upscaledBelow` / `nativeAbove` | 0.6 / 1.5 | upscale heuristic bands |
| `blankStdDev` | 2.0 | blank-image rejection |
| `duplicateHashDistance` | 6 | perceptual duplicate |
| `squareAspectMin` / `Max` | 0.8 / 1.25 | favicon source must be roughly square |
| `svgWarnBytes` | 200000 | SVG size warning |
| `paletteSize` | 6 | palette colors |
| `placeholderHashes` | [] | dHashes of known placeholder icons |

`logoWidths` (default 256, 512, 1024, 2048) are the PNG output widths.

## Output requirements checked by `validate`

- **SVG:** valid markup, a viewBox, explicit width/height (warning), no unsafe elements, no external references, no
  embedded rasters, genuine geometry, no `<text>` font dependency (warning), size (warning), renders.
- **Raster:** decodes, dimensions match the file name (`-16x16`, `apple-touch-icon` 180×180), `UPSCALED` in the name
  is flagged.
- **ICO:** contains 16, 32 and 48.
- **site.webmanifest:** valid JSON.
- **Favicon directory:** the set is complete.
