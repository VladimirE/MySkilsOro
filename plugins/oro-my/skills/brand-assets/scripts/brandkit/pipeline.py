"""Acquire, analyze, judge, deduplicate and rank candidates, from providers or from local/remote inputs.

- When a candidate's download policy is reference-only, nothing is fetched and the record says why.
- PDFs, EPS and AI files are kept as originals; a PDF/AI page is also extracted to SVG as a separate candidate.
"""
from __future__ import annotations

import io
from pathlib import Path

from . import imaging, store
from .net import FetchError, Fetcher

LOCAL_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tif', '.tiff', '.ico', '.avif', '.svg', '.pdf', '.eps', '.ai'}


def acquire(cand: dict, project: store.Project, fetcher: Fetcher | None) -> list[dict]:
    """Bring the candidate's bytes into the project; returns the candidate plus any derived ones (ICO frames, PDF→SVG)."""
    prov = cand['provenance']
    data = cand.pop('_body', None)
    inline = cand.pop('inlineData', None)
    if inline is not None:
        data = inline.encode('utf-8')
    if data is None:
        if prov['downloadPolicy'] == 'reference-only':
            cand['notes'].append('reference only: provider terms forbid programmatic download; review it in a browser')
            cand['status'] = 'needs-review'
            return [cand]
        if fetcher is None:
            cand['notes'].append('offline run: not downloaded')
            return [cand]
        try:
            resp = fetcher.get(prov['sourceUrl'])
        except FetchError as err:
            cand['rejectionReasons'].append(f'download failed: {err}')
            cand['status'] = 'rejected'
            return [cand]
        prov['httpStatus'] = resp.status
        data = resp.body
        if resp.status != 200:
            cand['rejectionReasons'].append(f'download answered HTTP {resp.status}')
            cand['status'] = 'rejected'
            return [cand]
    project.store_bytes(cand, data)
    cand['status'] = 'downloaded'
    out = [cand]
    fmt = imaging.sniff(data)
    if fmt == 'ico' and cand.pop('extractIcoFrames', True):
        out += _ico_frames(cand, data, project)
    if fmt in ('pdf', 'ai'):
        out += _pdf_vector(cand, data, project)
    return out


def _ico_frames(parent: dict, data: bytes, project: store.Project) -> list[dict]:
    derived = []
    try:
        frames = imaging.ico_frames(data)
    except Exception:
        return []
    for frame in frames[:1]:  # the largest frame is the useful candidate; all sizes are listed on the parent
        buf = io.BytesIO()
        frame.save(buf, format='PNG')
        child = _derive(parent, f'largest ICO frame {frame.size[0]}x{frame.size[1]}')
        project.store_bytes(child, buf.getvalue())
        child['status'] = 'downloaded'
        derived.append(child)
    return derived


def _pdf_vector(parent: dict, data: bytes, project: store.Project) -> list[dict]:
    try:
        svg = imaging.pdf_to_svg(data)
    except ValueError as err:
        parent['notes'].append(f'PDF not extracted: {err}')
        return []
    child = _derive(parent, 'page 1 converted to SVG with pdftocairo; crop to the logo before use')
    child['provenance']['extractedFrom'] = parent['format'] or 'pdf'
    project.store_bytes(child, svg)
    child['status'] = 'downloaded'
    return [child]


def _derive(parent: dict, note: str) -> dict:
    prov = {k: v for k, v in parent['provenance'].items() if k not in ('discoveredAt',)}
    child = store.new_candidate(provider_id=prov.pop('providerId'), source_url=prov.pop('sourceUrl'),
                                asset_type=parent['assetType'], **prov)
    child['notes'].append(f'derived from {parent["id"]}: {note}')
    child['variant'] = parent.get('variant')
    return child


def evaluate(cands: list, project: store.Project, cfg: dict) -> None:
    thresholds = cfg['thresholds']
    for cand in cands:
        if cand['status'] != 'downloaded' or not cand.get('localPath'):
            continue
        data = (project.root / cand['localPath']).read_bytes()
        facts = imaging.analyze_bytes(data, thresholds)
        store.apply_facts(cand, facts)
        store.judge(cand, facts, thresholds)
        if cand['status'] != 'rejected':
            cand['validation']['technical'] = 'passed' if not facts['problems'] else 'warnings'
    store.deduplicate(cands, thresholds)
    store.rank(cands, thresholds)


def local_inputs(path: Path) -> list[Path]:
    if path.is_dir():
        files = sorted(p for p in path.rglob('*') if p.is_file() and p.suffix.lower() in LOCAL_EXTS)
        skipped = sorted(p for p in path.rglob('*') if p.is_file() and p.suffix.lower() not in LOCAL_EXTS and not p.name.startswith('.'))
        for p in skipped:
            print(f'unsupported format, skipped: {p}')
        return files
    return [path]


def add_local(path: Path, project: store.Project, asset_type: str, official: str, **extra) -> list[dict]:
    """A user-provided file: the original is copied untouched into original/, analysis runs on a copy."""
    original = project.copy_original(path)
    cand = store.new_candidate(provider_id='user', source_url=f'file://{path.resolve()}', asset_type=asset_type,
                               officialStatus=official, sourceReliability='user-provided', **extra)
    cand['notes'].append(f'original kept at {project.rel(original)}')
    cand['_body'] = original.read_bytes()
    return acquire(cand, project, None)


def merge(existing: list, new: list) -> list:
    """Append new candidates, skipping one whose source URL is already recorded."""
    known = {c['provenance']['sourceUrl'] for c in existing if c['provenance']['sourceUrl']}
    return existing + [c for c in new if not c['provenance']['sourceUrl'] or c['provenance']['sourceUrl'] not in known]
