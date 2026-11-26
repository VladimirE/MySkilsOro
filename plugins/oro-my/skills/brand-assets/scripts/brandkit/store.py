"""The project directory, the candidate record and its lifecycle, deduplication and ranking.

- When a provider's terms forbid programmatic download, the candidate is kept as a reference and never fetched.
- Ranking follows the base specification's quality tiers; provider priority only orders discovery and breaks ties.
"""
from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import imaging

STATUSES = ('discovered', 'downloaded', 'analyzed', 'candidate', 'processing', 'validated', 'needs-review', 'rejected', 'approved')
ASSET_TYPES = ('logo', 'secondary-logo', 'horizontal-logo', 'vertical-logo', 'wordmark', 'symbol', 'icon', 'favicon',
               'monochrome-logo', 'inverted-logo', 'social-avatar', 'unknown')
# allowed: may be downloaded and kept; cache-limited: may be kept until cacheExpiresAt; reference-only: never fetched.
DOWNLOAD_POLICIES = ('allowed', 'cache-limited', 'reference-only')
TIER_LABELS = {
    1: 'verified official original vector',
    2: 'verified official vector extracted from PDF/EPS/AI',
    3: 'third-party vector (needs visual verification)',
    4: 'high-resolution official raster',
    5: 'high-resolution third-party raster (needs visual verification)',
    6: 'automatically vectorized raster',
    7: 'low-resolution raster fallback',
}
DIRS = ('original', 'candidates', 'optimized', 'favicon', 'previews', 'comparisons', 'reports')


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def slug(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:60] or 'brand'


def new_candidate(*, provider_id: str, source_url: str | None, asset_type: str = 'unknown', **extra) -> dict:
    """A fresh candidate record; every field the metadata contract names exists, unknowns as None."""
    record = {
        'id': uuid.uuid4().hex[:12],
        'assetType': asset_type if asset_type in ASSET_TYPES else 'unknown',
        'variant': None,
        'fileName': None, 'localPath': None,
        'format': None, 'mimeType': None, 'fileSize': None,
        'width': None, 'height': None, 'aspectRatio': None,
        'classification': None, 'isGenuineVector': None, 'transparency': None, 'palette': None,
        'sha256': None, 'dhash': None,
        'origin': 'original',
        'provenance': {
            'providerId': provider_id,
            'sourceUrl': source_url,
            'discoveryPageUrl': None,
            'discoveredAt': now(),
            'officialStatus': 'unverified',
            'licenseStatus': 'unknown',
            'licenseNote': None,
            'downloadPolicy': 'allowed',
            'cacheExpiresAt': None,
            'sourceReliability': None,
            'requestedWidth': None, 'requestedHeight': None,
            'originalWidth': None, 'originalHeight': None,
            'actualWidth': None, 'actualHeight': None,
            'isPlaceholder': None, 'isUpscaled': None, 'upscaleScore': None, 'isGenuineVector': None,
            'httpStatus': None,
            'priority': None,
            'extractedFrom': None,
        },
        'status': 'discovered',
        'validation': {'technical': None, 'visual': 'not-reviewed'},
        'approval': {'status': 'pending', 'by': None, 'at': None, 'note': None},
        'rejectionReasons': [], 'notes': [],
        'duplicateOf': None, 'duplicateReason': None, 'rankGroup': None, 'tier': None, 'tierLabel': None, 'rank': None,
    }
    prov_keys = set(record['provenance'])
    for key, value in extra.items():
        if key in prov_keys:
            record['provenance'][key] = value
        else:
            record[key] = value
    return record


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root

    @classmethod
    def open(cls, out_dir: str, name: str, create: bool = True) -> 'Project':
        root = Path(out_dir) / slug(name)
        if create:
            for d in DIRS:
                (root / d).mkdir(parents=True, exist_ok=True)
        elif not root.is_dir():
            raise SystemExit(f'no project at {root}')
        return cls(root)

    @classmethod
    def at(cls, path: str) -> 'Project':
        root = Path(path)
        if not (root / 'candidates.json').is_file() and not (root / 'manifest.json').is_file():
            raise SystemExit(f'{root} is not a brand-assets project (no candidates.json)')
        return cls(root)

    def _read(self, name: str, default):
        path = self.root / name
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default

    def _write(self, name: str, data) -> None:
        tmp = self.root / f'.{name}.tmp'
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        tmp.replace(self.root / name)

    candidates = property(lambda self: self._read('candidates.json', []))
    sources = property(lambda self: self._read('sources.json', {'runs': []}))
    manifest = property(lambda self: self._read('manifest.json', {}))

    def save_candidates(self, items: list) -> None:
        self._write('candidates.json', items)

    def save_sources(self, data: dict) -> None:
        self._write('sources.json', data)

    def save_manifest(self, data: dict) -> None:
        self._write('manifest.json', data)

    def save_validation(self, data: dict) -> None:
        self._write('validation.json', data)

    def rel(self, path: Path) -> str:
        return str(Path(path).resolve().relative_to(self.root.resolve()))

    def store_bytes(self, cand: dict, data: bytes, folder: str = 'candidates') -> Path:
        fmt = imaging.sniff(data) or 'bin'
        name = f'{cand["provenance"]["providerId"]}-{cand["assetType"]}-{cand["id"]}.{imaging.ext_for(fmt)}'
        path = self.root / folder / name
        path.write_bytes(data)
        cand['fileName'] = name
        cand['localPath'] = self.rel(path)
        return path

    def copy_original(self, src: Path) -> Path:
        dest = self.root / 'original' / src.name
        if not dest.exists():
            shutil.copy2(src, dest)
        return dest


def apply_facts(cand: dict, facts: dict) -> None:
    for key in ('format', 'mimeType', 'fileSize', 'width', 'height', 'aspectRatio', 'classification',
                'isGenuineVector', 'transparency', 'palette', 'sha256', 'dhash'):
        cand[key] = facts.get(key)
    prov = cand['provenance']
    prov['actualWidth'], prov['actualHeight'] = facts.get('width'), facts.get('height')
    prov['isUpscaled'] = facts.get('isUpscaled')
    prov['upscaleScore'] = facts.get('upscaleScore')
    prov['isGenuineVector'] = facts.get('isGenuineVector')
    if facts.get('icoSizes'):
        cand['notes'].append('ICO sizes: ' + ', '.join(f'{w}x{h}' for w, h in facts['icoSizes']))
    if facts.get('svg'):
        cand['svg'] = facts['svg']
    for problem in facts.get('problems', []):
        cand['notes'].append(problem)
    cand['status'] = 'analyzed'


def judge(cand: dict, facts: dict, thresholds: dict) -> None:
    """Technical rejection and placeholder detection; visual brand checks stay with a human or the agent."""
    reasons = cand['rejectionReasons']
    prov = cand['provenance']
    if facts.get('format') is None:
        reasons.append('not a recognized image or vector file (HTML error page, corrupted or unsupported)')
    if any(p.startswith('cannot decode') or p.startswith('corrupted') or p.startswith('invalid SVG') for p in facts.get('problems', [])):
        reasons.append('file cannot be decoded')
    status = prov.get('httpStatus')
    if status is not None and status != 200:
        prov['isPlaceholder'] = True
        reasons.append(f'provider answered HTTP {status} (default/placeholder icon)')
    if facts.get('isBlank'):
        prov['isPlaceholder'] = True
        reasons.append('blank or near-uniform image')
    if facts.get('dhash') and any(imaging.hash_distance(facts['dhash'], h) <= 4 for h in thresholds.get('placeholderHashes', [])):
        prov['isPlaceholder'] = True
        reasons.append('matches a known placeholder icon (e.g. the stock OroCommerce favicon)')
    req = prov.get('requestedWidth')
    if req and facts.get('width') and facts['classification'] == 'raster' and facts['width'] != req:
        cand['notes'].append(f'requested {req}px, received {facts["width"]}px')
        if facts['width'] <= 16:
            prov['isPlaceholder'] = True
            reasons.append(f'{facts["width"]}px default icon returned for a {req}px request')
    if facts.get('svg') and facts['svg']['isRasterWrapped']:
        cand['notes'].append('raster wrapped in SVG: ranked as raster, not as vector')
    if prov['isPlaceholder'] is None and not reasons:
        prov['isPlaceholder'] = False
    if reasons:
        cand['status'] = 'rejected'
    else:
        cand['status'] = 'candidate'


def deduplicate(cands: list, thresholds: dict) -> None:
    """Exact (sha256) and perceptual (dHash) duplicates point to the best-ranked copy."""
    for cand in cands:
        cand['duplicateOf'] = None
        cand['duplicateReason'] = None
    live = [c for c in cands if c['status'] != 'rejected' and c.get('dhash')]
    for cand in live:
        cand['tier'] = tier(cand, thresholds)
    live.sort(key=_rank_key)
    kept: list = []
    for cand in live:
        twin = next((k for k in kept if k['sha256'] == cand['sha256']
                     or (imaging.hash_distance(k['dhash'], cand['dhash']) <= thresholds['duplicateHashDistance']
                         and k['classification'] == cand['classification'] and _close_ratio(k, cand))), None)
        if twin:
            cand['duplicateOf'] = twin['id']
            cand['duplicateReason'] = 'identical bytes' if twin['sha256'] == cand['sha256'] else 'perceptual match'
            # The kept copy takes the more specific role: an og:image that is the logo is ranked as the logo.
            if TYPE_WEIGHT.get(cand['assetType'], 0) > TYPE_WEIGHT.get(twin['assetType'], 0):
                twin['notes'].append(f'role {twin["assetType"]} → {cand["assetType"]} (same image as {cand["id"]})')
                twin['assetType'] = cand['assetType']
        else:
            kept.append(cand)


TYPE_WEIGHT = {'unknown': 0, 'social-avatar': 1, 'icon': 2, 'favicon': 3, 'symbol': 3, 'wordmark': 3, 'logo': 4}


def _close_ratio(a: dict, b: dict) -> bool:
    if not a.get('aspectRatio') or not b.get('aspectRatio'):
        return True
    return abs(a['aspectRatio'] - b['aspectRatio']) / max(a['aspectRatio'], b['aspectRatio']) < 0.08


def tier(cand: dict, thresholds: dict) -> int:
    prov = cand['provenance']
    official = prov['officialStatus'] == 'verified'
    vector = bool(cand.get('isGenuineVector')) and cand.get('classification') == 'vector'
    if cand['origin'] == 'generated':
        return 6
    if vector:
        if official:
            return 1 if cand['format'] == 'svg' and not prov.get('extractedFrom') else 2
        return 3
    width = cand.get('width') or 0
    high = width >= thresholds['highResLogoWidth'] and prov.get('isUpscaled') is not True
    if cand.get('assetType') == 'favicon':
        high = width >= 180 and prov.get('isUpscaled') is not True
    if high:
        return 4 if official else 5
    return 7


def _rank_key(cand: dict):
    prov = cand['provenance']
    native = 0 if prov.get('isUpscaled') is False else (1 if prov.get('isUpscaled') is None else 2)
    return (cand.get('tier') or 9, -(prov.get('priority') or 0), native, -(cand.get('width') or 0))


def rank(cands: list, thresholds: dict) -> None:
    for cand in cands:
        if cand['status'] == 'rejected' or cand['provenance']['downloadPolicy'] == 'reference-only' and not cand.get('localPath'):
            cand['tier'] = None
            cand['tierLabel'] = None
            continue
        cand['tier'] = tier(cand, thresholds)
        cand['tierLabel'] = TIER_LABELS[cand['tier']]
        if cand['tier'] in (3, 5, 6) and cand['status'] == 'candidate':
            cand['status'] = 'needs-review'
    groups: dict[str, list] = {}
    for cand in cands:
        cand['rank'] = None
        cand['rankGroup'] = group(cand)
        if cand.get('tier') and not cand.get('duplicateOf'):
            groups.setdefault(cand['rankGroup'], []).append(cand)
    for members in groups.values():
        for i, cand in enumerate(sorted(members, key=_rank_key), 1):
            cand['rank'] = i


def group(cand: dict) -> str:
    """Logos, brand symbols and favicons are ranked separately: one never substitutes for another."""
    kind = cand.get('assetType')
    if kind in ('favicon', 'icon'):
        return 'favicon'
    if kind == 'social-avatar':
        return 'social'
    if kind == 'symbol':
        return 'symbol'
    return 'logo'
