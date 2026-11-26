# Backlog

Items from the base and provider specifications that are not built yet, or are built only partly. Each one says what
exists today.

| # | Item | Today | Next step |
|---|---|---|---|
| 1 | Vectorization quality | vtracer with trim, upscale, blend-aware color snapping and smoothing; polygon or spline mode; compared with its source. Wobbly edges remain when the source is tiny | Score edge fidelity, not only pixel difference; fit straight runs and arcs for geometric letterforms |
| 2 | Logo.dev brand-lookup response | The v2/brands shape is unverified, so URLs are collected generically as reference-only | Read the API reference and the self-hosting page, then map fields and allow storage if the terms permit it |
| 3 | Brandfetch Brand Search API | Not used (name → domain) | Add when no domain is known. Results must not be stored and icon URLs expire in 24 h |
| 4 | Image search API provider | Delegated to the agent's WebSearch | An optional provider for a search API with a key (e.g. a configurable `SEARCH_API_KEY` backend), still producing `register`-style third-party candidates |
| 5 | CSS / JS asset discovery | `website` reads HTML, the manifest, JSON-LD and meta tags | Parse linked stylesheets for `background-image` logos, and the `<svg><use href="sprite#logo">` sprites |
| 6 | Regional websites and social profiles | The agent finds them via web research | Accept `--corporate-domain` lists from a config file, and add a social-avatar provider where an official API exists |
| 7 | Background removal | Uniform corner-color removal only (`--remove-background`) | An edge-aware matte for gradients and photos, kept opt-in |
| 8 | Visual similarity | dHash, pixel diff, palette and aspect delta | An SSIM-like structural score, and OCR of the wordmark text against the company name |
| 9 | Monogram / initials placeholders with HTTP 200 | Caught only by visual review or `placeholderHashes` | A heuristic: a single glyph on a uniform background with ≤ 3 colors |
| 10 | AI files that are not PDF-compatible | Detected; render fails with a clear message | Document the export path (save as PDF-compatible or SVG) |
| 11 | SVG optimization | Sanitize + whitespace minify; `svgo --multipass` when installed | Numeric precision reduction, guarded by a render-diff check |
| 12 | Windows and Docker | Untested | Add a CI matrix, and a Dockerfile with librsvg, poppler, ghostscript and vtracer |
| 13 | Caching | None: each run fetches again | A per-provider cache that honors each provider's limit (Brandfetch 30 days; none for the Logo.dev CDN) |
| 14 | Font dependency in SVG | Flagged (`<text>` warning) | Offer text-to-path conversion when Inkscape is installed |
| 15 | HTML report as a shareable page | A local `report.html` with a theme switch | Optionally publish it as an artifact after the person asks |
