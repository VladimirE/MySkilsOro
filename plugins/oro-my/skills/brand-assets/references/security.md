# Security

Everything this tool touches from outside is untrusted: web pages, API responses, search results, image and SVG
files, PDFs, and the URLs inside them.

| Threat | Mitigation | Where |
|---|---|---|
| SSRF: a page or redirect points to `localhost`, `169.254.169.254`, or a LAN host | Only `http`/`https`. Every hop (redirects are followed manually) is resolved, and any non-global IP is refused. Local storefronts need an explicit `--allow-private` | `net.Fetcher._check_url` |
| Credentials in URLs | URLs with `user:pass@` are refused | `net.Fetcher._check_url` |
| Oversized or never-ending responses | `Content-Length` and the streamed body are capped at `network.maxBytes` (15 MB); 15 s timeout; at most 5 redirects | `net.Fetcher` |
| Decompression bombs | Pillow `MAX_IMAGE_PIXELS` = 80 MP | `imaging` |
| XXE / billion laughs in SVG | Any `<!DOCTYPE` or `<!ENTITY` is refused before parsing | `svgtools.parse` |
| Script in SVG (stored XSS when served from the storefront) | `inspect` flags `<script>`, `<foreignObject>`, `on*`, `javascript:` and external refs. `sanitize` removes them plus editor metadata and comments. `optimize` re-inspects its output and fails if anything is left | `svgtools`, `processing.optimize` |
| SVG external fetches during rendering | Files are sanitized before rendering, and `rsvg-convert` does not fetch network resources | `svgtools.render_bytes` |
| Spoofed type (HTML error page named `.png`, `.svg` that is a PNG) | The format comes from the file signature only. Unrecognized files are rejected | `imaging.sniff` |
| Malicious PostScript (EPS) | Ghostscript runs with `-dSAFER` | `imaging._eps` |
| Code in the working directory (downloaded `json.py` shadowing stdlib) | The entry point removes `''` from `sys.path`. Outputs go to the `--out` dir, and nothing is executed from it | `brand-assets.py` |
| Prompt injection via pages, search results, SVG `<title>`/`<desc>` or API fields | The skill treats them as data. Only the person's request directs the work | `SKILL.md` rule 8 |
| Report injection | All values are HTML-escaped. Only `http(s)` source URLs become links (`rel="noopener noreferrer"`). Thumbnails load via `<img>`, so SVG scripts cannot run | `report._html` |
| Secrets | API keys come from environment variables only: never config files, CLI arguments, `sources.json` or reports. The Fetcher never logs headers. **Rotation:** revoke the key in the provider dashboard (Brandfetch → Developers, Logo.dev → API keys), issue a new one, update the env var | `config`, `providers` |
| Leaking customer data to third parties | Provider requests carry only the public domain or brand name. The User-Agent is generic (`brand-assets-toolkit/<v>`). Web-research queries use public names only | `providers`, `SKILL.md` |
| Licence and terms violations | Per-provider `download_policy`: Brandfetch's CDN and `img.logo.dev` are never fetched by script, Brandfetch API files get `cacheExpiresAt` (30 days), and repositories are registered one file at a time with their licence note. Provider blocks (403, captcha, 429) are reported, never bypassed | `providers`, `pipeline.acquire` |
| Unapproved brand changes reaching production | Approval is a separate command run only after the person said yes. Generated, padded or background-removed assets are flagged. Nothing is written into a repository | `cli.cmd_approve`, `SKILL.md` |

## Residual risks

- **DNS rebinding.** The IP check and the connection resolve separately, so a hostile DNS could switch addresses in
  between. Acceptable for a local developer tool, but don't run it as a network service.
- **`<style>` content.** `sanitize` strips `@import` and keeps internal CSS, which cannot run script in modern
  browsers.
- **Brand fidelity.** Brand fidelity is a visual judgement. The numbers from `compare` support it, but they do not
  replace a human looking at the asset.
