"""Provider registry and the manager that runs the enabled providers concurrently.

To add a source: write a Provider subclass and append it to REGISTRY. The pipeline does not change.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor

from .apis import BrandfetchProvider, LogoDevProvider
from .base import DiscoveryContext, Provider, ProviderResult
from .favicons import DuckDuckGoIconsProvider, GoogleFaviconProvider
from .research import ClearbitProvider, ImageSearchProvider, SeekLogoProvider, SvgRepoProvider, WorldVectorLogoProvider
from .website import WebsiteProvider

REGISTRY: list[Provider] = [
    WebsiteProvider(), BrandfetchProvider(), LogoDevProvider(), SeekLogoProvider(), WorldVectorLogoProvider(),
    SvgRepoProvider(), ImageSearchProvider(), GoogleFaviconProvider(), DuckDuckGoIconsProvider(), ClearbitProvider(),
]


def by_id(pid: str) -> Provider | None:
    return next((p for p in REGISTRY if p.id == pid), None)


def environment() -> dict:
    keys = {k for p in REGISTRY for k in p.env_keys}
    return {k: os.environ.get(k, '').strip() or None for k in keys}


def select(cfg: dict, only: list | None, vector_only: bool, favicon_only: bool) -> tuple[list, list]:
    """(providers to run in priority order, results for providers skipped by configuration or filters)."""
    chosen, skipped = [], []
    unknown = [p for p in (only or []) if not by_id(p)]
    if unknown:
        raise SystemExit('unknown provider(s): ' + ', '.join(unknown) + ' (see `providers list`)')
    for p in REGISTRY:
        settings = cfg['providers'].get(p.id, {})
        if only and p.id not in only:
            continue
        if p.deprecated:
            skipped.append(ProviderResult(p.id, 'deprecated', message=p.terms))
        elif not settings.get('enabled', True):
            skipped.append(ProviderResult(p.id, 'skipped', message='disabled in config'))
        elif vector_only and not p.vector_capable:
            skipped.append(ProviderResult(p.id, 'skipped', message='--vector-only: provider serves no vector files'))
        elif favicon_only and not (p.favicon_only or p.kind == 'site' or p.id == 'brandfetch'):
            skipped.append(ProviderResult(p.id, 'skipped', message='--favicon-only'))
        else:
            chosen.append(p)
    chosen.sort(key=lambda p: -cfg['providers'].get(p.id, {}).get('priority', 0))
    return chosen, skipped


def run(providers: list, ctx: DiscoveryContext, fetcher, cfg: dict) -> list[ProviderResult]:
    env = environment()

    def one(p: Provider) -> ProviderResult:
        status, reason = p.availability(ctx, env)
        if status != 'ok':
            res = p.discover(ctx, fetcher, env) if status == 'delegated' else ProviderResult(p.id, status, message=reason)
            if status == 'delegated':
                res.message = reason
            return res
        start = time.monotonic()
        try:
            res = p.discover(ctx, fetcher, env)
        except Exception as err:  # one provider never stops the run
            res = ProviderResult(p.id, 'error', message=f'{type(err).__name__}: {err}')
        res.duration_ms = int((time.monotonic() - start) * 1000)
        priority = cfg['providers'].get(p.id, {}).get('priority', 0)
        for cand in res.candidates:
            cand['provenance']['priority'] = priority
            cand['provenance']['downloadPolicy'] = cand['provenance'].get('downloadPolicy') or p.download_policy
        return res

    with ThreadPoolExecutor(max_workers=cfg['network']['maxWorkers']) as pool:
        return list(pool.map(one, providers))


__all__ = ['REGISTRY', 'DiscoveryContext', 'Provider', 'ProviderResult', 'by_id', 'environment', 'select', 'run']
