"""brand-assets command line: find first, vectorize last.

Exit codes: 0 done; 1 done with issues (failed providers, nothing usable, validation failures);
2 usage error; 3 invalid or unsupported input; 4 missing dependency; 5 processing error.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import urllib.parse
from pathlib import Path

from . import config, imaging, pipeline, processing, providers, report, store, svgtools
from .net import Fetcher

EXIT_OK, EXIT_ISSUES, EXIT_USAGE, EXIT_INPUT, EXIT_DEPENDENCY, EXIT_PROCESSING = 0, 1, 2, 3, 4, 5


class Out:
    def __init__(self, as_json: bool) -> None:
        self.as_json = as_json

    def say(self, text: str = '') -> None:
        print(text, file=sys.stderr if self.as_json else sys.stdout)

    def result(self, data) -> None:
        if self.as_json:
            print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _fetcher(cfg: dict, args) -> Fetcher:
    n = cfg['network']
    return Fetcher(timeout=n['timeoutSeconds'], max_bytes=n['maxBytes'], host_delay=n['perHostDelaySeconds'],
                   user_agent=n['userAgent'], allow_private=args.allow_private)


def _target(raw: str) -> dict:
    """URL, bare domain or local path."""
    path = Path(raw).expanduser()
    if path.exists():
        return {'kind': 'path', 'path': path}
    if re.match(r'^https?://', raw, re.I):
        host = (urllib.parse.urlsplit(raw).hostname or '').lower()
        return {'kind': 'url', 'url': raw, 'domain': re.sub(r'^www\.', '', host)}
    if re.match(r'^[a-z0-9.-]+\.[a-z]{2,}$', raw, re.I):
        return {'kind': 'domain', 'domain': re.sub(r'^www\.', '', raw.lower())}
    raise SystemExit(f'{raw!r} is not an existing path, an http(s) URL or a domain')


# ---------------------------------------------------------------- discovery

def cmd_research(args, cfg, out: Out, only_website: bool = False) -> int:
    t = _target(args.target)
    if t['kind'] == 'path':
        out.say('research takes a URL or domain; use `analyze` for local files')
        return EXIT_USAGE
    ctx = providers.DiscoveryContext(domain=t.get('domain'), company_name=args.name, storefront_url=t.get('url'),
                                     corporate_domains=args.corporate_domain or [], alternative_names=args.alt_name or [],
                                     asset_types=('favicon',) if getattr(args, 'favicon_only', False) else ('logo', 'symbol', 'favicon'))
    only = ['website'] if only_website else (args.providers.split(',') if args.providers else None)
    if getattr(args, 'official_only', False):
        only = ['website']
    chosen, skipped = providers.select(cfg, only, getattr(args, 'vector_only', False), getattr(args, 'favicon_only', False))
    project = store.Project.open(args.out, args.project or ctx.domain or 'brand')
    fetcher = _fetcher(cfg, args)
    out.say(f'project: {project.root}')
    out.say('providers: ' + ', '.join(p.id for p in chosen))
    results = providers.run(chosen, ctx, fetcher, cfg) + skipped
    new = []
    for res in results:
        for cand in res.candidates:
            new += pipeline.acquire(cand, project, fetcher)
    cands = pipeline.merge(project.candidates, new)
    pipeline.evaluate(cands, project, cfg)
    _post_filters(cands, args, cfg)
    _previews(cands, project)
    project.save_candidates(cands)
    run = {'at': store.now(), 'command': 'scan' if only_website else 'research', 'target': args.target, 'providers': [
        {'providerId': r.provider_id, 'target': args.target, 'status': r.status, 'candidates': len(r.candidates), 'message': r.message,
         'durationMs': r.duration_ms, 'brandData': r.brand_data, 'queries': r.queries} for r in results]}
    sources = project.sources
    sources['context'] = {'domain': ctx.domain, 'companyName': ctx.company_name, 'storefrontUrl': ctx.storefront_url,
                          'corporateDomains': ctx.corporate_domains, 'alternativeNames': ctx.alternative_names}
    sources.setdefault('runs', []).append(run)
    project.save_sources(sources)
    report.write(project)
    _print_summary(out, run, cands)
    out.result({'project': str(project.root), 'run': run, 'selection': report.build(project)['selection']})
    failed = [r for r in results if r.status in ('error', 'unavailable', 'blocked')]
    usable = any(c.get('rank') for c in cands)
    return EXIT_ISSUES if failed or not usable else EXIT_OK


def _post_filters(cands: list, args, cfg) -> None:
    min_w = getattr(args, 'min_width', None)
    for c in cands:
        if c['status'] == 'rejected':
            continue
        if getattr(args, 'official_only', False) and c['provenance']['officialStatus'] != 'verified':
            c['status'] = 'rejected'
            c['rejectionReasons'].append('--official-only: source not on an official domain')
        elif getattr(args, 'vector_only', False) and not c.get('isGenuineVector'):
            c['status'] = 'rejected'
            c['rejectionReasons'].append('--vector-only: not a genuine vector')
        elif min_w and c.get('classification') == 'raster' and (c.get('width') or 0) < min_w:
            c['status'] = 'rejected'
            c['rejectionReasons'].append(f'--min-width {min_w}: actual width {c.get("width")}')
    store.rank(cands, cfg['thresholds'])


def _previews(cands: list, project: store.Project) -> None:
    for c in cands:
        if c.get('localPath') and c['status'] != 'rejected' and not c.get('previewPath'):
            try:
                path = processing.preview(project.root / c['localPath'], project.root / 'previews' / f'{c["id"]}.png')
                c['previewPath'] = project.rel(path)
            except Exception as err:
                c['notes'].append(f'no preview: {err}')


def _print_summary(out: Out, run: dict, cands: list) -> None:
    out.say('\nprovider status:')
    for r in run['providers']:
        out.say(f'  {r["providerId"]:<18} {r["status"]:<20} {r["candidates"]:>3}  {r["message"] or ""}')
        for q in (r.get('queries') or [])[:4]:
            out.say(f'      query: {q}')
    groups: dict = {}
    for c in cands:
        if c.get('rank'):
            groups.setdefault(c['rankGroup'], []).append(c)
    for g, items in groups.items():
        out.say(f'\n{g}:')
        for c in sorted(items, key=lambda c: c['rank'])[:5]:
            p = c['provenance']
            out.say(f'  #{c["rank"]} {c["id"]} tier {c["tier"]} {c.get("format")} {c.get("width")}x{c.get("height")} '
                    f'{p["providerId"]} official={p["officialStatus"]} status={c["status"]}  {c.get("localPath")}')
    rejected = sum(1 for c in cands if c['status'] == 'rejected')
    out.say(f'\n{len(cands)} candidates, {rejected} rejected.')


def cmd_analyze(args, cfg, out: Out) -> int:
    t = _target(args.input)
    if t['kind'] != 'path':
        project = store.Project.open(args.out, args.project or t['domain'])
        cand = store.new_candidate(provider_id='user', source_url=t.get('url') or f'https://{t["domain"]}',
                                   asset_type=args.type, officialStatus=args.official, sourceReliability='user-provided')
        new = pipeline.acquire(cand, project, _fetcher(cfg, args))
    else:
        project = store.Project.open(args.out, args.project or t['path'].stem)
        new = []
        for f in pipeline.local_inputs(t['path']):
            new += pipeline.add_local(f, project, args.type, args.official)
    if not new:
        out.say('no supported files found')
        return EXIT_INPUT
    cands = pipeline.merge(project.candidates, new)
    pipeline.evaluate(cands, project, cfg)
    _previews(cands, project)
    project.save_candidates(cands)
    report.write(project)
    for c in new:
        out.say(f'{c["id"]} {c.get("format")} {c.get("width")}x{c.get("height")} vector={c.get("isGenuineVector")} '
                f'transparent={c.get("transparency")} upscaled={c["provenance"].get("isUpscaled")} status={c["status"]} '
                + ('; '.join(c['rejectionReasons'] + c['notes'])))
    out.result({'project': str(project.root), 'candidates': new})
    return EXIT_INPUT if all(c['status'] == 'rejected' for c in new) else EXIT_OK


def cmd_register(args, cfg, out: Out) -> int:
    """A URL or file found by web research or by hand, with its provenance as the agent recorded it."""
    project = store.Project.at(args.project)
    t = _target(args.source)
    extra = dict(discoveryPageUrl=args.page, officialStatus=args.official, licenseStatus=args.license,
                 licenseNote=args.license_note, downloadPolicy=args.download_policy,
                 sourceReliability=args.reliability or ('repository' if args.provider in ('seeklogo', 'worldvectorlogo', 'svgrepo') else 'manual'),
                 priority=cfg['providers'].get(args.provider, {}).get('priority', 0))
    if t['kind'] == 'path':
        new = pipeline.add_local(t['path'], project, args.type, args.official, **{k: v for k, v in extra.items() if k != 'officialStatus'})
        for c in new:
            c['provenance']['providerId'] = args.provider
    else:
        url = t.get('url') or args.source
        known = next((c for c in project.candidates if c['provenance']['sourceUrl'] == url), None)
        if known:
            out.say(f'already recorded as {known["id"]} (provider {known["provenance"]["providerId"]}, status {known["status"]}, '
                    f'tier {known.get("tier")}, rank {known.get("rank")})')
            out.result({'registered': [], 'existing': known})
            return EXIT_OK
        cand = store.new_candidate(provider_id=args.provider, source_url=url, asset_type=args.type, **extra)
        new = pipeline.acquire(cand, project, _fetcher(cfg, args))
    cands = pipeline.merge(project.candidates, new)
    pipeline.evaluate(cands, project, cfg)
    _previews(cands, project)
    project.save_candidates(cands)
    report.write(project)
    for c in new:
        out.say(f'registered {c["id"]}: status={c["status"]} tier={c.get("tier")} rank={c.get("rank")} '
                + '; '.join(c['rejectionReasons']))
    out.result({'registered': new})
    return EXIT_OK if any(c['status'] != 'rejected' for c in new) else EXIT_INPUT


# ---------------------------------------------------------------- processing

def _project_or_dir(args, default_name: str) -> Path:
    return Path(args.dest) if getattr(args, 'dest', None) else Path(args.out) / store.slug(default_name)


def cmd_optimize(args, cfg, out: Out) -> int:
    src = Path(args.input)
    dest = _project_or_dir(args, src.stem) / 'optimized' if not args.dest else Path(args.dest)
    widths = [int(w) for w in args.widths.split(',')] if args.widths else cfg['logoWidths']
    res = processing.optimize(src, dest, widths, args.remove_background, args.allow_upscale, png=args.png)
    if args.height and (dest / 'logo.svg').exists():
        sized = processing.sized_svg(dest / 'logo.svg', dest / 'logo.svg', args.height)
        out.say(f'logo.svg intrinsic size {sized["width"]}x{sized["height"]}')
    for o in res['outputs']:
        out.say(f'wrote {dest / o["file"]} ({o["origin"]})')
    for s in res['skipped']:
        out.say(f'skipped {s["width"]}px: {s["reason"]}')
    for w in res['warnings']:
        out.say(f'warning: {w}')
    out.result(res)
    return EXIT_OK


def cmd_symbol(args, cfg, out: Out) -> int:
    src = Path(args.input)
    dest = Path(args.dest) if args.dest else _project_or_dir(args, src.stem) / 'optimized' / 'symbol.svg'
    res = processing.symbol(src, dest, args.pick, args.margin)
    out.say(f'wrote {dest}: {res["pick"]} mark, viewBox {res["viewBox"]}, {res["geometryKept"]} shapes kept, '
            f'{res["geometryRemoved"]} removed')
    for w in res['warnings']:
        out.say(f'warning: {w}')
    out.result(res)
    return EXIT_OK


def cmd_logo_small(args, cfg, out: Out) -> int:
    """theme.yml logo_small: the square brand mark at 44x44 px, as the Oro 7.0 default theme sizes it."""
    src = Path(args.input)
    dest = Path(args.dest) if args.dest else _project_or_dir(args, src.stem) / 'optimized' / 'logo-small.svg'
    res = processing.sized_svg(src, dest, args.size, square=True)
    out.say(f'wrote {dest}: {res["width"]}x{res["height"]}')
    out.result(res)
    return EXIT_OK


def cmd_header_fit(args, cfg, out: Out) -> int:
    res = processing.header_fit(Path(args.input), args.logo_height, args.padding, args.background)
    out.say(f'image {res["imageWidth"]}x{args.logo_height:g} -> $logo-width: {res["logoWidth"]}px')
    if res['contrast']:
        out.say('contrast on ' + args.background + ': ' + ', '.join(f'{k} {v}:1' for k, v in res['contrast'].items()))
    for issue in res['issues']:
        out.say(f'problem: {issue}')
    out.result(res)
    return EXIT_ISSUES if res['issues'] else EXIT_OK


def cmd_favicon(args, cfg, out: Out) -> int:
    src = Path(args.input)
    dest = Path(args.dest) if args.dest else _project_or_dir(args, src.stem) / 'favicon'
    res = processing.favicon(src, dest, cfg['thresholds'], args.pad, args.allow_upscale, args.name or src.stem, args.theme_color,
                             args.touch_background)
    for o in res['outputs']:
        out.say(f'wrote {dest / o["file"]} ({o["origin"]})')
    for s in res['skipped']:
        out.say(f'skipped {s["file"]}: {s["reason"]}')
    for w in res['warnings']:
        out.say(f'warning: {w}')
    out.result(res)
    return EXIT_ISSUES if res['skipped'] else EXIT_OK


def cmd_vectorize(args, cfg, out: Out) -> int:
    src = Path(args.input)
    dest = Path(args.dest) if args.dest else _project_or_dir(args, src.stem) / 'candidates' / f'{src.stem}-vectorized.svg'
    dest.parent.mkdir(parents=True, exist_ok=True)
    res = processing.vectorize(src, dest, args.engine, args.colors, smooth=args.smooth, mode=args.mode)
    c = res['comparison']
    c.pop('_diff', None)
    out.say(f'wrote {dest} with {res["engine"]}: hash distance {c["hashDistance"]}, mean pixel diff {c["meanPixelDifference"]}, '
            f'palette distance {c["paletteDistance"]}')
    for w in res['warnings']:
        out.say(f'warning: {w}')
    out.result(res)
    return EXIT_OK


def cmd_compare(args, cfg, out: Out) -> int:
    dest = Path(args.dest) if args.dest else Path(args.out) / 'comparisons'
    res = processing.compare(Path(args.original), Path(args.candidate), dest)
    out.say(f'hash distance {res["hashDistance"]}/64 · mean pixel diff {res["meanPixelDifference"]} · '
            f'aspect delta {res["aspectRatioDelta"]:.1%} · palette distance {res["paletteDistance"]}')
    out.say(f'diff: {res["diffImage"]}\nside by side: {res["sideBySide"]}')
    out.result(res)
    return EXIT_OK


def validate_file(path: Path, cfg: dict) -> dict:
    data = path.read_bytes()
    fmt = imaging.sniff(data)
    checks = []
    add = lambda name, ok, detail=None, level='error': checks.append({'check': name, 'ok': ok, 'detail': detail, 'level': level})  # noqa: E731
    expected = path.suffix.lower().lstrip('.').replace('jpg', 'jpeg')
    add('recognized format', fmt is not None, fmt)
    if fmt and expected in imaging.MIME and expected != fmt:
        add('extension matches content', False, f'.{expected} file holds {fmt}')
    if fmt == 'svg':
        try:
            info = svgtools.inspect(data)
            add('valid SVG markup', True)
            add('viewBox present', info['hasViewBox'], info['viewBox'])
            add('explicit width/height', info['hasExplicitSize'], level='warning')
            add('no scripts or unsafe elements', not info['unsafe'], ', '.join(info['unsafe']) or None)
            add('no external references', not info['externalReferences'], ', '.join(info['externalReferences'][:3]) or None)
            add('no embedded raster images', info['embeddedRasterImages'] == 0, info['embeddedRasterImages'] or None)
            add('genuine vector geometry', info['isGenuineVector'])
            add('no dependency on installed fonts', not info['dependsOnFonts'], f'{info["textElements"]} <text>' if info['dependsOnFonts'] else None, 'warning')
            add('file size', len(data) <= cfg['thresholds']['svgWarnBytes'], f'{len(data)} bytes', 'warning')
            svgtools.render_bytes(data, 64)
            add('renders', True)
        except (svgtools.SvgError, Exception) as err:
            add('valid SVG markup', False, str(err))
    elif fmt:
        try:
            img = imaging.open_raster(data, fmt)
            add('decodes', True, f'{img.size[0]}x{img.size[1]}')
            m = re.search(r'(\d+)x(\d+)', path.name)
            if m:
                add('dimensions match name', (int(m.group(1)), int(m.group(2))) == img.size, f'{img.size[0]}x{img.size[1]}')
            if path.name == 'apple-touch-icon.png':
                add('dimensions 180x180', img.size == (180, 180), f'{img.size[0]}x{img.size[1]}')
            if 'UPSCALED' in path.name:
                add('not upscaled', False, 'file is explicitly upscaled', 'warning')
            if fmt == 'ico':
                sizes = [tuple(s) for s in imaging.ico_sizes(data)]
                add('ICO holds 16, 32, 48', all((s, s) in sizes for s in (16, 32, 48)), ', '.join(f'{w}' for w, _ in sizes))
        except Exception as err:
            add('decodes', False, str(err))
    if path.name == 'site.webmanifest':
        try:
            json.loads(data)
            checks = [{'check': 'valid JSON', 'ok': True, 'detail': None, 'level': 'error'}]
        except json.JSONDecodeError as err:
            checks = [{'check': 'valid JSON', 'ok': False, 'detail': str(err), 'level': 'error'}]
    return {'file': str(path), 'format': fmt, 'checks': checks,
            'passed': all(c['ok'] for c in checks if c['level'] == 'error')}


def validate_target(target: Path, cfg: dict) -> list:
    files = sorted(p for p in target.rglob('*') if p.is_file() and not p.name.startswith('.')) if target.is_dir() else [target]
    files = [f for f in files if f.suffix.lower() in pipeline.LOCAL_EXTS or f.name == 'site.webmanifest']
    results = [validate_file(f, cfg) for f in files]
    if target.is_dir() and (target / 'favicon-16x16.png').exists() or target.name == 'favicon':
        names = {f.name for f in files}
        missing = [n for n, _ in processing.FAVICON_PNGS if n not in names] + [n for n in ('favicon.ico', 'site.webmanifest') if n not in names]
        results.append({'file': str(target), 'format': 'favicon-set', 'passed': not missing,
                        'checks': [{'check': 'favicon set complete', 'ok': not missing, 'detail': ', '.join(missing) or None, 'level': 'error'}]})
    return results


def cmd_validate(args, cfg, out: Out) -> int:
    target = Path(args.input)
    results = validate_target(target, cfg)
    for r in results:
        bad = [c for c in r['checks'] if not c['ok']]
        out.say(f'{"PASS" if r["passed"] else "FAIL"} {r["file"]}' + ''.join(f'\n    {c["level"]}: {c["check"]} — {c["detail"]}' for c in bad))
    project_root = next((p for p in [target, *target.parents] if (p / 'candidates.json').is_file()), None)
    if project_root:
        store.Project(project_root).save_validation({'validatedAt': store.now(), 'results': results})
    out.result(results)
    return EXIT_OK if all(r['passed'] for r in results) else EXIT_ISSUES


# ---------------------------------------------------------------- project-level

def cmd_report(args, cfg, out: Out) -> int:
    project = store.Project.at(args.project)
    cands = project.candidates
    _previews(cands, project)
    project.save_candidates(cands)
    paths = report.write(project)
    out.say('\n'.join(f'{k}: {v}' for k, v in paths.items()))
    out.result(paths)
    return EXIT_OK


def cmd_reject(args, cfg, out: Out) -> int:
    """Records a review verdict the CLI cannot measure (wrong brand, banner, outdated mark, default icon)."""
    project = store.Project.at(args.project)
    cands = project.candidates
    cand = next((c for c in cands if c['id'] == args.id), None)
    if not cand:
        out.say(f'no candidate {args.id}')
        return EXIT_USAGE
    cand['status'] = 'rejected'
    cand['rejectionReasons'].append(f'review: {args.reason}' + (f' ({args.by})' if args.by else ''))
    cand['validation']['visual'] = 'rejected'
    store.deduplicate(cands, cfg['thresholds'])
    store.rank(cands, cfg['thresholds'])
    project.save_candidates(cands)
    report.write(project)
    out.say(f'{args.id}: rejected — {args.reason}')
    out.result(cand)
    return EXIT_OK


def cmd_approve(args, cfg, out: Out) -> int:
    """Records a human decision. The agent runs this only after the person said yes to this exact asset."""
    project = store.Project.at(args.project)
    cands = project.candidates
    cand = next((c for c in cands if c['id'] == args.id), None)
    if not cand:
        out.say(f'no candidate {args.id}')
        return EXIT_USAGE
    if cand['status'] == 'rejected' and not args.force:
        out.say(f'{args.id} was rejected ({"; ".join(cand["rejectionReasons"])}); pass --force to approve anyway')
        return EXIT_USAGE
    cand['approval'] = {'status': 'approved' if not args.revoke else 'pending', 'by': args.by, 'at': store.now(), 'note': args.note}
    cand['status'] = 'approved' if not args.revoke else 'needs-review'
    project.save_candidates(cands)
    report.write(project)
    out.say(f'{args.id}: {cand["approval"]["status"]} by {args.by}')
    out.result(cand['approval'])
    return EXIT_OK


def cmd_run(args, cfg, out: Out) -> int:
    """Discover (or analyze), pick the best per group, optimize, build favicons, validate, report. Never approves."""
    t = _target(args.input)
    args.target = args.input
    code = cmd_research(args, cfg, out) if t['kind'] != 'path' else cmd_analyze(args, cfg, out)
    name = args.project or (t.get('domain') if t['kind'] != 'path' else t['path'].stem)
    project = store.Project.open(args.out, name, create=False)
    cands = project.candidates
    best = {c['rankGroup']: c for c in cands if c.get('rank') == 1}
    limitations, deliverables = [], []
    logo = best.get('logo')
    optimized = project.root / 'optimized'
    logo_svg = None
    if logo and logo.get('localPath'):
        source = project.root / logo['localPath']
        if logo.get('isGenuineVector') and logo.get('format') == 'svg':
            try:
                res = processing.optimize(source, optimized, cfg['logoWidths'], False, False, png=args.png)
                deliverables += [f'optimized/{o["file"]} ({o["origin"]})' for o in res['outputs']]
                limitations += res['warnings']
                logo_svg = optimized / 'logo.svg'
                if logo.get('origin') == 'generated':
                    limitations.append('logo.svg is a vectorized (generated) asset, not an original: needs approval')
            except Exception as err:
                limitations.append(f'logo optimization failed: {err}')
        else:
            # Find first, vectorize last: nothing in tiers 1-3 is a vector, so the best raster is traced.
            try:
                res = processing.vectorize(source, optimized / 'logo.svg', None)
                cmp = res['comparison']
                deliverables.append(f'optimized/logo.svg (vectorized from {logo["id"]}, {logo["width"]}×{logo["height"]} '
                                    f'{logo["format"]}; colors {", ".join(res["palette"])}; hash distance {cmp["hashDistance"]}, '
                                    f'mean pixel diff {cmp["meanPixelDifference"]})')
                limitations.append(f'no original vector logo found: logo.svg is traced from a tier {logo["tier"]} raster '
                                   f'({logo["width"]}px) and needs approval; ask the brand owner for the source file (SVG/AI/EPS/PDF)')
                limitations += [w for w in res['warnings'] if 'needs human approval' not in w]
                logo_svg = optimized / 'logo.svg'
                generated = store.new_candidate(provider_id='vectorize', source_url=logo['provenance']['sourceUrl'],
                                                asset_type='logo', officialStatus='unverified', extractedFrom=None,
                                                sourceReliability='generated')
                generated['origin'] = 'generated'
                generated['notes'].append(f'vectorized from {logo["id"]} with {res["engine"]}')
                generated['_body'] = logo_svg.read_bytes()
                cands = pipeline.merge(cands, pipeline.acquire(generated, project, None))
            except processing.ProcessingError as err:
                limitations.append(f'logo.svg not produced: {err}')
            if args.png:
                res = processing.optimize(source, optimized, cfg['logoWidths'], False, False, png=True)
                deliverables += [f'optimized/{o["file"]} ({o["origin"]})' for o in res['outputs']]
    else:
        limitations.append('no usable logo candidate')

    # Favicons come from a vector mark: the brand's own symbol, else the mark cut out of logo.svg.
    symbol = best.get('symbol')
    icon_src = None
    if symbol and symbol.get('isGenuineVector') and symbol.get('localPath'):
        icon_src = project.root / symbol['localPath']
    elif logo_svg and logo_svg.exists():
        try:
            res = processing.symbol(logo_svg, optimized / 'symbol.svg')
            icon_src = optimized / 'symbol.svg'
            deliverables.append(f'optimized/symbol.svg ({res["pick"]} mark cut from logo.svg: {res["geometryKept"]} shapes kept)')
            limitations.append('symbol.svg is cut from the logo: a new brand asset that needs approval')
        except processing.ProcessingError as err:
            limitations.append(f'no mark could be cut from logo.svg ({err}); favicons use the best icon candidate')
    if icon_src is not None and icon_src.suffix == '.svg':
        try:
            res = processing.sized_svg(icon_src, optimized / 'logo-small.svg', 44, square=True)
            deliverables.append(f'optimized/logo-small.svg (theme.yml logo_small, {res["width"]}x{res["height"]} from {icon_src.name})')
        except processing.ProcessingError as err:
            limitations.append(f'logo-small.svg not produced: {err}')
    elif logo_svg:
        limitations.append('no vector mark for logo_small: point logo_small at logo.svg until a square mark exists')
    if icon_src is None:
        fav = best.get('favicon')
        icon_src = project.root / fav['localPath'] if fav and fav.get('localPath') else None
    if icon_src:
        try:
            res = processing.favicon(icon_src, project.root / 'favicon', cfg['thresholds'], False, False,
                                     (project.sources.get('context') or {}).get('companyName') or name, None)
            deliverables += [f'favicon/{o["file"]} (from {icon_src.name})' for o in res['outputs']]
            limitations += [f'{s["file"]} not produced: {s["reason"]}' for s in res['skipped']] + res['warnings']
        except processing.ProcessingError as err:
            limitations.append(f'favicon not generated: {err}')
    else:
        limitations.append('no symbol or favicon candidate to build favicons from')
    pipeline.evaluate(cands, project, cfg)
    project.save_candidates(cands)
    theme_files = processing.theme_logo_files(optimized)
    for key in processing.THEME_LOGO_KEYS:
        if key not in theme_files:
            limitations.append(f'theme.yml {key}: no file produced')
    snippet = processing.theme_snippet(optimized, project.root / 'favicon', args.asset_base)
    (project.root / 'theme-logos.yml').write_text(snippet, encoding='utf-8')
    deliverables.append('theme-logos.yml (theme.yml keys: ' + ', '.join(f'{k} = {v}' for k, v in theme_files.items()) + ')')
    validation = []
    for folder in ('optimized', 'favicon'):
        if any((project.root / folder).iterdir()):
            validation += validate_target(project.root / folder, cfg)
    project.save_validation({'validatedAt': store.now(), 'results': validation})
    limitations += [f'validation failed: {r["file"]}: ' + ', '.join(f'{c["check"]} ({c["detail"]})' for c in r['checks'] if not c['ok'])
                    for r in validation if not r['passed']]
    manifest = {'generatedAt': store.now(), 'project': project.root.name, 'deliverables': deliverables,
                'limitations': limitations, 'selection': {g: c['id'] for g, c in best.items()},
                'approval': 'pending — production use needs explicit human approval'}
    project.save_manifest(manifest)
    paths = report.write(project)
    out.say('\ndeliverables:\n  ' + '\n  '.join(deliverables or ['none']))
    out.say('limitations:\n  ' + '\n  '.join(limitations or ['none']))
    out.say(f'report: {paths["html"]}')
    out.result({'project': str(project.root), 'manifest': manifest, 'report': paths})
    return code if code else (EXIT_ISSUES if limitations else EXIT_OK)


# ---------------------------------------------------------------- providers / doctor

def cmd_providers(args, cfg, out: Out) -> int:
    env = providers.environment()
    rows = []
    for p in providers.REGISTRY:
        settings = cfg['providers'].get(p.id, {})
        status, reason = p.availability(None, env)
        if not settings.get('enabled', True) and not p.deprecated:
            status, reason = 'disabled', 'disabled in config'
        rows.append({'id': p.id, 'name': p.name, 'kind': p.kind, 'priority': settings.get('priority'),
                     'enabled': settings.get('enabled', not p.deprecated) and not p.deprecated,
                     'status': status, 'reason': reason, 'credentials': list(p.env_keys),
                     'downloadPolicy': p.download_policy, 'website': p.website, 'terms': p.terms})
    if args.action == 'check':
        fetcher = _fetcher(cfg, args)
        probes = {'brandfetch': 'https://api.brandfetch.io/', 'logo-dev': 'https://api.logo.dev/',
                  'google-favicon': 'https://www.google.com/s2/favicons?domain=example.com&sz=32',
                  'duckduckgo-icons': 'https://icons.duckduckgo.com/ip3/example.com.ico'}
        for row in rows:
            if row['status'] == 'ok' and row['id'] in probes:
                try:
                    resp = fetcher.get(probes[row['id']])
                    row['reachable'] = resp.status < 500
                    row['probe'] = f'HTTP {resp.status}'
                except Exception as err:
                    row['reachable'], row['probe'] = False, str(err)
    for r in rows:
        extra = f' [{r.get("probe")}]' if r.get('probe') else ''
        out.say(f'{r["id"]:<18} {str(r["priority"] or "-"):>4}  {r["status"]:<20} {r["kind"]:<15} {r["reason"] or ""}{extra}')
    out.result(rows)
    return EXIT_OK


def cmd_doctor(args, cfg, out: Out) -> int:
    checks = [
        ('python >= 3.9', sys.version_info >= (3, 9), sys.version.split()[0], None),
        ('Pillow', imaging.Image is not None, None, 'python3 -m pip install --user pillow'),
        ('rsvg-convert (SVG rendering)', bool(shutil.which('rsvg-convert')), None, 'brew install librsvg / apt install librsvg2-bin'),
        ('pdftocairo (PDF/AI extraction)', bool(shutil.which('pdftocairo')), None, 'brew install poppler / apt install poppler-utils'),
        ('vtracer (color vectorization, optional)', bool(shutil.which('vtracer')) or processing._has_module('vtracer'), None, 'pip install vtracer'),
        ('potrace (mono vectorization, optional)', bool(shutil.which('potrace')), None, 'brew install potrace / apt install potrace'),
        ('svgo (extra SVG optimization, optional)', bool(shutil.which('svgo')), None, 'npm i -g svgo'),
        ('ghostscript (EPS, optional)', bool(shutil.which('gs')), None, 'brew install ghostscript / apt install ghostscript'),
    ]
    required = {'Pillow', 'rsvg-convert (SVG rendering)', 'python >= 3.9'}
    for name, ok, detail, fix in checks:
        out.say(f'{"ok " if ok else "-- "} {name}{" " + detail if detail else ""}{"" if ok else "  → " + fix}')
    env = providers.environment()
    for k, v in env.items():
        out.say(f'{"ok " if v else "-- "} {k} {"set" if v else "not set (provider skipped)"}')
    out.result([{'check': n, 'ok': ok, 'install': fix} for n, ok, _, fix in checks])
    return EXIT_OK if all(ok for n, ok, _, _ in checks if n in required) else EXIT_DEPENDENCY


# ---------------------------------------------------------------- parser

def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--out', default='brand-assets-output', help='output root (default ./brand-assets-output)')
    common.add_argument('--json', action='store_true', help='structured JSON on stdout; human output goes to stderr')
    common.add_argument('--config', help='JSON config merged over defaults and ./.brand-assets.json')
    common.add_argument('--allow-private', action='store_true', help='allow fetching private/loopback hosts (local storefront)')
    common.add_argument('--project', help='project folder name (default: domain or file name)')

    ap = argparse.ArgumentParser(prog='brand-assets', description='Find first, vectorize last: discover, validate and prepare brand logos and favicons.')
    sub = ap.add_subparsers(dest='command', required=True)

    def discovery(p):
        p.add_argument('--name', help='company / brand name')
        p.add_argument('--alt-name', action='append', help='alternative or storefront name (repeatable)')
        p.add_argument('--corporate-domain', action='append', help='other official domain (repeatable)')
        p.add_argument('--providers', help='comma list of provider ids to run')
        p.add_argument('--vector-only', action='store_true')
        p.add_argument('--favicon-only', action='store_true')
        p.add_argument('--official-only', action='store_true')
        p.add_argument('--min-width', type=int)

    p = sub.add_parser('scan', parents=[common], help='scan one storefront/corporate page for its own assets')
    p.add_argument('target')
    discovery(p)
    p = sub.add_parser('research', parents=[common], help='run every enabled provider for a domain or URL')
    p.add_argument('target')
    discovery(p)
    for name, helptext in (('analyze', 'analyze a local file, directory or remote image URL'),):
        p = sub.add_parser(name, parents=[common], help=helptext)
        p.add_argument('input')
        p.add_argument('--type', default='logo', choices=store.ASSET_TYPES)
        p.add_argument('--official', default='unverified', choices=('verified', 'unverified', 'third-party'))
    p = sub.add_parser('register', parents=[common], help='add a URL/file found by web research to a project')
    p.add_argument('project', help='project directory')
    p.add_argument('source', help='file URL or local path')
    p.add_argument('--provider', required=True, help='seeklogo | worldvectorlogo | svgrepo | google-images | manual | ...')
    p.add_argument('--type', default='logo', choices=store.ASSET_TYPES)
    p.add_argument('--page', help='page the file was found on')
    p.add_argument('--official', default='third-party', choices=('verified', 'unverified', 'third-party'))
    p.add_argument('--license', default='unknown', choices=('verified', 'restricted', 'unknown'))
    p.add_argument('--license-note')
    p.add_argument('--download-policy', default='allowed', choices=store.DOWNLOAD_POLICIES)
    p.add_argument('--reliability')
    p = sub.add_parser('vectorize', parents=[common], help='raster → SVG with vtracer/potrace (generated, needs approval)')
    p.add_argument('input')
    p.add_argument('--dest')
    p.add_argument('--engine', choices=('vtracer', 'potrace'))
    p.add_argument('--colors', type=int, help='brand colors to keep (default: detected, blends with the background dropped)')
    p.add_argument('--smooth', type=float, default=0.5, help='edge smoothing before tracing, × upscale factor (0 = none)')
    p.add_argument('--mode', default='polygon', choices=('polygon', 'spline'), help='polygon: straight segments, small file; spline: curves')
    p = sub.add_parser('optimize', parents=[common], help='sanitized logo.svg and logo-<w>.png on copies')
    p.add_argument('input')
    p.add_argument('--dest')
    p.add_argument('--widths', help='comma list (default 256,512,1024,2048)')
    p.add_argument('--remove-background', action='store_true')
    p.add_argument('--allow-upscale', action='store_true')
    p.add_argument('--png', action='store_true', help='also render PNG widths from a vector source (default: SVG only)')
    p.add_argument('--height', type=float, help="intrinsic height of logo.svg in px, e.g. the theme header's logo height")
    p = sub.add_parser('symbol', parents=[common], help='cut the brand mark out of a vector logo into a square SVG (needs approval)')
    p.add_argument('input')
    p.add_argument('--dest')
    p.add_argument('--pick', default='auto', choices=('auto', 'top', 'left'), help='where the mark sits in the logo')
    p.add_argument('--margin', type=float, default=0.04, help='margin around the mark, as a share of its size')
    p = sub.add_parser('logo-small', parents=[common], help='theme.yml logo_small: the square mark (symbol.svg) at 44x44 px')
    p.add_argument('input', help='a square vector mark, normally optimized/symbol.svg')
    p.add_argument('--dest')
    p.add_argument('--size', type=float, default=44.0, help='side in px (default 44, the Oro 7.0 default theme)')
    p = sub.add_parser('header-fit', parents=[common], help='$logo-width, own-size, <text> and contrast checks for a header logo.svg')
    p.add_argument('input')
    p.add_argument('--logo-height', type=float, default=44.0, help="the theme's header logo height (Oro 7.0 default 44)")
    p.add_argument('--padding', type=int, default=14, help='.logo horizontal padding (Oro 7.0 default 6 + 8)')
    p.add_argument('--background', help='header background colour, e.g. #002434 (computed style of .page-header)')
    p = sub.add_parser('favicon', parents=[common], help='favicon set + site.webmanifest from a square mark')
    p.add_argument('input')
    p.add_argument('--dest')
    p.add_argument('--pad', action='store_true', help='center a non-square source on a transparent square')
    p.add_argument('--allow-upscale', action='store_true')
    p.add_argument('--name')
    p.add_argument('--theme-color')
    p.add_argument('--touch-background', default='#ffffff', help="apple-touch-icon background ('' keeps transparency)")
    p = sub.add_parser('validate', parents=[common], help='technical checks of a file or output directory')
    p.add_argument('input')
    p = sub.add_parser('compare', parents=[common], help='visual comparison of two assets')
    p.add_argument('original')
    p.add_argument('candidate')
    p.add_argument('--dest')
    p = sub.add_parser('report', parents=[common], help='rebuild report.html/json/md for a project')
    p.add_argument('project')
    p = sub.add_parser('run', parents=[common], help='full pipeline for a URL, domain or local input; stops before approval')
    p.add_argument('input')
    discovery(p)
    p.add_argument('--type', default='logo', choices=store.ASSET_TYPES)
    p.add_argument('--official', default='unverified', choices=('verified', 'unverified', 'third-party'))
    p.add_argument('--png', action='store_true', help='also render PNG widths when the logo is a vector')
    p.add_argument('--asset-base', default='bundles/<bundle>/<theme>/images',
                   help="public path of the theme images, used in theme-logos.yml (e.g. bundles/acmetheme/acme/images)")
    p = sub.add_parser('reject', parents=[common], help='record a review rejection (wrong brand, banner, outdated, default icon)')
    p.add_argument('project')
    p.add_argument('id')
    p.add_argument('--reason', required=True)
    p.add_argument('--by')
    p = sub.add_parser('approve', parents=[common], help='record a human approval of one candidate')
    p.add_argument('project')
    p.add_argument('id')
    p.add_argument('--by', required=True)
    p.add_argument('--note')
    p.add_argument('--revoke', action='store_true')
    p.add_argument('--force', action='store_true')
    p = sub.add_parser('providers', parents=[common], help='list providers or check their reachability')
    p.add_argument('action', choices=('list', 'check'))
    sub.add_parser('doctor', parents=[common], help='check dependencies and credentials')
    return ap


COMMANDS = {
    'scan': lambda a, c, o: cmd_research(a, c, o, only_website=True), 'research': cmd_research, 'analyze': cmd_analyze,
    'register': cmd_register, 'symbol': cmd_symbol, 'logo-small': cmd_logo_small, 'header-fit': cmd_header_fit, 'vectorize': cmd_vectorize, 'optimize': cmd_optimize, 'favicon': cmd_favicon,
    'validate': cmd_validate, 'compare': cmd_compare, 'report': cmd_report, 'run': cmd_run, 'reject': cmd_reject, 'approve': cmd_approve,
    'providers': cmd_providers, 'doctor': cmd_doctor,
}


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    cfg = config.load(args.config)
    out = Out(args.json)
    try:
        return COMMANDS[args.command](args, cfg, out)
    except processing.DependencyError as err:
        out.say(f'error: {err}')
        return EXIT_DEPENDENCY
    except processing.ProcessingError as err:
        out.say(f'error: {err}')
        return EXIT_PROCESSING
    except svgtools.SvgError as err:
        out.say(f'error: {err}')
        return EXIT_DEPENDENCY if 'not found' in str(err) else EXIT_INPUT
    except FileNotFoundError as err:
        out.say(f'error: {err}')
        return EXIT_INPUT
    except SystemExit as err:
        if isinstance(err.code, str):
            out.say(f'error: {err.code}')
            return EXIT_DEPENDENCY if 'required' in err.code else EXIT_USAGE
        raise
