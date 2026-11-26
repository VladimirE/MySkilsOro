"""report.json, report.md and report.html for a project: provider discovery summary, candidates with
provenance, rejections, licensing, selection rationale, deliverables and open approvals."""
from __future__ import annotations

import html
import json
from pathlib import Path

from . import store
from .config import VERSION


def _best(cands: list) -> dict:
    out = {}
    for c in cands:
        if c.get('rank') == 1:
            out[c['rankGroup']] = c
    return out


def _why(c: dict, cands: list) -> str:
    prov = c['provenance']
    parts = [f'tier {c["tier"]} — {c["tierLabel"]}', f'from {prov["providerId"]}',
             f'official: {prov["officialStatus"]}', f'license: {prov["licenseStatus"]}']
    if c.get('width'):
        parts.append(f'actual {c["width"]}×{c["height"]}' + (' (vector)' if c.get('isGenuineVector') else ''))
    if prov.get('isUpscaled') is not None:
        parts.append('likely upscaled' if prov['isUpscaled'] else 'native detail')
    runner = next((x for x in cands if x.get('rankGroup') == c['rankGroup'] and x.get('rank') == 2), None)
    if runner:
        parts.append(f'next best: {runner["id"]} (tier {runner["tier"]}, {runner["provenance"]["providerId"]})')
    return '; '.join(parts)


def build(project: store.Project) -> dict:
    cands = project.candidates
    sources = project.sources
    runs = sources.get('runs', [])
    # The latest result per provider and target: a provider blocked on one site and fine on another shows both.
    latest = {}
    for run in runs:
        for res in run.get('providers', []):
            latest[(res['providerId'], res.get('target') or run.get('target'))] = res
    last = {}
    for (pid, target), res in latest.items():
        key = pid if sum(1 for k in latest if k[0] == pid) == 1 else f'{pid} @ {target}'
        last[key] = dict(res, providerId=key)
    summary = {
        'providersChecked': sorted(last),
        'successful': sorted(k for k, v in last.items() if v['status'] in ('ok', 'empty')),
        'withCandidates': sorted(k for k, v in last.items() if v['status'] == 'ok'),
        'unavailable': sorted(k for k, v in last.items() if v['status'] in ('error', 'unavailable', 'blocked')),
        'requiringCredentials': sorted(k for k, v in last.items() if v['status'] == 'missing-credentials'),
        'delegatedToWebResearch': sorted(k for k, v in last.items() if v['status'] == 'delegated'),
        'deprecated': sorted(k for k, v in last.items() if v['status'] == 'deprecated'),
        'skipped': sorted(k for k, v in last.items() if v['status'] == 'skipped'),
        'candidatesDiscovered': len(cands),
        'candidatesRejected': sum(1 for c in cands if c['status'] == 'rejected'),
        'duplicates': sum(1 for c in cands if c.get('duplicateOf')),
        'referenceOnly': sum(1 for c in cands if c['provenance']['downloadPolicy'] == 'reference-only'),
        'originalVectorAssets': [c['id'] for c in cands if c.get('isGenuineVector') and c['origin'] == 'original' and c['status'] != 'rejected'],
        'bestRaster': sorted([c for c in cands if c.get('classification') == 'raster' and c['status'] != 'rejected' and not c.get('duplicateOf')],
                             key=lambda c: -(c.get('width') or 0))[:3],
    }
    summary['bestRaster'] = [{'id': c['id'], 'width': c['width'], 'height': c['height'], 'provider': c['provenance']['providerId']} for c in summary['bestRaster']]
    best = _best(cands)
    manifest = project.manifest
    return {
        'tool': f'brand-assets-toolkit {VERSION}',
        'generatedAt': store.now(),
        'project': project.root.name,
        'context': sources.get('context'),
        'providerSummary': summary,
        'providerRuns': list(last.values()),
        'brandData': {k: v.get('brandData') for k, v in last.items() if v.get('brandData')},
        'selection': {g: {'id': c['id'], 'file': c.get('localPath'), 'rationale': _why(c, cands),
                          'needsReview': c['status'] == 'needs-review', 'approval': c['approval']['status']} for g, c in best.items()},
        'rejected': [{'id': c['id'], 'source': c['provenance']['sourceUrl'], 'reasons': c['rejectionReasons']} for c in cands if c['status'] == 'rejected'],
        'licensing': [{'id': c['id'], 'provider': c['provenance']['providerId'], 'status': c['provenance']['licenseStatus'],
                       'note': c['provenance']['licenseNote'], 'downloadPolicy': c['provenance']['downloadPolicy'],
                       'cacheExpiresAt': c['provenance']['cacheExpiresAt']}
                      for c in cands if c['provenance']['licenseStatus'] != 'unknown' or c['provenance']['downloadPolicy'] != 'allowed'],
        'deliverables': manifest.get('deliverables', []),
        'limitations': manifest.get('limitations', []),
        'candidates': cands,
    }


def write(project: store.Project) -> dict:
    data = build(project)
    out = project.root / 'reports'
    out.mkdir(exist_ok=True)
    (out / 'report.json').write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    (out / 'report.md').write_text(_markdown(data), encoding='utf-8')
    (out / 'report.html').write_text(_html(data, project), encoding='utf-8')
    return {'json': str(out / 'report.json'), 'markdown': str(out / 'report.md'), 'html': str(out / 'report.html')}


def _markdown(d: dict) -> str:
    s = d['providerSummary']
    lines = [f'# Brand assets — {d["project"]}', '', f'Generated {d["generatedAt"]} by {d["tool"]}.', '',
             '## Provider discovery summary', '',
             '| Provider | Status | Candidates | Message |', '|---|---|---|---|']
    for r in d['providerRuns']:
        lines.append(f'| {r["providerId"]} | {r["status"]} | {r.get("candidates", 0)} | {(r.get("message") or "").replace("|", "/")} |')
    lines += ['', f'Discovered {s["candidatesDiscovered"]}, rejected {s["candidatesRejected"]}, duplicates {s["duplicates"]}, '
              f'reference-only {s["referenceOnly"]}. Original vector assets: {", ".join(s["originalVectorAssets"]) or "none"}.', '',
              '## Selection', '']
    for group, sel in d['selection'].items():
        lines.append(f'- **{group}** → `{sel["id"]}` ({sel["file"]}): {sel["rationale"]}. Approval: {sel["approval"]}'
                     + (' — needs visual review' if sel['needsReview'] else ''))
    if not d['selection']:
        lines.append('- No usable candidate.')
    lines += ['', '## Rejected', '']
    lines += [f'- `{r["id"]}` {r["source"]}: {"; ".join(r["reasons"])}' for r in d['rejected']] or ['- none']
    lines += ['', '## Licensing and access restrictions', '']
    lines += [f'- `{l["id"]}` {l["provider"]}: {l["status"]}, download {l["downloadPolicy"]}'
              + (f', cache until {l["cacheExpiresAt"]}' if l['cacheExpiresAt'] else '') + (f' — {l["note"]}' if l['note'] else '')
              for l in d['licensing']] or ['- none recorded']
    lines += ['', '## Deliverables', '']
    lines += [f'- {x}' for x in d['deliverables']] or ['- none generated yet']
    lines += ['', '## Limitations', '']
    lines += [f'- {x}' for x in d['limitations']] or ['- none recorded']
    lines += ['', 'Technical validation is not production approval. Approve with `brand-assets approve` after review.', '']
    return '\n'.join(lines)


def _e(v) -> str:
    return html.escape('' if v is None else str(v))


def _link(url) -> str:
    if isinstance(url, str) and url.lower().startswith(('http://', 'https://')):
        return f'<p class="src"><a href="{_e(url)}" rel="noopener noreferrer">{_e(url)}</a></p>'
    return f'<p class="src">{_e(url)}</p>'


def _html(d: dict, project: store.Project) -> str:
    s = d['providerSummary']
    rows = ''.join(
        f'<tr><td>{_e(r["providerId"])}</td><td><span class="st st-{_e(r["status"])}">{_e(r["status"])}</span></td>'
        f'<td>{_e(r.get("candidates", 0))}</td><td>{_e(r.get("durationMs"))}</td><td>{_e(r.get("message"))}</td></tr>'
        for r in d['providerRuns'])
    cards = []
    for c in sorted(d['candidates'], key=lambda c: (c.get('rankGroup') or 'z', c.get('rank') or 999, c['status'])):
        prov = c['provenance']
        thumb = ''
        if c.get('previewPath'):
            thumb = f'<img src="../{_e(c["previewPath"])}" alt="" loading="lazy">'
        elif c.get('localPath') and c.get('format') in ('png', 'jpeg', 'gif', 'webp', 'svg', 'ico'):
            thumb = f'<img class="raw" src="../{_e(c["localPath"])}" alt="" loading="lazy">'
        badge = f'#{c["rank"]} {c["rankGroup"]}' if c.get('rank') else (c.get('duplicateReason') and 'duplicate') or c['status']
        cards.append(
            f'<article class="card {"rej" if c["status"] == "rejected" else ""}"><div class="thumb">{thumb}</div><div class="meta">'
            f'<h3><code>{_e(c["id"])}</code> <span class="badge">{_e(badge)}</span></h3>'
            f'<p>{_e(c["assetType"])} · {_e(c.get("format"))} · {_e(c.get("width"))}×{_e(c.get("height"))} · tier {_e(c.get("tier"))} {_e(c.get("tierLabel") or "")}</p>'
            f'<p>{_e(prov["providerId"])} · official: {_e(prov["officialStatus"])} · license: {_e(prov["licenseStatus"])} · download: {_e(prov["downloadPolicy"])} · status: {_e(c["status"])}</p>'
            + _link(prov['sourceUrl'])
            + (f'<p class="why">Rejected: {_e("; ".join(c["rejectionReasons"]))}</p>' if c['rejectionReasons'] else '')
            + (f'<p class="note">{_e(" · ".join(c["notes"]))}</p>' if c['notes'] else '')
            + '</div></article>')
    sel = ''.join(f'<li><strong>{_e(g)}</strong> → <code>{_e(v["id"])}</code>: {_e(v["rationale"])} — approval: {_e(v["approval"])}'
                  + (' <em>(needs visual review)</em>' if v['needsReview'] else '') + '</li>' for g, v in d['selection'].items()) or '<li>No usable candidate.</li>'
    lim = ''.join(f'<li>{_e(x)}</li>' for x in d['limitations']) or '<li>none recorded</li>'
    dlv = ''.join(f'<li>{_e(x)}</li>' for x in d['deliverables']) or '<li>none generated yet</li>'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Brand assets report</title>
<style>
:root{{--bg:#f7f7f5;--fg:#1d1d1b;--muted:#6b6b66;--card:#fff;--line:#e2e2dc;--ok:#1f7a4d;--bad:#b3261e;--warn:#8a5a00}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--bg:#151514;--fg:#ececea;--muted:#a3a39d;--card:#1f1f1d;--line:#34342f;--ok:#5fc18f;--bad:#f2867e;--warn:#e0b25a}}}}
:root[data-theme="dark"]{{--bg:#151514;--fg:#ececea;--muted:#a3a39d;--card:#1f1f1d;--line:#34342f;--ok:#5fc18f;--bad:#f2867e;--warn:#e0b25a}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,sans-serif}}
header{{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 16px;border-bottom:1px solid var(--line);flex-wrap:wrap}}
main{{max-width:1100px;margin:0 auto;padding:16px}} h1{{font-size:18px;margin:0}} h2{{font-size:16px;margin:28px 0 8px}}
table{{width:100%;border-collapse:collapse;font-size:14px}} td,th{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}}
.wrap{{overflow-x:auto}} .st-ok{{color:var(--ok)}} .st-error,.st-unavailable{{color:var(--bad)}} .st-missing-credentials,.st-delegated{{color:var(--warn)}}
.card{{display:flex;gap:12px;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px;margin:8px 0}} .card.rej{{opacity:.6}}
.thumb{{flex:0 0 200px}} .thumb img{{max-width:200px;max-height:120px;display:block}} .thumb img.raw{{background:repeating-conic-gradient(#ccc 0 25%,#fff 0 50%) 0 0/16px 16px}}
.meta{{min-width:0}} .meta h3{{margin:0 0 4px;font-size:14px}} .meta p{{margin:2px 0;font-size:13px;color:var(--muted)}} .src a{{word-break:break-all;color:inherit}}
.why{{color:var(--bad)!important}} .badge{{font-weight:400;border:1px solid var(--line);border-radius:10px;padding:0 8px;font-size:12px}}
.switch button{{border:1px solid var(--line);background:var(--card);color:var(--fg);padding:4px 10px;cursor:pointer}} .switch button[aria-pressed="true"]{{font-weight:700}}
@media (max-width:640px){{.card{{flex-direction:column}} .thumb{{flex:none}}}}
</style></head><body>
<header><h1>Brand assets — {_e(d["project"])}</h1>
<div class="switch" role="group" aria-label="Theme"><button data-t="system">System</button><button data-t="light">☀ Light</button><button data-t="dark">☾ Dark</button></div></header>
<main>
<p>Generated {_e(d["generatedAt"])} by {_e(d["tool"])}. Technical validation is not production approval.</p>
<h2>Provider discovery summary</h2>
<p>Discovered {s["candidatesDiscovered"]} · rejected {s["candidatesRejected"]} · duplicates {s["duplicates"]} · reference-only {s["referenceOnly"]} ·
needs credentials: {_e(", ".join(s["requiringCredentials"]) or "none")} · unavailable: {_e(", ".join(s["unavailable"]) or "none")} ·
web research: {_e(", ".join(s["delegatedToWebResearch"]) or "none")}</p>
<div class="wrap"><table><thead><tr><th>Provider</th><th>Status</th><th>Candidates</th><th>ms</th><th>Message</th></tr></thead><tbody>{rows}</tbody></table></div>
<h2>Selection</h2><ul>{sel}</ul>
<h2>Deliverables</h2><ul>{dlv}</ul>
<h2>Limitations</h2><ul>{lim}</ul>
<h2>Candidates</h2>{"".join(cards)}
</main>
<script>
(function(){{var r=document.documentElement,b=document.querySelectorAll('.switch button');
function set(t){{if(t==='system')r.removeAttribute('data-theme');else r.setAttribute('data-theme',t);
b.forEach(function(x){{x.setAttribute('aria-pressed',String(x.dataset.t===t))}});try{{localStorage.setItem('brand-assets-theme',t)}}catch(e){{}}}}
var s='system';try{{s=localStorage.getItem('brand-assets-theme')||'system'}}catch(e){{}}set(s);
b.forEach(function(x){{x.addEventListener('click',function(){{set(x.dataset.t)}})}});}})();
</script></body></html>
'''
