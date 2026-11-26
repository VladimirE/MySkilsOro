# Architecture

Local-first, standalone and independent of any AI agent. The CLI needs no database, backend, paid API or LLM.
External services are optional providers, and the agent adds the web research and the visual judgement.

The base specification sketched a TypeScript layout (`src/providers/*.ts`). This implementation is Python 3.9+ with
Pillow, so it runs wherever the skill runs, with no build step. The interfaces map one to one:
`BrandAssetProvider` → `providers.base.Provider`, `BrandDiscoveryContext` → `DiscoveryContext`, `AssetCandidate`
and `AssetProvenance` → the record from `store.new_candidate()`.

```
scripts/
├── brand-assets.py            entry point (drops the working directory from sys.path)
├── brandkit/
│   ├── cli.py                 commands, exit codes, human and --json output
│   ├── config.py              defaults, .brand-assets.json and --config merge, env access
│   ├── net.py                 guarded fetcher: http(s) only, public IPs only, size cap, per-host pacing, manual redirects
│   ├── imaging.py             signature sniffing, decoding (SVG via rsvg-convert, PDF via pdftocairo, EPS via gs), facts
│   ├── svgtools.py            SVG inspect / sanitize / minify / render
│   ├── store.py               project layout, candidate record, judge, deduplicate, tier and rank
│   ├── pipeline.py            acquire (respecting download policy), ICO frames, PDF→SVG, evaluate, local inputs
│   ├── processing.py          optimize, symbol, favicon, vectorize, compare, preview (all on copies)
│   ├── report.py              report.json / report.md / report.html
│   └── providers/
│       ├── __init__.py        REGISTRY, select (config + filters), run (thread pool, per-provider isolation)
│       ├── base.py            Provider, DiscoveryContext, ProviderResult
│       ├── website.py         storefront / corporate page scan
│       ├── apis.py            Brandfetch Brand API, Logo.dev API
│       ├── favicons.py        Google, DuckDuckGo
│       └── research.py        SeekLogo, Worldvectorlogo, SVG Repo, image search (delegated), Clearbit (deprecated)
└── tests/test_brandkit.py     offline unit tests
```

## Data flow

```
input (URL | domain | file | dir | PDF)
  → providers.select(config, --providers, --vector-only, --favicon-only, --official-only)
  → providers.run (concurrent; an exception becomes status "error", the others continue)
  → pipeline.acquire (download unless reference-only; inline SVG; ICO frames; PDF page → SVG)
  → pipeline.evaluate: imaging.analyze_bytes → store.judge (reject/placeholder) → deduplicate → rank
  → previews → candidates.json, sources.json → report
  → (run) best per group → processing.optimize / favicon → validate → manifest.json → report
  → human approval → approve
```

The agent's research enters through `register`, and runs the same acquire → evaluate path.

## Output layout

```
<out>/<project>/
├── original/        user-provided files, byte-for-byte
├── candidates/      every downloaded or derived candidate
├── optimized/       logo.svg, symbol.svg, logo-small.svg (vector source); logo-<w>.png, logo.png (raster source or --png)
├── favicon/         favicon.svg, favicon.ico, favicon-*.png, apple-touch-icon.png, web-app-manifest-{192,512}.png, site.webmanifest
├── previews/        <id>.png sheets (light, dark, checkerboard, 16/32px)
├── comparisons/     compare diffs and side-by-sides
├── reports/         report.html, report.json, report.md
├── sources.json     context + every provider run with status, message, duration, brandData, queries
├── candidates.json  every candidate with metadata and provenance
├── validation.json  last validation results
└── manifest.json    deliverables, limitations, selection, approval state
```

No placeholder files are written. Anything that could not be produced is listed in `manifest.json → limitations`.

## CLI contract

| Command | Purpose |
|---|---|
| `scan <url>` | website provider only |
| `research <url\|domain>` | all enabled providers; `--providers`, `--vector-only`, `--favicon-only`, `--official-only`, `--min-width` |
| `analyze <file\|dir\|image-url>` | user inputs into a project |
| `register <project> <url\|file>` | an agent- or person-found asset with its provenance |
| `vectorize <raster>` | vtracer/potrace; output is generated, needs approval |
| `optimize <file>` | vector → sanitized `logo.svg` only (`--png` adds renders, `--height` sets its intrinsic height); raster → PNG widths without upscaling |
| `symbol <logo.svg>` | the mark cut out of a vector logo into a square SVG (original shapes, needs approval) |
| `logo-small <symbol.svg>` | theme.yml `logo_small`: the square mark at 44×44 px (`--size`) |
| `favicon <file>` | the favicon set + manifest; refuses non-square sources without `--pad` |
| `validate <file\|dir>` | technical checks |
| `compare <a> <b>` | similarity numbers + diff images |
| `report <project>` | rebuild reports |
| `run <input>` | the whole pipeline up to (not including) approval |
| `approve <project> <id> --by` | record a human decision |
| `providers list\|check` | provider status / reachability |
| `doctor` | dependencies and credentials |

Shared flags: `--out`, `--json` (JSON on stdout, human text on stderr), `--config`, `--allow-private` and
`--project`. Exit codes: 0 ok, 1 done with issues, 2 usage, 3 bad input, 4 missing dependency, 5 processing error.

## Platforms

macOS (arm64/x64) and Linux (arm64/x64) are primary. Windows works wherever Python, Pillow and `rsvg-convert` are
on PATH, but it is untested. `doctor` prints install commands for every missing tool.
